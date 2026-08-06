"""
Registry engine TTS: nơi duy nhất biết danh sách engine đang có.

Thiết kế theo hướng plug-in: thêm engine mới chỉ cần viết một class kế thừa
``TtsEngine`` rồi khai báo vào ``_ENGINE_CLASSES``. Tầng API (main.py) không cần
biết engine nào tồn tại — nó chỉ hỏi registry.

Engine được khởi tạo lazy và cache lại, vì một số engine (Piper) nạp model ONNX
tốn vài giây; tạo lại mỗi request sẽ giết hiệu năng.
"""

from __future__ import annotations

from .base import (
    EngineCapabilities,
    EngineUnavailableError,
    SynthesisRequest,
    SynthesisResult,
    TtsEngine,
    VoiceInfo,
)
from .edge_engine import EdgeTtsEngine
from .piper_engine import PiperEngine
from .vieneu_engine import VieNeuEngine
from .viettts_engine import VietTtsEngine

__all__ = [
    "EngineCapabilities",
    "EngineUnavailableError",
    "SynthesisRequest",
    "SynthesisResult",
    "TtsEngine",
    "VoiceInfo",
    "get_engine",
    "list_engines",
    "describe_engines",
    "pick_default_engine",
    "ENGINE_ORDER",
]

# Thứ tự cũng là thứ tự ưu tiên khi client không chỉ định engine:
# ưu tiên offline trước (piper chạy được mọi máy), online sau cùng.
_ENGINE_CLASSES: dict[str, type[TtsEngine]] = {
    "piper": PiperEngine,
    "vieneu": VieNeuEngine,
    "viettts": VietTtsEngine,
    "edge": EdgeTtsEngine,
}

ENGINE_ORDER: tuple[str, ...] = tuple(_ENGINE_CLASSES)

# Cache instance đã tạo — xem docstring module về lý do
_instances: dict[str, TtsEngine] = {}


def get_engine(name: str) -> TtsEngine:
    """
    Lấy engine theo tên (đã cache).

    Raises:
        KeyError: tên engine không tồn tại — tầng API dịch thành HTTP 400.
    """
    key = (name or "").strip().lower()
    if key not in _ENGINE_CLASSES:
        raise KeyError(
            f"Engine '{name}' không tồn tại. Hợp lệ: {', '.join(ENGINE_ORDER)}"
        )
    if key not in _instances:
        _instances[key] = _ENGINE_CLASSES[key]()
    return _instances[key]


def list_engines() -> list[TtsEngine]:
    """Trả về toàn bộ engine theo thứ tự ưu tiên."""
    return [get_engine(name) for name in ENGINE_ORDER]


def describe_engines() -> list[dict]:
    """
    Mô tả mọi engine kèm trạng thái khả dụng — dùng cho ``GET /engines``.

    ``is_available()`` của mỗi engine cam kết không ném exception (xem base.py),
    nhưng vẫn bọc try để một engine hỏng không làm sập cả endpoint.
    """
    out: list[dict] = []
    for name in ENGINE_ORDER:
        try:
            out.append(get_engine(name).describe())
        except Exception as exc:  # noqa: BLE001 - engine lỗi không được kéo sập API
            out.append(
                {
                    "name": name,
                    "display_name": name,
                    "description": "",
                    "available": False,
                    "unavailable_reason": f"Lỗi khởi tạo engine: {exc}",
                    "capabilities": {},
                }
            )
    return out


def pick_default_engine() -> TtsEngine | None:
    """Chọn engine khả dụng đầu tiên theo ENGINE_ORDER (offline được ưu tiên)."""
    for name in ENGINE_ORDER:
        engine = get_engine(name)
        try:
            if engine.is_available():
                return engine
        except Exception:  # noqa: BLE001 - engine lỗi thì bỏ qua, thử engine kế tiếp
            continue
    return None
