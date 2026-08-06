"""
Hợp đồng chung (contract) cho mọi engine TTS trong VoiceCraft.

Mọi engine — dù là dịch vụ online (edge-tts) hay mô hình deep learning chạy
local (Piper, VieNeu, viXTTS) — đều phải tuân theo interface này. Nhờ vậy
tầng FastAPI và ứng dụng C# không cần biết bên dưới là engine nào.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class VoiceInfo:
    """Thông tin một giọng đọc mà engine cung cấp."""

    id: str
    name: str
    lang: str = "vi-VN"
    gender: str = "Unknown"
    engine: str = ""
    # Vùng miền (Bắc/Trung/Nam) — chỉ có ý nghĩa với engine tiếng Việt
    region: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EngineCapabilities:
    """
    Khả năng của engine. UI dùng thông tin này để bật/tắt các slider.

    Mục đích là chấm dứt tình trạng người dùng kéo slider mà không có tác dụng
    gì — đúng lỗi của phiên bản cũ: slider Cao giọng vô tác dụng với engine
    Windows, slider Âm lượng vô tác dụng với engine AI.
    """

    offline: bool = False
    supports_rate: bool = False
    supports_pitch: bool = False
    supports_cloning: bool = False
    # Engine cần GPU để chạy ở tốc độ chấp nhận được
    prefers_gpu: bool = False
    # Định dạng audio engine trả về
    mime: str = "audio/wav"
    sample_rate: int = 24000

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SynthesisRequest:
    """Một yêu cầu tổng hợp giọng nói đã được chuẩn hoá."""

    text: str
    voice: str
    # Tốc độ đọc, phần trăm so với mặc định: -50 .. +50
    rate: int = 0
    # Cao độ: Hz (edge-tts) hoặc semitone tương đối: -50 .. +50
    pitch: int = 0
    # Đường dẫn file audio mẫu để nhân bản giọng (voice cloning)
    ref_audio: str | None = None
    # Tham số riêng của từng engine, không bắt buộc
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class SynthesisResult:
    """Kết quả tổng hợp: audio thô kèm metadata để client chọn decoder."""

    audio: bytes
    mime: str = "audio/wav"
    sample_rate: int = 24000


class EngineUnavailableError(RuntimeError):
    """
    Engine chưa được cài đặt hoặc thiếu dependency.

    Dùng exception riêng (thay vì Exception chung) để tầng API phân biệt được
    "engine chưa cài" (HTTP 503, hướng dẫn người dùng cài) với "lỗi tổng hợp
    thật sự" (HTTP 500).
    """


class TtsEngine(ABC):
    """Lớp cơ sở cho mọi engine TTS."""

    # Mã định danh dùng trong API, ví dụ: "edge", "piper", "vieneu"
    name: str = "unknown"
    # Tên hiển thị trên UI
    display_name: str = "Unknown Engine"
    # Mô tả ngắn để hiện tooltip
    description: str = ""

    def __init__(self) -> None:
        self._unavailable_reason: str = ""

    @property
    @abstractmethod
    def capabilities(self) -> EngineCapabilities:
        """Khả năng của engine (offline, hỗ trợ pitch, cloning...)."""

    @abstractmethod
    def is_available(self) -> bool:
        """
        Kiểm tra engine có dùng được trên máy này hay không.

        Phải KHÔNG raise: nếu thiếu dependency thì trả về False và ghi lý do
        vào ``self._unavailable_reason`` để API báo cáo cho người dùng. Hàm này
        được gọi lúc khởi động nên phải nhanh (tuyệt đối không tải model).
        """

    @property
    def unavailable_reason(self) -> str:
        return self._unavailable_reason

    @abstractmethod
    def list_voices(self) -> list[VoiceInfo]:
        """Danh sách giọng đọc. Trả về list rỗng nếu engine không khả dụng."""

    @abstractmethod
    async def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        """Tổng hợp giọng nói. Raise EngineUnavailableError nếu chưa cài đặt."""

    def describe(self) -> dict[str, Any]:
        """Mô tả engine cho endpoint /engines."""
        available = self.is_available()
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "available": available,
            "unavailable_reason": "" if available else self._unavailable_reason,
            "capabilities": self.capabilities.to_dict(),
        }
