"""
Engine VieNeu-TTS: chạy on-device, hỗ trợ nhân bản giọng (voice cloning) tức thì.

Repo: https://github.com/pnnbao97/VieNeu-TTS (đã là submodule ``VieNeu-TTS/``).

Lưu ý quan trọng về tính "offline": VieNeu suy luận local bằng ONNX, nhưng lần
chạy đầu tiên phải tải model từ Hugging Face Hub về cache. Sau khi model đã nằm
trong cache thì chạy offline hoàn toàn — với điều kiện đặt HF_HUB_OFFLINE=1,
nếu không thư viện vẫn gửi request kiểm tra cập nhật và crash khi mất mạng.
``config.configure_hf_offline_if_needed()`` xử lý việc này.

Engine gọi VieNeu qua subprocess thay vì import trực tiếp, vì VieNeu có bộ
dependency riêng (torch, onnxruntime phiên bản cụ thể) dễ xung đột với FastAPI.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from ..config import VIENEU_DIR, has_network
from .base import (
    EngineCapabilities,
    EngineUnavailableError,
    SynthesisRequest,
    SynthesisResult,
    TtsEngine,
    VoiceInfo,
)

# 14 giọng preset của VieNeu-TTS v3 Turbo. ID phải khớp CHÍNH XÁC key trong
# src/vieneu/assets/voices_v3_turbo.json — có dấu tiếng Việt, không phải slug.
# Sai một ký tự là VieNeu ném ValueError "Voice not found".
_PRESET_VOICES: list[tuple[str, str, str, str]] = [
    ("Phạm Tuyên", "Phạm Tuyên (Nam · Tự nhiên)", "Male", "Bắc"),
    ("Minh Đức", "Minh Đức (Nam · Tin tức)", "Male", "Bắc"),
    ("Thanh Bình", "Thanh Bình (Nam · Kể chuyện)", "Male", "Bắc"),
    ("Thái Sơn", "Thái Sơn (Nam · Kể chuyện)", "Male", "Nam"),
    ("Xuân Vĩnh", "Xuân Vĩnh (Nam · Tự nhiên)", "Male", "Nam"),
    ("Minh Triết", "Minh Triết (Nam · Tin tức)", "Male", "Nam"),
    ("Quang Sơn", "Quang Sơn (Nam · Tự nhiên)", "Male", "Trung"),
    ("Trúc Ly", "Trúc Ly (Nữ · Tự nhiên)", "Female", "Bắc"),
    ("Đoan Trang", "Đoan Trang (Nữ · Tự nhiên)", "Female", "Bắc"),
    ("Ngọc Linh", "Ngọc Linh (Nữ · Kể chuyện)", "Female", "Bắc"),
    ("Mai Anh", "Mai Anh (Nữ · Tin tức)", "Female", "Bắc"),
    ("Thục Đoan", "Thục Đoan (Nữ · Kể chuyện)", "Female", "Nam"),
    ("Thùy Dung", "Thùy Dung (Nữ · Tin tức)", "Female", "Nam"),
    ("Ngọc Trân", "Ngọc Trân (Nữ · Tự nhiên)", "Female", "Trung"),
]

# Style VieNeu chấp nhận. Client gửi tên khác (vd "neutral" mặc định của API)
# thì ánh xạ về tu_nhien thay vì để VieNeu văng lỗi.
_STYLES = {"tu_nhien", "doc_truyen", "tin_tuc"}
_STYLE_ALIASES = {
    "neutral": "tu_nhien",
    "natural": "tu_nhien",
    "news": "tin_tuc",
    "story": "doc_truyen",
    "narration": "doc_truyen",
}

# VieNeu-TTS v3 Turbo xuất 48 kHz (v2 là 24 kHz) — client phải biết đúng số này
_SAMPLE_RATE = 48000

# Thời gian tối đa cho một lần tổng hợp (giây). Lần đầu phải tải model nên dài hơn.
_TIMEOUT_FIRST_RUN = 600
_TIMEOUT_NORMAL = 180


def _normalize_style(raw: str) -> str:
    style = (raw or "").strip().lower()
    style = _STYLE_ALIASES.get(style, style)
    return style if style in _STYLES else "tu_nhien"



class VieNeuEngine(TtsEngine):
    name = "vieneu"
    display_name = "VieNeu-TTS (On-device + Cloning)"
    description = (
        "Suy luận local trên CPU, hỗ trợ nhân bản giọng từ mẫu audio. "
        "Cần tải model một lần đầu (có mạng), sau đó chạy offline."
    )

    def __init__(self) -> None:
        super().__init__()
        # Bridge đặt cạnh engine (không nằm trong submodule) để commit được vào
        # repo này; nó tự thêm VieNeu-TTS/src vào sys.path khi chạy.
        self._bridge = Path(__file__).resolve().parent / "vieneu_bridge.py"
        self._model_warmed = False
        # Kết quả _deps_ok() phải cache: is_available() chạy ở mỗi request mà
        # phép kiểm tra lại spawn subprocess (uv run mất vài giây).
        self._deps_cache: bool | None = None

    @property
    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            offline=True,
            # VieNeu v3 không có tham số tốc độ/cao độ; giọng và style quyết định
            # ngữ điệu. Khai báo đúng để UI khoá slider thay vì lừa người dùng.
            supports_rate=False,
            supports_pitch=False,
            supports_cloning=True,
            prefers_gpu=False,
            mime="audio/wav",
            sample_rate=_SAMPLE_RATE,
        )

    def _resolve_python(self) -> str | None:
        """
        Tìm interpreter Python để chạy VieNeu.

        Thứ tự ưu tiên: venv riêng của VieNeu → uv → Python đang chạy backend.
        Phiên bản cũ chỉ gọi ``"python"`` từ PATH nên thường bắt sai interpreter
        không có dependency của VieNeu.
        """
        venv_python = VIENEU_DIR / ".venv" / "Scripts" / "python.exe"
        if venv_python.exists():
            return str(venv_python)
        venv_posix = VIENEU_DIR / ".venv" / "bin" / "python"
        if venv_posix.exists():
            return str(venv_posix)
        if shutil.which("uv"):
            return "uv"
        return sys.executable

    def is_available(self) -> bool:
        if not (VIENEU_DIR / "src" / "vieneu").is_dir():
            self._unavailable_reason = (
                f"Submodule VieNeu-TTS chưa được checkout tại {VIENEU_DIR}. "
                "Chạy: git submodule update --init --recursive"
            )
            return False
        if not self._bridge.exists():
            self._unavailable_reason = (
                f"Thiếu {self._bridge.name} — file này phải nằm cạnh vieneu_engine.py."
            )
            return False
        if self._resolve_python() is None:
            self._unavailable_reason = "Không tìm thấy Python interpreter cho VieNeu."
            return False
        if not self._deps_ok():
            return False
        return True

    def _deps_ok(self) -> bool:
        if self._deps_cache is None:
            self._deps_cache = self._probe_deps()
        return self._deps_cache

    def _probe_deps(self) -> bool:
        """
        Kiểm tra dependency của VieNeu đã cài chưa (không import vào process này).

        Nếu VieNeu có venv riêng thì coi như đã cài — venv đó tồn tại là do setup
        script tạo. Ngược lại phải hỏi đúng interpreter sẽ chạy bridge; hỏi nhầm
        interpreter khác (vd backend có onnxruntime nhưng ``uv run`` thì không)
        sẽ báo khả dụng sai và chỉ vỡ ra lúc tổng hợp.
        """
        python = self._resolve_python()
        if python is None:
            return False
        if python != "uv" and python != sys.executable:
            return True

        probe = (
            "from importlib.util import find_spec;"
            "print(','.join(m for m in ('onnxruntime','soundfile','sea_g2p')"
            " if find_spec(m) is None))"
        )
        cmd = (["uv", "run", "python", "-c", probe] if python == "uv"
               else [python, "-c", probe])
        try:
            proc = subprocess.run(
                cmd, cwd=str(VIENEU_DIR), capture_output=True,
                text=True, timeout=90,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._unavailable_reason = f"Không kiểm tra được dependency VieNeu: {exc}"
            return False

        if proc.returncode != 0:
            detail = (proc.stderr or "").strip()[-300:] or "(không rõ)"
            self._unavailable_reason = (
                f"Môi trường VieNeu chưa dùng được: {detail}"
            )
            return False

        missing = [m for m in proc.stdout.strip().splitlines()[-1].split(",") if m]
        if missing:
            self._unavailable_reason = (
                f"Thiếu dependency của VieNeu ({', '.join(missing)}). "
                "Chạy: scripts/setup_engines.ps1 -Engine vieneu"
            )
            return False
        return True

    def list_voices(self) -> list[VoiceInfo]:
        if not self.is_available():
            return []
        return [
            VoiceInfo(
                id=vid, name=name, lang="vi-VN", gender=gender,
                engine=self.name, region=region,
            )
            for vid, name, gender, region in _PRESET_VOICES
        ]

    async def synthesize(self, req: SynthesisRequest) -> SynthesisResult:
        if not self.is_available():
            raise EngineUnavailableError(self._unavailable_reason)

        python = self._resolve_python()
        out_path = Path(tempfile.gettempdir()) / f"vieneu_{uuid.uuid4().hex}.wav"

        args: list[str] = []
        if python == "uv":
            args = ["uv", "run", "python", str(self._bridge)]
        else:
            args = [python, str(self._bridge)]

        args += [
            "--text", req.text,
            "--voice", req.voice,
            "--style", _normalize_style(str(req.extra.get("style", ""))),
            "--output", str(out_path),
        ]
        if req.ref_audio:
            args += ["--clone", req.ref_audio]

        env = dict(os.environ)
        env["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        if not has_network():
            # Không có mạng: buộc đọc từ cache, nếu không huggingface_hub sẽ crash
            env["HF_HUB_OFFLINE"] = "1"
            env["TRANSFORMERS_OFFLINE"] = "1"

        timeout = _TIMEOUT_NORMAL if self._model_warmed else _TIMEOUT_FIRST_RUN

        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                cwd=str(VIENEU_DIR),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            # communicate() đọc song song cả hai stream — tránh deadlock khi
            # pipe buffer đầy, đúng lỗi của Services/VieNeuTtsService.cs cũ
            # (ReadToEnd tuần tự rồi mới WaitForExit).
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError as exc:
            raise RuntimeError(
                f"VieNeu tổng hợp quá {timeout}s. Lần chạy đầu cần tải model, "
                "hãy thử lại khi model đã có trong cache."
            ) from exc
        except FileNotFoundError as exc:
            raise EngineUnavailableError(
                f"Không chạy được interpreter '{python}': {exc}"
            ) from exc

        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        stdout = stdout_b.decode("utf-8", errors="replace").strip()

        # Bridge in JSON ở dòng cuối stdout; lấy dòng cuối để bỏ qua log lọt vào
        meta: dict = {}
        if stdout:
            try:
                meta = json.loads(stdout.splitlines()[-1])
            except (json.JSONDecodeError, IndexError):
                meta = {}

        if proc.returncode != 0 or not meta.get("ok", proc.returncode == 0):
            detail = meta.get("error") or stderr[-800:] or "(không có thông tin)"
            raise RuntimeError(f"VieNeu thất bại (exit {proc.returncode}): {detail}")

        if not out_path.exists() or out_path.stat().st_size == 0:
            raise RuntimeError(
                f"VieNeu không tạo được file audio. stderr: {stderr[-800:] or '(rỗng)'}"
            )

        try:
            audio = out_path.read_bytes()
        finally:
            try:
                out_path.unlink()
            except OSError as exc:
                # Xoá file tạm thất bại không ảnh hưởng kết quả, chỉ cần biết
                print(f"[vieneu] Không xoá được file tạm {out_path}: {exc}")

        self._model_warmed = True
        return SynthesisResult(
            audio=audio,
            mime="audio/wav",
            sample_rate=int(meta.get("sample_rate", _SAMPLE_RATE)),
        )
