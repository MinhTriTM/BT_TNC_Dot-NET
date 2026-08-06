"""
Cấu hình tập trung cho AI Backend.

Mọi giá trị đều có thể ghi đè bằng biến môi trường, nhằm loại bỏ việc hardcode
port 8000 như phiên bản cũ (port bị hardcode ở cả main.py lẫn AiTtsService.cs,
khiến không thể đổi khi trùng port với ứng dụng khác).
"""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass
from pathlib import Path

# Thư mục AI_Backend — mọi đường dẫn khác suy ra từ đây, không hardcode tuyệt đối
BACKEND_DIR = Path(__file__).resolve().parent

# Thư mục gốc của repo (chứa VoiceCraft_TTS, VieNeu-TTS...)
PROJECT_ROOT = BACKEND_DIR.parent

# Nơi chứa các engine được clone thêm từ GitHub
EXTERNAL_ENGINES_DIR = Path(
    os.environ.get("VOICECRAFT_ENGINES_DIR", str(BACKEND_DIR / "external"))
)

# Nơi lưu model đã tải (Piper .onnx, checkpoint...)
MODELS_DIR = Path(os.environ.get("VOICECRAFT_MODELS_DIR", str(BACKEND_DIR / "models")))

# Submodule VieNeu-TTS có sẵn trong repo
VIENEU_DIR = Path(os.environ.get("VOICECRAFT_VIENEU_DIR", str(PROJECT_ROOT / "VieNeu-TTS")))


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "info"

    @classmethod
    def from_env(cls) -> "ServerConfig":
        return cls(
            host=os.environ.get("VOICECRAFT_HOST", "127.0.0.1"),
            port=int(os.environ.get("VOICECRAFT_PORT", "8000")),
            log_level=os.environ.get("VOICECRAFT_LOG_LEVEL", "info"),
        )


def ensure_dirs() -> None:
    """Tạo sẵn các thư mục cần thiết để engine không phải tự lo."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    EXTERNAL_ENGINES_DIR.mkdir(parents=True, exist_ok=True)


def has_network(timeout: float = 1.5) -> bool:
    """Kiểm tra nhanh có kết nối internet hay không."""
    try:
        with socket.create_connection(("1.1.1.1", 53), timeout=timeout):
            return True
    except OSError:
        # Không có mạng là trạng thái bình thường, không phải lỗi cần log
        return False


def configure_hf_offline_if_needed() -> bool:
    """
    Bật chế độ offline cho Hugging Face Hub khi máy không có mạng.

    Lý do: các engine như VieNeu tải model qua huggingface_hub. Kể cả khi model
    đã nằm trong cache, thư viện vẫn gửi request kiểm tra cập nhật và sẽ crash
    khi mất mạng — đúng nguyên nhân "tắt mạng là app chết" ghi trong
    Lich_Su_Truy_Van/Q8. Trả về True nếu đã bật chế độ offline.
    """
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    if has_network():
        return False
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    return True
