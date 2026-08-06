"""
Bridge chạy VieNeu-TTS trong process riêng.

Vì sao cần process riêng: VieNeu kéo theo onnxruntime, sea-g2p, huggingface_hub
với phiên bản ghim cụ thể, rất dễ xung đột với môi trường FastAPI của backend.
Tách process cho phép VieNeu dùng venv riêng (``VieNeu-TTS/.venv``) mà backend
không phải cài chung dependency.

Giao thức: nhận tham số qua argv, ghi WAV ra ``--output``, in JSON metadata ra
stdout. Mọi log của thư viện đi ra stderr để stdout luôn là JSON sạch.

Chạy thủ công để kiểm tra:
    python vieneu_bridge.py --text "Xin chào" --voice "Phạm Tuyên" --output out.wav
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Repo VieNeu dùng layout src/ nên phải thêm vào sys.path khi chạy không qua pip.
# File này nằm ở AI_Backend/engines/ còn submodule ở <repo>/VieNeu-TTS/ nên
# không thể lấy theo parent trực tiếp — đi ngược lên tìm thư mục chứa nó.
def _add_vieneu_to_path() -> None:
    here = Path(__file__).resolve()
    candidates = [p / "VieNeu-TTS" / "src" for p in here.parents]
    # Khi engine gọi bridge thì cwd đã là VIENEU_DIR, thử luôn trường hợp đó
    candidates.append(Path.cwd() / "src")
    for src in candidates:
        if (src / "vieneu").is_dir():
            sys.path.insert(0, str(src))
            return


_add_vieneu_to_path()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bridge tổng hợp giọng VieNeu-TTS")
    parser.add_argument("--text", required=True)
    parser.add_argument("--voice", default="")
    # Style của VieNeu v3: tu_nhien | doc_truyen | tin_tuc
    parser.add_argument("--style", default="tu_nhien")
    parser.add_argument("--output", required=True)
    # File audio mẫu để nhân bản giọng; có giá trị này thì --voice bị bỏ qua
    parser.add_argument("--clone", default="")
    parser.add_argument("--mode", default="v3turbo")
    # Chỉ in danh sách giọng rồi thoát — dùng cho engine khi liệt kê voices
    parser.add_argument("--list-voices", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()

    try:
        from vieneu import Vieneu
    except ImportError as exc:
        print(
            json.dumps({"ok": False, "error": f"Chưa cài package vieneu: {exc}"}),
            flush=True,
        )
        return 2

    try:
        tts = Vieneu(mode=args.mode)
    except (RuntimeError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": f"Không khởi tạo được VieNeu: {exc}"}))
        return 3

    if args.list_voices:
        voices = [{"id": vid, "label": label} for label, vid in tts.list_preset_voices()]
        print(json.dumps({"ok": True, "voices": voices}, ensure_ascii=False))
        return 0

    kwargs: dict = {"style": args.style}
    if args.clone:
        kwargs["ref_audio"] = args.clone
    elif args.voice:
        kwargs["voice"] = args.voice

    try:
        wav = tts.infer(args.text, **kwargs)
    except (RuntimeError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": f"Tổng hợp thất bại: {exc}"}))
        return 4

    if wav is None or len(wav) == 0:
        print(json.dumps({"ok": False, "error": "VieNeu trả về audio rỗng."}))
        return 5

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tts.save(wav, out)

    print(
        json.dumps(
            {
                "ok": True,
                "output": str(out),
                "sample_rate": int(getattr(tts, "sample_rate", 48000)),
                "samples": int(len(wav)),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
