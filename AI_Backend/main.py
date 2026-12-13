import sys
import os
import asyncio
import hmac
import io
import json
import threading
import time
from collections import defaultdict, deque
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

# --- Cấu hình bảo mật (SEC-2026-12-14-381) ---
# CORS: chỉ các origin trong AI_BACKEND_CORS_ORIGINS (phân tách bằng dấu phẩy);
# mặc định chỉ origin localhost của chính app. Đặt "*" là mở mọi origin và khi
# đó credentials luôn bị tắt (không kết hợp wildcard với credentials).
# Token: đặt AI_BACKEND_API_TOKEN (vd app desktop sinh ngẫu nhiên mỗi lần khởi
# động, truyền cho backend qua biến môi trường này) thì POST /synthesize bắt
# buộc header "X-API-Token: <token>" (hoặc "Authorization: Bearer <token>");
# thiếu/sai -> 401 (fail-closed). Chưa đặt token = chế độ dev local tương
# thích ngược: không bắt token, nhưng CORS allowlist + các trần bên dưới vẫn áp.
MAX_TEXT_LENGTH = 5000
MAX_BODY_BYTES = 1024 * 1024  # 1 MB
RATE_MIN, RATE_MAX = -50, 100    # % tốc độ đọc
PITCH_MIN, PITCH_MAX = -50, 50   # Hz
DEFAULT_CORS_ORIGINS = ["http://127.0.0.1:8000", "http://localhost:8000"]


def get_cors_origins():
    raw = os.environ.get("AI_BACKEND_CORS_ORIGINS", "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS)
    return [o.strip() for o in raw.split(",") if o.strip()]


def is_origin_allowed(origin):
    """Không có Origin (app desktop/curl) thì qua; có Origin lạ thì chặn."""
    if not origin:
        return True
    origins = get_cors_origins()
    return "*" in origins or origin in origins


def is_token_valid(provided):
    """Chưa đặt AI_BACKEND_API_TOKEN -> dev local, cho qua. Đã đặt -> bắt buộc khớp."""
    expected = os.environ.get("AI_BACKEND_API_TOKEN", "")
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def extract_token(headers):
    token = headers.get("x-api-token") or headers.get("X-API-Token")
    if token:
        return token
    auth = headers.get("authorization") or headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


_rate_lock = threading.Lock()
_rate_hits = defaultdict(deque)


def check_rate_limit(client_key):
    """Rate-limit đơn giản theo phút cho POST /synthesize (mặc định 30/phút/IP)."""
    try:
        limit = int(os.environ.get("AI_BACKEND_RATE_LIMIT_PER_MINUTE", "30"))
    except ValueError:
        limit = 30
    if limit <= 0:
        return True
    now = time.monotonic()
    with _rate_lock:
        hits = _rate_hits[client_key]
        while hits and now - hits[0] >= 60:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


def validate_tts_params(text, rate, pitch):
    """Trả về thông báo lỗi nếu tham số ngoài khoảng hợp lệ, None nếu hợp lệ."""
    if not isinstance(text, str) or not text.strip():
        return "Văn bản không được để trống"
    if len(text) > MAX_TEXT_LENGTH:
        return f"Văn bản vượt quá {MAX_TEXT_LENGTH} ký tự"
    if not isinstance(rate, int) or isinstance(rate, bool) or not RATE_MIN <= rate <= RATE_MAX:
        return f"rate phải trong khoảng {RATE_MIN}..{RATE_MAX}"
    if not isinstance(pitch, int) or isinstance(pitch, bool) or not PITCH_MIN <= pitch <= PITCH_MAX:
        return f"pitch phải trong khoảng {PITCH_MIN}..{PITCH_MAX}"
    return None

# Kiểm tra thư viện FastAPI & Edge-TTS nếu có
FASTAPI_AVAILABLE = False
try:
    from fastapi import FastAPI, HTTPException, Request, Response
    from fastapi.middleware.cors import CORSMiddleware
    from pydantic import BaseModel, Field
    import uvicorn
    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False

EDGE_TTS_AVAILABLE = False
try:
    import edge_tts
    EDGE_TTS_AVAILABLE = True
except ImportError:
    EDGE_TTS_AVAILABLE = False

# Danh sách giọng AI mặc định (dùng Microsoft Edge Neural Voices miễn phí & chất lượng cao)
DEFAULT_AI_VOICES = [
    {"id": "vi-VN-HoaiMyNeural", "name": "Tiếng Việt - Hoài My (Nữ - AI Neural)", "lang": "vi-VN", "gender": "Female"},
    {"id": "vi-VN-NamMinhNeural", "name": "Tiếng Việt - Nam Minh (Nam - AI Neural)", "lang": "vi-VN", "gender": "Male"},
    {"id": "en-US-AvaNeural", "name": "English (US) - Ava (Female - AI Neural)", "lang": "en-US", "gender": "Female"},
    {"id": "en-US-AndrewNeural", "name": "English (US) - Andrew (Male - AI Neural)", "lang": "en-US", "gender": "Male"},
    {"id": "en-US-EmmaNeural", "name": "English (US) - Emma (Female - AI Neural)", "lang": "en-US", "gender": "Female"},
    {"id": "en-GB-SoniaNeural", "name": "English (UK) - Sonia (Female - AI Neural)", "lang": "en-GB", "gender": "Female"},
    {"id": "ja-JP-NanamiNeural", "name": "Japanese - Nanami (Female - AI Neural)", "lang": "ja-JP", "gender": "Female"},
    {"id": "zh-CN-XiaoxiaoNeural", "name": "Chinese - Xiaoxiao (Female - AI Neural)", "lang": "zh-CN", "gender": "Female"},
]

async def generate_edge_tts_audio(text: str, voice: str, rate: int = 0, pitch: int = 0) -> bytes:
    """Tạo audio từ Edge-TTS AI Engine"""
    if not EDGE_TTS_AVAILABLE:
        raise Exception("Thư viện edge-tts chưa được cài đặt.")
    
    # Định dạng rate và pitch cho edge-tts (+0%, +10%, -10%...)
    rate_str = f"{'+' if rate >= 0 else ''}{rate}%"
    pitch_str = f"{'+' if pitch >= 0 else ''}{pitch}Hz"
    
    communicate = edge_tts.Communicate(text, voice, rate=rate_str, pitch=pitch_str)
    audio_data = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_data.extend(chunk["data"])
    return bytes(audio_data)

if FASTAPI_AVAILABLE:
    app = FastAPI(title="VoiceCraft AI TTS Engine", version="1.0.0")

    _cors_origins = get_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        # Wildcard không bao giờ đi kèm credentials.
        allow_credentials="*" not in _cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Token", "Authorization"],
    )

    @app.middleware("http")
    async def body_size_limit(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return Response(status_code=413, content="Payload quá lớn")
            except ValueError:
                return Response(status_code=400, content="Content-Length không hợp lệ")
        return await call_next(request)

    class TTSRequest(BaseModel):
        text: str = Field(..., max_length=MAX_TEXT_LENGTH)
        voice: str = Field(default="vi-VN-HoaiMyNeural", max_length=100)
        rate: int = Field(default=0, ge=RATE_MIN, le=RATE_MAX)
        pitch: int = Field(default=0, ge=PITCH_MIN, le=PITCH_MAX)

    @app.get("/")
    def read_root():
        return {
            "status": "online",
            "engine": "VoiceCraft AI TTS Backend",
            "edge_tts_installed": EDGE_TTS_AVAILABLE
        }

    @app.get("/voices")
    async def get_voices():
        if EDGE_TTS_AVAILABLE:
            try:
                voices = await edge_tts.VoicesManager.create()
                vi_voices = []
                other_voices = []
                for v in voices.voices:
                    item = {
                        "id": v["ShortName"],
                        "name": f"{v['Locale']} - {v['FriendlyName']}",
                        "lang": v["Locale"],
                        "gender": v["Gender"]
                    }
                    if v["Locale"] == "vi-VN":
                        vi_voices.append(item)
                    elif v["Locale"] in ["en-US", "en-GB", "ja-JP", "zh-CN", "fr-FR", "de-DE"]:
                        other_voices.append(item)
                
                # Ưu tiên giọng Tiếng Việt lên đầu danh sách
                result_voices = vi_voices + other_voices
                if result_voices:
                    return result_voices
            except Exception as e:
                print(f"Lỗi tải danh sách voices từ edge_tts: {e}")
        return DEFAULT_AI_VOICES

    @app.post("/synthesize")
    async def synthesize(req: TTSRequest, request: Request):
        if not is_origin_allowed(request.headers.get("origin")):
            raise HTTPException(status_code=403, detail="Origin không được phép")
        if not is_token_valid(extract_token(request.headers)):
            raise HTTPException(status_code=401, detail="Thiếu hoặc sai API token")
        client_key = request.client.host if request.client else "unknown"
        if not check_rate_limit(client_key):
            raise HTTPException(status_code=429, detail="Quá nhiều yêu cầu, thử lại sau")
        if not req.text.strip():
            raise HTTPException(status_code=400, detail="Văn bản không được để trống")
        
        try:
            audio_bytes = await generate_edge_tts_audio(
                text=req.text,
                voice=req.voice,
                rate=req.rate,
                pitch=req.pitch
            )
            return Response(content=audio_bytes, media_type="audio/mpeg")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Lỗi tổng hợp giọng nói AI: {str(e)}")

    def run_server():
        port = 8000
        print(f"🚀 AI Backend Server đang khởi động tại http://127.0.0.1:{port}")
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")

else:
    # Fallback Lightweight HTTP Server nếu máy chưa cài FastAPI / Uvicorn
    class FallbackHTTPRequestHandler(BaseHTTPRequestHandler):
        def _send_cors_headers(self):
            origin = self.headers.get('Origin')
            if origin and is_origin_allowed(origin):
                # Chỉ echo origin nằm trong allowlist (hoặc wildcard), không credentials.
                self.send_header('Access-Control-Allow-Origin', origin if "*" not in get_cors_origins() else "*")
                self.send_header('Access-Control-Allow-Methods', 'GET, POST')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-API-Token, Authorization')

        def _send_json(self, status, payload):
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(json.dumps(payload, ensure_ascii=False).encode('utf-8'))

        def do_OPTIONS(self):
            if not is_origin_allowed(self.headers.get('Origin')):
                self._send_json(403, {"error": "Origin không được phép"})
                return
            self.send_response(204)
            self._send_cors_headers()
            self.end_headers()

        def do_GET(self):
            parsed_path = urlparse(self.path)
            if parsed_path.path == "/":
                self._send_json(200, {"status": "online", "mode": "fallback", "edge_tts": EDGE_TTS_AVAILABLE})
            elif parsed_path.path == "/voices":
                self._send_json(200, DEFAULT_AI_VOICES)
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            parsed_path = urlparse(self.path)
            if parsed_path.path != "/synthesize":
                self._send_json(404, {"error": "Not found"})
                return
            if not is_origin_allowed(self.headers.get('Origin')):
                self._send_json(403, {"error": "Origin không được phép"})
                return
            if not is_token_valid(extract_token(self.headers)):
                self._send_json(401, {"error": "Thiếu hoặc sai API token"})
                return
            # Trần Content-Length kiểm TRƯỚC khi đọc body.
            try:
                content_length = int(self.headers.get('Content-Length', 0))
            except ValueError:
                self._send_json(400, {"error": "Content-Length không hợp lệ"})
                return
            if content_length < 0:
                self._send_json(400, {"error": "Content-Length không hợp lệ"})
                return
            if content_length > MAX_BODY_BYTES:
                self._send_json(413, {"error": "Payload quá lớn"})
                return
            if not check_rate_limit(self.client_address[0]):
                self._send_json(429, {"error": "Quá nhiều yêu cầu, thử lại sau"})
                return
            body = self.rfile.read(content_length)
            try:
                data = json.loads(body.decode('utf-8'))
                text = data.get("text", "")
                voice = data.get("voice", "vi-VN-HoaiMyNeural")
                rate = data.get("rate", 0)
                pitch = data.get("pitch", 0)
                error = validate_tts_params(text, rate, pitch)
                if error:
                    self._send_json(422, {"error": error})
                    return
                if not isinstance(voice, str) or len(voice) > 100:
                    self._send_json(422, {"error": "voice không hợp lệ"})
                    return

                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    audio_bytes = loop.run_until_complete(
                        generate_edge_tts_audio(text, voice, rate, pitch)
                    )
                finally:
                    loop.close()

                self.send_response(200)
                self.send_header('Content-Type', 'audio/mpeg')
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(audio_bytes)
            except Exception as e:
                self._send_json(500, {"error": str(e)})

    def run_server():
        port = 8000
        server = HTTPServer(('127.0.0.1', port), FallbackHTTPRequestHandler)
        print(f"🚀 Fallback AI Backend Server đang khởi động tại http://127.0.0.1:{port}")
        server.serve_forever()

if __name__ == "__main__":
    run_server()
