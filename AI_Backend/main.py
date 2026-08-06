"""
VoiceCraft AI TTS Backend — API đa engine.

Thay đổi so với bản 1.0:
  * Không còn hardcode edge-tts: engine chọn qua registry (piper/vieneu/viettts/edge).
  * Không còn hardcode port 8000: đọc từ ServerConfig.from_env().
  * CORS chỉ mở cho localhost thay vì "*" — backend chạy trên máy người dùng,
    mở toàn bộ origin nghĩa là mọi website đang mở đều gọi được API này.
  * Có GET /engines để client biết engine nào khả dụng và hỗ trợ tính năng gì
    (UI dùng thông tin này để khoá slider vô nghĩa, ví dụ pitch với Piper).
  * Phân biệt 503 (engine chưa cài/chưa chạy) với 500 (lỗi thật khi tổng hợp).

Chạy: python -m AI_Backend.main   (từ thư mục gốc repo)
      hoặc: python AI_Backend/main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Cho phép chạy trực tiếp "python AI_Backend/main.py": thêm thư mục gốc repo vào
# sys.path để relative import của package hoạt động.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "AI_Backend"

from .config import ServerConfig, configure_hf_offline_if_needed, ensure_dirs  # noqa: E402
from .engines import (  # noqa: E402
    EngineUnavailableError,
    SynthesisRequest,
    describe_engines,
    get_engine,
    pick_default_engine,
)

try:
    from fastapi import FastAPI, HTTPException, Response
    from fastapi.middleware.cors import CORSMiddleware
    from pydantic import BaseModel, Field

    FASTAPI_AVAILABLE = True
    FASTAPI_ERR = ""
except ImportError as exc:
    FASTAPI_AVAILABLE = False
    FASTAPI_ERR = str(exc)


# Chỉ cho phép origin cục bộ: backend này phục vụ ứng dụng desktop trên cùng máy,
# mở allow_origins=["*"] như bản cũ nghĩa là mọi trang web đang mở đều gọi được.
_LOCAL_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"


if FASTAPI_AVAILABLE:

    class TTSRequest(BaseModel):
        """Payload tổng hợp giọng nói. ``engine`` rỗng = tự chọn engine tốt nhất."""

        text: str = Field(..., min_length=1, max_length=20000)
        voice: str = ""
        engine: str = ""
        rate: int = Field(0, ge=-100, le=100)
        pitch: int = Field(0, ge=-100, le=100)
        # Đường dẫn file audio mẫu để nhân bản giọng (chỉ engine hỗ trợ cloning)
        ref_audio: str | None = None
        style: str = "neutral"

    app = FastAPI(
        title="VoiceCraft AI TTS Engine",
        description="Backend đa engine: Piper (offline), VieNeu, VietTTS, Edge",
        version="2.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_LOCAL_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.get("/")
    async def read_root() -> dict:
        default = pick_default_engine()
        return {
            "service": "VoiceCraft AI TTS Engine",
            "version": "2.0.0",
            "status": "online",
            "default_engine": default.name if default else None,
            "engines": [e["name"] for e in describe_engines() if e["available"]],
        }

    @app.get("/health")
    async def health() -> dict:
        """Endpoint nhẹ cho PythonBackendManager poll — không đụng tới engine."""
        return {"status": "ok"}

    @app.get("/engines")
    async def engines() -> dict:
        return {"engines": describe_engines()}

    @app.get("/voices")
    async def get_voices(engine: str = "") -> dict:
        """
        Danh sách giọng. Không truyền ``engine`` thì gộp giọng của mọi engine
        khả dụng, để UI hiển thị một danh sách thống nhất.
        """
        names = [engine] if engine else [
            e["name"] for e in describe_engines() if e["available"]
        ]
        out: list[dict] = []
        for name in names:
            try:
                eng = get_engine(name)
            except KeyError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            # Edge có bản async lấy danh sách đầy đủ từ server Microsoft
            lister = getattr(eng, "list_voices_async", None)
            try:
                items = await lister() if lister else eng.list_voices()
            except Exception as exc:  # noqa: BLE001 - một engine hỏng không chặn phần còn lại
                print(f"[voices] Bỏ qua engine {name}: {exc}")
                continue
            out.extend(v.to_dict() for v in items)

        return {"voices": out, "count": len(out)}

    @app.post("/synthesize")
    async def synthesize(req: TTSRequest) -> Response:
        if req.engine:
            try:
                eng = get_engine(req.engine)
            except KeyError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            eng = pick_default_engine()
            if eng is None:
                raise HTTPException(
                    status_code=503,
                    detail="Không có engine TTS nào khả dụng. "
                    "Chạy scripts/setup_engines.ps1 để cài đặt.",
                )

        voice = req.voice
        if not voice:
            available = eng.list_voices()
            if not available:
                raise HTTPException(
                    status_code=503,
                    detail=f"Engine {eng.name} chưa có giọng nào: {eng.unavailable_reason}",
                )
            voice = available[0].id

        request = SynthesisRequest(
            text=req.text,
            voice=voice,
            rate=req.rate,
            pitch=req.pitch,
            ref_audio=req.ref_audio,
            extra={"style": req.style},
        )

        try:
            result = await eng.synthesize(request)
        except EngineUnavailableError as exc:
            # 503: engine chưa cài/chưa chạy — client gợi ý người dùng cài đặt
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - lỗi thật khi tổng hợp
            raise HTTPException(
                status_code=500, detail=f"Tổng hợp thất bại ({eng.name}): {exc}"
            ) from exc

        # Client dùng header X-TTS-Engine + Content-Type để chọn decoder audio
        return Response(
            content=result.audio,
            media_type=result.mime,
            headers={
                "X-TTS-Engine": eng.name,
                "X-TTS-Voice": voice,
                "X-TTS-Sample-Rate": str(result.sample_rate),
            },
        )

    @app.post("/tts")
    async def tts_alias(req: TTSRequest) -> Response:
        """Bí danh của /synthesize — note.txt của dự án đặc tả endpoint tên /tts."""
        return await synthesize(req)


def run_server() -> None:
    ensure_dirs()
    if configure_hf_offline_if_needed():
        print("[config] Không có mạng — đã bật chế độ offline cho Hugging Face Hub.")

    cfg = ServerConfig.from_env()

    if not FASTAPI_AVAILABLE:
        print(
            f"Thiếu FastAPI ({FASTAPI_ERR}).\n"
            "Cài đặt bằng: pip install -r AI_Backend/requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(1)

    try:
        import uvicorn
    except ImportError as exc:
        print(
            f"Thiếu uvicorn ({exc}). Cài: pip install -r AI_Backend/requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    print(f"VoiceCraft AI TTS Engine 2.0 -> http://{cfg.host}:{cfg.port}")
    for info in describe_engines():
        mark = "OK" if info["available"] else "--"
        note = "" if info["available"] else f"  ({info['unavailable_reason']})"
        print(f"  [{mark}] {info['name']:<8} {info['display_name']}{note}")

    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level=cfg.log_level)


if __name__ == "__main__":
    run_server()
