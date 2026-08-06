"""
Engine VietTTS (dangvansam/viet-tts): chất lượng cao + nhân bản giọng.

Repo: https://github.com/dangvansam/viet-tts — clone trong AI_Backend/external/viet-tts.

Engine này chạy như một HTTP server riêng (tương thích định dạng OpenAI TTS API)
ở port 8298. VoiceCraft đóng vai client: nếu phát hiện server đang chạy thì dùng,
không thì báo engine chưa khả dụng kèm hướng dẫn khởi động. Cách này tránh việc
nhồi bộ dependency nặng (torch, GPU) của VietTTS vào chung môi trường FastAPI.

⚠️ LICENSE: mã nguồn Apache 2.0, nhưng model pre-trained và audio mẫu là
CC BY-NC — CHỈ dùng phi thương mại. Không dùng cho sản phẩm bán ra.
"""

from __future__ import annotations

import os

from ..config import EXTERNAL_ENGINES_DIR
from .base import (
    EngineCapabilities,
    EngineUnavailableError,
    SynthesisRequest,
    SynthesisResult,
    TtsEngine,
    VoiceInfo,
)

try:
    import httpx

    _HTTPX_OK = True
except ImportError:
    _HTTPX_OK = False

VIETTTS_DIR = EXTERNAL_ENGINES_DIR / "viet-tts"

# Port mặc định của viettts server (theo docker-compose của repo)
_DEFAULT_URL = os.environ.get("VOICECRAFT_VIETTTS_URL", "http://127.0.0.1:8298")

# Giọng mẫu có sẵn trong repo. Danh sách đầy đủ lấy động qua /v1/voices khi
# server đang chạy; đây là bản dự phòng để UI vẫn có gì đó hiển thị.
_FALLBACK_VOICES = [
    ("nu-nhe-nhang", "Nữ nhẹ nhàng", "Female", "Bắc"),
    ("nam-truyen-cam", "Nam truyền cảm", "Male", "Bắc"),
    ("nu-calm", "Nữ điềm tĩnh", "Female", "Bắc"),
    ("quynh", "Quỳnh", "Female", "Bắc"),
    ("son-tung-mtp", "Nam trẻ", "Male", "Bắc"),
    ("speechify_10", "Speechify 10", "Female", ""),
]


class VietTtsEngine(TtsEngine):
    name = "viettts"
    display_name = "VietTTS (Offline server, phi thương mại)"
    description = (
        "Server VietTTS local, chất lượng cao + nhân bản giọng. "
        "Model theo license CC BY-NC: chỉ dùng phi thương mại."
    )

    def __init__(self) -> None:
        super().__init__()
        self._base_url = _DEFAULT_URL.rstrip("/")
        self._voice_cache: list[VoiceInfo] = []

    @property
    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            offline=True,
            supports_rate=True,
            supports_pitch=False,
            supports_cloning=True,
            prefers_gpu=True,
            mime="audio/wav",
            sample_rate=24000,
        )

    def is_available(self) -> bool:
        if not _HTTPX_OK:
            self._unavailable_reason = "Chưa cài httpx. Chạy: pip install httpx"
            return False
        if not VIETTTS_DIR.is_dir():
            self._unavailable_reason = (
                f"Chưa clone VietTTS vào {VIETTTS_DIR}. "
                "Chạy scripts/setup_engines.ps1 -Engine viettts"
            )
            return False
        if not self._ping():
            self._unavailable_reason = (
                f"Server VietTTS chưa chạy tại {self._base_url}. "
                "Khởi động bằng: docker compose up -d (trong AI_Backend/external/viet-tts) "
                "hoặc: viettts server --host 127.0.0.1 --port 8298"
            )
            return False
        return True

    def _ping(self) -> bool:
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(f"{self._base_url}/v1/voices")
                return resp.status_code < 500
        except Exception:  # noqa: BLE001 - server chưa chạy là trạng thái bình thường
            return False

    def list_voices(self) -> list[VoiceInfo]:
        if not _HTTPX_OK or not VIETTTS_DIR.is_dir():
            return []
        if self._voice_cache:
            return self._voice_cache

        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(f"{self._base_url}/v1/voices")
                resp.raise_for_status()
                data = resp.json()
            names = data if isinstance(data, list) else data.get("voices", [])
            voices = [
                VoiceInfo(
                    id=str(n), name=f"{n} (VietTTS)", lang="vi-VN", engine=self.name
                )
                for n in names
            ]
            if voices:
                self._voice_cache = voices
                return voices
        except Exception as exc:  # noqa: BLE001
            self._unavailable_reason = f"Không lấy được danh sách giọng VietTTS: {exc}"

        return [
            VoiceInfo(id=vid, name=f"{name} (VietTTS)", lang="vi-VN",
                      gender=g, engine=self.name, region=r)
            for vid, name, g, r in _FALLBACK_VOICES
        ]

    async def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        if not self.is_available():
            raise EngineUnavailableError(self._unavailable_reason)

        # VietTTS theo chuẩn OpenAI TTS: POST /v1/audio/speech
        payload: dict[str, object] = {
            "model": "tts-1",
            "input": req.text,
            "voice": req.voice,
            "speed": 1.0 + max(-45, min(45, req.rate)) / 100.0,
            "response_format": "wav",
        }

        try:
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.post(
                    f"{self._base_url}/v1/audio/speech", json=payload
                )
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"VietTTS trả về {resp.status_code}: {resp.text[:400]}"
                    )
                audio = resp.content
        except httpx.RequestError as exc:
            raise EngineUnavailableError(
                f"Mất kết nối tới server VietTTS ({self._base_url}): {exc}"
            ) from exc

        if not audio:
            raise RuntimeError("VietTTS trả về audio rỗng.")
        return SynthesisResult(audio=audio, mime="audio/wav", sample_rate=24000)
