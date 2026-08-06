"""
Engine Piper: VITS/ONNX chạy hoàn toàn OFFLINE trên CPU.

Đây là engine offline thực dụng nhất trong hệ thống: chỉ cần một cặp file
``.onnx`` + ``.onnx.json`` là chạy được, không cần GPU, không gọi mạng, không
phụ thuộc Hugging Face Hub. Model tiếng Việt lấy từ dự án
https://github.com/phatjkk/vits-tts-vietnamese (fine-tune VITS cho tiếng Việt)
hoặc từ bộ voice chính thức của https://github.com/rhasspy/piper.

Cách cài: xem scripts/setup_engines.ps1
"""

from __future__ import annotations

import asyncio
import io
import json
import wave
from pathlib import Path

from ..config import MODELS_DIR
from .base import (
    EngineCapabilities,
    EngineUnavailableError,
    SynthesisRequest,
    SynthesisResult,
    TtsEngine,
    VoiceInfo,
)

try:
    import numpy as np
    import onnxruntime as ort

    _ORT_OK = True
    _ORT_ERR = ""
except ImportError as exc:
    _ORT_OK = False
    _ORT_ERR = str(exc)

# Thư mục chứa model Piper: AI_Backend/models/piper/<tên>.onnx
PIPER_MODELS_DIR = MODELS_DIR / "piper"

# Ký tự đặc biệt trong bộ phoneme của Piper (eSpeak IPA)
_PAD = "_"
_BOS = "^"
_EOS = "$"


class PiperEngine(TtsEngine):
    name = "piper"
    display_name = "Piper VITS (Offline)"
    description = (
        "VITS/ONNX chạy offline 100% trên CPU, không cần GPU và không gọi mạng."
    )

    def __init__(self) -> None:
        super().__init__()
        # Cache session ONNX theo voice id — tải model rất chậm nên chỉ tải 1 lần
        self._sessions: dict[str, tuple[ort.InferenceSession, dict]] = {}
        # EspeakPhonemizer nạp dữ liệu espeak-ng khi khởi tạo → giữ lại dùng lại
        self._phonemizer = None

    @property
    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            offline=True,
            supports_rate=True,
            # Piper điều khiển cao độ gián tiếp qua noise_w, không phải pitch thật
            supports_pitch=False,
            supports_cloning=False,
            prefers_gpu=False,
            mime="audio/wav",
            sample_rate=22050,
        )

    def _model_files(self) -> list[Path]:
        if not PIPER_MODELS_DIR.is_dir():
            return []
        return sorted(
            p for p in PIPER_MODELS_DIR.glob("*.onnx") if (p.with_suffix(".onnx.json")).exists()
        )

    def is_available(self) -> bool:
        if not _ORT_OK:
            self._unavailable_reason = (
                f"Chưa cài onnxruntime/numpy ({_ORT_ERR}). "
                "Chạy: pip install onnxruntime numpy"
            )
            return False
        if not self._model_files():
            self._unavailable_reason = (
                f"Chưa có model Piper trong {PIPER_MODELS_DIR}. "
                "Chạy scripts/setup_engines.ps1 -Engine piper để tải model tiếng Việt."
            )
            return False
        return True

    def list_voices(self) -> list[VoiceInfo]:
        if not self.is_available():
            return []
        voices: list[VoiceInfo] = []
        for onnx_path in self._model_files():
            cfg = self._load_config(onnx_path)
            lang = (
                cfg.get("espeak", {}).get("voice")
                or cfg.get("language", {}).get("code")
                or "vi-VN"
            )
            speakers = cfg.get("speaker_id_map") or {}
            if speakers:
                # Model multi-speaker: mỗi speaker là một giọng riêng trên UI
                for spk_name, spk_id in speakers.items():
                    voices.append(
                        VoiceInfo(
                            id=f"{onnx_path.stem}#{spk_id}",
                            name=f"{onnx_path.stem} — {spk_name} (Offline)",
                            lang=lang,
                            engine=self.name,
                        )
                    )
            else:
                voices.append(
                    VoiceInfo(
                        id=onnx_path.stem,
                        name=f"{onnx_path.stem} (Offline)",
                        lang=lang,
                        engine=self.name,
                    )
                )
        return voices

    def _load_config(self, onnx_path: Path) -> dict:
        try:
            return json.loads(onnx_path.with_suffix(".onnx.json").read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise EngineUnavailableError(
                f"Không đọc được cấu hình model {onnx_path.name}: {exc}"
            ) from exc

    def _resolve(self, voice: str) -> tuple[Path, int | None]:
        """Tách voice id dạng ``model#speaker_id`` thành đường dẫn model + speaker."""
        speaker_id: int | None = None
        stem = voice
        if "#" in voice:
            stem, _, raw = voice.partition("#")
            try:
                speaker_id = int(raw)
            except ValueError:
                speaker_id = None

        path = PIPER_MODELS_DIR / f"{stem}.onnx"
        if not path.exists():
            models = self._model_files()
            if not models:
                raise EngineUnavailableError(self._unavailable_reason or "Chưa có model Piper.")
            # Không tìm thấy model yêu cầu thì dùng model đầu tiên thay vì crash
            path = models[0]
        return path, speaker_id

    def _get_session(self, onnx_path: Path):
        key = str(onnx_path)
        if key not in self._sessions:
            opts = ort.SessionOptions()
            opts.log_severity_level = 3  # chỉ log lỗi, tránh spam stderr
            session = ort.InferenceSession(
                str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            self._sessions[key] = (session, self._load_config(onnx_path))
        return self._sessions[key]

    def _espeak_phonemes(self, text: str, voice: str) -> list[str] | None:
        """
        Phoneme hoá bằng eSpeak-ng, thử lần lượt các API có thể có trên máy.

        Hai gói khác nhau cùng làm việc này: ``piper`` (>=1.6, chạy được trên
        Windows) và ``piper_phonemize`` (bản cũ, chỉ có wheel Linux). Trả về None
        nếu không gói nào dùng được — khi đó gọi bên ngoài sẽ lùi về fallback.
        """
        try:
            from piper.phonemize_espeak import EspeakPhonemizer

            if self._phonemizer is None:
                self._phonemizer = EspeakPhonemizer()
            # Lưu ý thứ tự tham số là (voice, text), ngược với piper_phonemize
            return [p for sent in self._phonemizer.phonemize(voice, text) for p in sent]
        except ImportError:
            pass
        except (RuntimeError, OSError) as exc:
            # Thiếu dữ liệu espeak-ng hoặc voice không tồn tại — không nên chết
            print(f"[piper] eSpeak lỗi ({exc}), dùng fallback ánh xạ ký tự.")
            return None

        try:
            from piper_phonemize import phonemize_espeak

            return [p for sent in phonemize_espeak(text, voice) for p in sent]
        except ImportError:
            return None

    def _phonemize(self, text: str, cfg: dict) -> list[int]:
        """
        Chuyển text thành chuỗi id phoneme.

        Piper dùng eSpeak-ng để phoneme hoá. Nếu máy có gói phonemizer thì dùng
        bản chuẩn; nếu không, lùi về ánh xạ ký tự trực tiếp — chất lượng thấp
        hơn nhiều nhưng vẫn phát ra tiếng, tốt hơn là văng lỗi.
        """
        id_map: dict[str, list[int]] = cfg.get("phoneme_id_map", {})
        if not id_map:
            raise EngineUnavailableError(
                "Cấu hình model thiếu phoneme_id_map — file .onnx.json không hợp lệ."
            )

        voice = cfg.get("espeak", {}).get("voice", "vi")
        phonemes = self._espeak_phonemes(text, voice)
        if phonemes is None:
            # Fallback: coi từng ký tự là một phoneme nếu bảng ánh xạ có ký tự đó
            phonemes = list(text)

        ids: list[int] = list(id_map.get(_BOS, [1]))
        pad = id_map.get(_PAD, [0])
        for ph in phonemes:
            mapped = id_map.get(ph)
            if mapped is None:
                continue
            ids.extend(mapped)
            ids.extend(pad)
        ids.extend(id_map.get(_EOS, [2]))
        return ids

    def _infer_sync(self, req: SynthesisRequest) -> SynthesisResult:
        onnx_path, speaker_id = self._resolve(req.voice)
        session, cfg = self._get_session(onnx_path)

        ids = self._phonemize(req.text, cfg)
        if len(ids) <= 2:
            raise RuntimeError(
                "Không phoneme hoá được văn bản. Cài piper-phonemize để hỗ trợ tiếng Việt: "
                "pip install piper-phonemize"
            )

        inference = cfg.get("inference", {})
        noise_scale = float(inference.get("noise_scale", 0.667))
        noise_w = float(inference.get("noise_w", 0.8))
        base_length = float(inference.get("length_scale", 1.0))

        # rate dương = đọc nhanh hơn = length_scale nhỏ hơn (quan hệ nghịch đảo)
        length_scale = base_length / (1.0 + max(-45, min(45, req.rate)) / 100.0)

        inputs: dict[str, "np.ndarray"] = {
            "input": np.array([ids], dtype=np.int64),
            "input_lengths": np.array([len(ids)], dtype=np.int64),
            "scales": np.array([noise_scale, length_scale, noise_w], dtype=np.float32),
        }
        if speaker_id is not None:
            inputs["sid"] = np.array([speaker_id], dtype=np.int64)

        audio = session.run(None, inputs)[0].squeeze()

        # Chuẩn hoá về int16 PCM để đóng gói WAV
        peak = float(np.abs(audio).max()) or 1.0
        pcm = (audio / peak * 32767.0 * 0.95).astype(np.int16)

        sample_rate = int(cfg.get("audio", {}).get("sample_rate", 22050))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm.tobytes())

        return SynthesisResult(
            audio=buf.getvalue(), mime="audio/wav", sample_rate=sample_rate
        )

    async def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        if not self.is_available():
            raise EngineUnavailableError(self._unavailable_reason)
        # Inference ONNX là CPU-bound và blocking → đẩy sang thread để không
        # chặn event loop của uvicorn (nếu chặn, health-check sẽ timeout)
        return await asyncio.to_thread(self._infer_sync, req)
