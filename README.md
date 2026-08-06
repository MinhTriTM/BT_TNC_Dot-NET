# 🎙️ VoiceCraft TTS Studio — Text-to-Speech đa engine cho tiếng Việt

![.NET](https://img.shields.io/badge/.NET-10.0--windows-512BD4?style=for-the-badge&logo=dotnet)
![WPF](https://img.shields.io/badge/UI-WPF-239120?style=for-the-badge&logo=csharp)
![Python](https://img.shields.io/badge/Backend-FastAPI-3776AB?style=for-the-badge&logo=python)

Ứng dụng desktop Windows chuyển văn bản thành giọng nói, chạy song song hai
nhánh: **Windows SAPI offline** và **AI Neural backend** (Python/FastAPI) gom
nhiều engine TTS tiếng Việt mã nguồn mở về sau một API duy nhất.

---

## 1. Kiến trúc

```
┌──────────────────────────────┐        HTTP/JSON        ┌──────────────────────────┐
│  VoiceCraft_TTS (WPF .NET10) │ ──────────────────────► │  AI_Backend (FastAPI)    │
│                              │ ◄────────────────────── │                          │
│  • WindowsTtsService (SAPI)  │   audio/wav | audio/mpeg│  Engine Registry         │
│  • AiTtsService (NAudio)     │                         │   ├── piper              │
│  • PythonBackendManager      │                         │   ├── vieneu             │
└──────────────────────────────┘                         │   ├── viettts            │
                                                         │   └── edge               │
                                                         └──────────────────────────┘
```

`PythonBackendManager` tự khởi động tiến trình `python -m AI_Backend.main` khi mở
app (tắt được bằng `AutoStartBackend`), ưu tiên interpreter trong `.venv` của repo
trước khi lùi về `python` trên PATH. Nếu backend chết, app vẫn chạy được với
nhánh Windows SAPI và hiện log của tiến trình trong tooltip trạng thái.

---

## 2. Các engine AI

| Engine | Offline? | Sample rate | MIME | Tốc độ | Cao độ | Nhân bản giọng | Ghi chú giấy phép |
|--------|----------|-------------|------|--------|--------|----------------|-------------------|
| `piper` | ✅ | 22 050 Hz | `audio/wav` | ✅ | ❌ | ❌ | Theo từng voice model |
| `vieneu` | ✅ (sau lần tải model đầu) | 48 000 Hz | `audio/wav` | ❌ | ❌ | ✅ (`ref_audio`) | Theo repo VieNeu-TTS |
| `viettts` | ✅ (server riêng) | 24 000 Hz | `audio/wav` | ✅ | ❌ | ✅ | ⚠️ **CC BY-NC — phi thương mại** |
| `edge` | ❌ **cần Internet** | 24 000 Hz | `audio/mpeg` | ✅ | ✅ | ❌ | Dịch vụ đọc của Microsoft Edge |

Thứ tự ưu tiên (`ENGINE_ORDER`) đặt engine offline lên trước, online sau cùng —
`pick_default_engine()` lấy engine khả dụng đầu tiên theo thứ tự đó.

> ⚠️ **Giấy phép:** model của **VietTTS phát hành theo CC BY-NC**, chỉ dùng cho
> mục đích **phi thương mại**. Dự án thương mại thì không bật engine này.
>
> ⚠️ **`edge` không phải engine offline** — nó gửi văn bản lên dịch vụ của
> Microsoft qua mạng. Cần bảo mật dữ liệu thì dùng `piper` hoặc `vieneu`.

`viettts` cần server riêng chạy sẵn tại `http://127.0.0.1:8298`; chưa chạy thì
engine báo *unavailable* kèm lý do.

Engine chưa cài **vẫn hiện trong danh sách** kèm lý do (`UnavailableReason`) chứ
không bị ẩn — để người dùng biết còn thiếu gì, thay vì tưởng app không hỗ trợ.

---

## 3. Cài đặt

### 3.1 Yêu cầu

| Thành phần | Tối thiểu | Khuyến nghị |
|------------|-----------|-------------|
| HĐH | Windows 10 64-bit | Windows 11 |
| .NET SDK | 10.0 | 10.0 |
| Python | 3.10+ | 3.12 |
| RAM | 4 GB | 8 GB+ |
| GPU | — | NVIDIA 6 GB+ (VieNeu/VietTTS nhanh hơn hẳn) |

### 3.2 Backend Python

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r AI_Backend\requirements.txt

# Cài thêm engine tuỳ chọn (piper / vieneu / viettts)
.\scripts\setup_engines.ps1
```

Chạy thử backend độc lập:

```powershell
python -m AI_Backend.main
# → http://127.0.0.1:8000/health
```

### 3.3 Ứng dụng WPF

```powershell
dotnet build BT_TNC_Dot-NET.slnx
dotnet run --project VoiceCraft_TTS\VoiceCraft_TTS.csproj
```

Hoặc mở `BT_TNC_Dot-NET.slnx` bằng Visual Studio 2022/2026 rồi đặt
`VoiceCraft_TTS` làm startup project.

---

## 4. Cấu hình

`VoiceCraft_TTS/appsettings.json` được copy sang thư mục output khi build
(`PreserveNewest` — sửa file trong `bin` sẽ không bị build đè). File này **tuỳ
chọn**: thiếu hoặc hỏng thì app dùng giá trị mặc định chứ không chết.

```jsonc
{
  "BackendUrl": "http://127.0.0.1:8000",  // đổi khi port 8000 bị chiếm
  "DefaultEngine": "",                     // "" = để backend tự chọn
  "AutoStartBackend": true,                // false = tự chạy backend bằng tay
  "SynthesisTimeoutMinutes": 10            // lần đầu VieNeu tải model rất lâu
}
```

---

## 5. API backend

| Method | Endpoint | Trả về |
|--------|----------|--------|
| `GET` | `/health` | Endpoint nhẹ để poll — không đụng engine registry |
| `GET` | `/` | Thông tin tổng quan + engine mặc định |
| `GET` | `/engines` | `{"engines": [...]}` |
| `GET` | `/voices?engine=piper` | `{"voices": [...], "count": n}` |
| `POST` | `/synthesize` | Bytes audio + header `X-TTS-Engine`, `X-TTS-Voice`, `X-TTS-Sample-Rate` |
| `POST` | `/tts` | Alias của `/synthesize` |

Mã lỗi: **400** engine không tồn tại · **503** engine chưa cài / chưa chạy ·
**500** tổng hợp thất bại.

Body của `/synthesize`:

```json
{
  "text": "Xin chào Việt Nam",
  "voice": "vi_VN-vais1000-medium",
  "engine": "piper",
  "rate": 0,
  "pitch": 0,
  "ref_audio": null,
  "style": "neutral"
}
```

`voice` và `engine` để rỗng thì backend tự chọn; `rate`/`pitch` nhận -100..100;
`ref_audio` là đường dẫn file mẫu, chỉ có tác dụng với engine hỗ trợ cloning.

---

## 6. Ghi chú triển khai

- **Giọng gắn chặt với engine.** Mỗi engine có bộ voice ID riêng; gửi giọng Piper
  cho Edge sẽ nhận lỗi *voice not found*. ComboBox giọng vì thế lọc theo engine
  đang chọn, và client luôn gửi kèm engine của chính giọng đó.
- **Định dạng audio khác nhau giữa các engine**, nên client chọn reader lúc chạy
  (`WaveFileReader` / `Mp3FileReader`) dựa trên `Content-Type` cộng magic byte
  RIFF. Khi xuất file, phần mở rộng được sửa cho khớp định dạng thật và app báo
  lại **đường dẫn thật** đã lưu.
- **Âm lượng do NAudio xử lý phía client**, không phải tham số của backend — nên
  chỉnh được ngay giữa lúc đang đọc.
- **Cao độ ở Windows engine đi qua SSML** `<prosody pitch>`, vì
  `SpeechSynthesizer` không hề có thuộc tính `Pitch`. Văn bản được XML-escape;
  SSML hỏng thì lùi về đọc thường chứ không bỏ cuộc.
- **Lỗi không bắt được** ghi ra `voicecraft_errors.log` cạnh exe (UI thread,
  thread nền và task chưa await đều được bọc).

---

## 7. Cấu trúc thư mục

```
BT_TNC_Dot-NET/
├── VoiceCraft_TTS/            # Ứng dụng WPF .NET 10 (bản chính)
│   ├── App.xaml.cs            #   Handler lỗi toàn cục + ghi log
│   ├── MainWindow.xaml(.cs)   #   UI 3 cột
│   ├── Models/VoiceModel.cs   #   VoiceModel, EngineInfo, HistoryItem
│   ├── Services/
│   │   ├── AppSettings.cs         # Đọc/ghi cấu hình
│   │   ├── WindowsTtsService.cs   # SAPI + SSML pitch
│   │   ├── AiTtsService.cs        # HTTP + NAudio playback/export
│   │   └── PythonBackendManager.cs# Vòng đời tiến trình Python
│   └── appsettings.json
├── AI_Backend/                # FastAPI + engine registry
│   ├── main.py                #   /health /engines /voices /synthesize
│   ├── config.py
│   ├── models/
│   └── engines/               #   base.py + piper/vieneu/viettts/edge
├── scripts/setup_engines.ps1  # Cài engine tuỳ chọn
├── doc/                       # Tài liệu kỹ thuật
├── VieNeu-TTS/                # Submodule engine VieNeu
└── MainForm.cs, Controls/, Forms/, Helpers/, Models/, Services/
                               # Bản WinForms .NET 4.8 cũ — giữ để tham khảo
```

> Phần WinForms ở thư mục gốc là **phiên bản cũ**, không phát triển tiếp. Mọi
> tính năng mới nằm trong `VoiceCraft_TTS/`.

---

## 8. Credits

- **[Piper](https://github.com/rhasspy/piper)** — TTS neural offline, nhẹ, đa ngôn ngữ
- **[VieNeu-TTS](https://github.com/v-nhandt21/VieNeu-TTS)** — TTS tiếng Việt 48 kHz có voice cloning
- **[VietTTS](https://github.com/dangvansam/viet-tts)** — TTS tiếng Việt (model CC BY-NC)
- **[edge-tts](https://github.com/rany2/edge-tts)** — cầu nối tới dịch vụ đọc của Microsoft Edge
- **System.Speech** — Microsoft SAPI5
- **[NAudio](https://github.com/naudio/NAudio)** — phát và xuất audio phía .NET
