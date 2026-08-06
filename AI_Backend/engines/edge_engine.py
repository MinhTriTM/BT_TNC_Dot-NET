"""Engine edge-tts: giọng neural của Microsoft Edge. Chất lượng cao nhưng ONLINE."""

from __future__ import annotations

from .base import (
    EngineCapabilities,
    EngineUnavailableError,
    SynthesisRequest,
    SynthesisResult,
    TtsEngine,
    VoiceInfo,
)

try:
    import edge_tts

    _EDGE_OK = True
    _EDGE_ERR = ""
except ImportError as exc:
    _EDGE_OK = False
    _EDGE_ERR = str(exc)


# Danh sách dự phòng khi không gọi được VoicesManager (ví dụ mất mạng tạm thời)
_FALLBACK_VOICES = [
    ("vi-VN-HoaiMyNeural", "Hoài My (Nữ)", "vi-VN", "Female", "Bắc"),
    ("vi-VN-NamMinhNeural", "Nam Minh (Nam)", "vi-VN", "Male", "Bắc"),
    ("en-US-AvaNeural", "Ava (Female)", "en-US", "Female", ""),
    ("en-US-AndrewNeural", "Andrew (Male)", "en-US", "Male", ""),
    ("en-US-EmmaNeural", "Emma (Female)", "en-US", "Female", ""),
    ("en-GB-SoniaNeural", "Sonia (Female)", "en-GB", "Female", ""),
    ("ja-JP-NanamiNeural", "Nanami (Female)", "ja-JP", "Female", ""),
    ("zh-CN-XiaoxiaoNeural", "Xiaoxiao (Female)", "zh-CN", "Female", ""),
]

# Các locale được hiển thị ngoài tiếng Việt, tránh danh sách dài hàng trăm giọng
_EXTRA_LOCALES = {"en-US", "en-GB", "ja-JP", "zh-CN", "fr-FR", "de-DE", "ko-KR"}


class EdgeTtsEngine(TtsEngine):
    name = "edge"
    display_name = "Edge Neural (Online)"
    description = "Giọng neural Microsoft Edge, chất lượng cao — BẮT BUỘC có internet."

    def __init__(self) -> None:
        super().__init__()
        self._voice_cache: list[VoiceInfo] = []

    @property
    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            offline=False,
            supports_rate=True,
            supports_pitch=True,
            supports_cloning=False,
            mime="audio/mpeg",
            sample_rate=24000,
        )

    def is_available(self) -> bool:
        if not _EDGE_OK:
            self._unavailable_reason = (
                f"Chưa cài thư viện edge-tts ({_EDGE_ERR}). Chạy: pip install edge-tts"
            )
            return False
        return True

    def list_voices(self) -> list[VoiceInfo]:
        """
        Trả về danh sách dự phòng (đồng bộ).

        Danh sách đầy đủ cần gọi mạng nên được lấy qua ``list_voices_async``;
        tầng API sẽ ưu tiên bản async và tự lùi về đây khi thất bại.
        """
        if not self.is_available():
            return []
        if self._voice_cache:
            return self._voice_cache
        return [
            VoiceInfo(id=i, name=n, lang=lg, gender=g, engine=self.name, region=r)
            for i, n, lg, g, r in _FALLBACK_VOICES
        ]

    async def list_voices_async(self) -> list[VoiceInfo]:
        """Lấy danh sách giọng thật từ dịch vụ Edge, ưu tiên tiếng Việt lên đầu."""
        if not self.is_available():
            return []
        if self._voice_cache:
            return self._voice_cache

        try:
            manager = await edge_tts.VoicesManager.create()
        except Exception as exc:  # noqa: BLE001 - mất mạng/DNS/timeout đều lùi về fallback
            self._unavailable_reason = f"Không tải được danh sách giọng: {exc}"
            return self.list_voices()

        vi: list[VoiceInfo] = []
        other: list[VoiceInfo] = []
        for v in manager.voices:
            locale = v.get("Locale", "")
            info = VoiceInfo(
                id=v["ShortName"],
                name=f"{locale} - {v.get('FriendlyName', v['ShortName'])}",
                lang=locale,
                gender=v.get("Gender", "Unknown"),
                engine=self.name,
            )
            if locale == "vi-VN":
                vi.append(info)
            elif locale in _EXTRA_LOCALES:
                other.append(info)

        result = vi + other
        if result:
            self._voice_cache = result
            return result
        return self.list_voices()

    async def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        if not self.is_available():
            raise EngineUnavailableError(self._unavailable_reason)

        # edge-tts yêu cầu định dạng có dấu tường minh: "+10%", "-5Hz"
        rate_str = f"{req.rate:+d}%"
        pitch_str = f"{req.pitch:+d}Hz"

        communicate = edge_tts.Communicate(
            req.text, req.voice, rate=rate_str, pitch=pitch_str
        )
        buf = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])

        if not buf:
            raise RuntimeError(
                "Edge TTS không trả về audio. Kiểm tra kết nối mạng và mã giọng."
            )
        return SynthesisResult(audio=bytes(buf), mime="audio/mpeg", sample_rate=24000)
