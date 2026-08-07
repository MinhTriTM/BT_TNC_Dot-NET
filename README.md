# 🎙️ VOICECRAFT STUDIO PRO — AI Text-To-Speech & Audio Engineering

![.NET Framework](https://img.shields.io/badge/.NET_Framework-4.8-512BD4?style=for-the-badge&logo=dotnet)
![C#](https://img.shields.io/badge/C%23-WinForms-239120?style=for-the-badge&logo=csharp)
![Python](https://img.shields.io/badge/Python-VieNeu_TTS-3776AB?style=for-the-badge&logo=python)
![License](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)

> **Phần mềm chuyển đổi văn bản thành giọng nói AI cao cấp** — Kiến trúc Hybrid C# WinForms + Python VieNeu-TTS Deep Learning Engine 48kHz local offline.

---

## ✨ TÍNH NĂNG NỔI BẬT

- 🎙️ **Giọng đọc**: 14 giọng preset VieNeu-TTS (Bắc/Trung/Nam, 4 phong cách) qua backend Python + liệt kê động các giọng SAPI5 cài trên máy
- 🔧 **Dual Engine**: Windows SAPI5 (0-latency) + VieNeu AI (48kHz chất lượng cao)
- 🎛️ **10-Band Graphic Equalizer (giao diện)**: 31Hz — 16kHz, gain ±12dB — control GDI+ kéo được, phần xử lý DSP áp gain lên tín hiệu là hướng phát triển
- 🧬 **Voice Cloning**: Nhân bản giọng đọc từ file audio mẫu ngắn
- 🎨 **6 Themes**: WinUI 3 Fluent Mica, Cinematic Midnight, Cyberpunk Neon, Emerald Studio, Nordic Light, Sunset Crimson
- 🌐 **Đa ngôn ngữ**: lớp LanguageManager (VI/EN) — đã hiện thực, chưa gắn vào giao diện
- 📥 **Drag & Drop**: Kéo thả file .txt/.wav/.mp3
- 😄 **Emotion Tags**: gợi ý chèn [cười], [thở dài], [hắng giọng], [thì thầm] vào văn bản — hiện là nhãn tham khảo, chưa có bộ xử lý tag khi đọc
- 💾 **Xuất WAV**: engine VieNeu-TTS xuất 48kHz/16-bit; engine SAPI5 xuất theo định dạng mặc định của giọng đọc
- 🎹 **Segmented Chip Buttons**: WinUI 3 style — Engine, Sắc độ, Trường độ, Cao giọng, Phong cách (chip Sắc độ và Phong cách hiện mới ghi nhận lựa chọn trên giao diện)

---

## 📁 CẤU TRÚC DỰ ÁN

```
BT_TNC_Dot-NET/
├── Controls/                     # 5 Custom Controls GDI+
│   ├── ModernButton.cs           #   Nút bấm bo góc 3 trạng thái
│   ├── ModernEqualizerControl.cs #   10-Band Graphic Equalizer (giao diện)
│   ├── ModernTrackBar.cs         #   Thanh trượt tiến trình
│   ├── RoundedPanel.cs           #   Panel bo góc gradient
│   └── WaveformVisualizer.cs     #   Phổ sóng animation 24 thanh
├── Forms/                        # Form phụ
│   └── VoiceEditorForm.cs        #   Chỉnh sửa giọng đọc
├── Helpers/                      # 5 lớp tiện ích
│   ├── ThemeManager.cs           #   6 bảng màu theme
│   ├── LanguageManager.cs        #   Từ điển VI/EN (chưa gắn UI)
│   ├── FileHelper.cs             #   Đọc/ghi file UTF-8
│   ├── CustomVoiceManager.cs     #   Quản lý giọng tùy chỉnh
│   └── NativeMethods.cs          #   P/Invoke Win32
├── Models/                       # Mô hình dữ liệu
│   └── VoiceItem.cs              #   VoiceItem + HistoryRecord
├── Services/                     # 2 dịch vụ TTS
│   ├── TtsService.cs             #   Windows SAPI5
│   └── VieNeuTtsService.cs       #   VieNeu AI 48kHz
├── VieNeu-TTS/                   # AI Engine (Python submodule)
├── doc/                          # Tài liệu kỹ thuật
│   ├── ARCHITECTURE.md           #   Kiến trúc hệ thống
│   ├── DEVELOPER_GUIDE.md        #   Hướng dẫn phát triển
│   ├── API_SPECIFICATION.md      #   Định ước API
│   ├── SLIDE_PRESENTATION.md     #   Slide thuyết trình
│   └── USER_GUIDE.md             #   Hướng dẫn người dùng
├── MainForm.cs                   # Form chính (692 dòng)
├── MainForm.Designer.cs          # Layout Designer (2,154 dòng)
├── Program.cs                    # Entry point
├── App.config                    # Cấu hình ứng dụng
└── BT_TNC_Dot-NET.csproj        # Project file .NET 4.8
```

---

## 🛠️ YÊU CẦU HỆ THỐNG

| Thành phần | Tối thiểu | Khuyến nghị |
|-----------|----------|-------------|
| HĐH | Windows 10 64-bit | Windows 11 |
| RAM | 4 GB | 8 GB+ |
| .NET | Framework 4.8 | Framework 4.8 |
| Python | 3.10+ (cho VieNeu AI) | 3.12 |
| GPU | — | NVIDIA GTX 1060+ (cho AI) |

---

## 🚀 HƯỚNG DẪN CÀI ĐẶT & CHẠY

### Cách 1: Mở bằng Visual Studio
```
1. Clone repository: git clone https://github.com/MinhTriTM/BT_TNC_Dot-NET.git
2. Mở file BT_TNC_Dot-NET.slnx bằng Visual Studio 2022/2026
3. Nhấn F5 để chạy
```

### Cách 2: Command Line
```powershell
git clone https://github.com/MinhTriTM/BT_TNC_Dot-NET.git
cd "BT_TNC_Dot-NET\Bài Tự Nghiên Cứu\BT_TNC_Dot-NET"
dotnet build BT_TNC_Dot-NET.csproj
.\bin\Debug\BT_TNC_Dot-NET.exe
```

### Cài đặt VieNeu-TTS (tùy chọn — cho engine AI)
```powershell
cd VieNeu-TTS
uv sync
```

---

## 🏗️ KIẾN TRÚC HỆ THỐNG

```
┌─────────────────────────────────────────────────┐
│              C# WinForms (.NET 4.8)              │
│                                                  │
│  ┌────────────┐  ┌───────────┐  ┌─────────────┐ │
│  │  MainForm  │  │ Controls  │  │   Helpers   │ │
│  │ (3-Column) │  │  (GDI+)   │  │(Theme/Lang) │ │
│  └──────┬─────┘  └───────────┘  └─────────────┘ │
│         │                                        │
│  ┌──────▼──────┐        ┌──────────────────────┐ │
│  │ TtsService  │        │  VieNeuTtsService     │ │
│  │  (SAPI5)    │        │  (Python Bridge)      │ │
│  └─────────────┘        └──────────┬───────────┘ │
└────────────────────────────────────┼─────────────┘
                                     │ ProcessStartInfo
                          ┌──────────▼──────────┐
                          │   VieNeu-TTS Engine  │
                          │  (Python 48kHz AI)   │
                          └─────────────────────┘
```

---

## 📊 KẾT QUẢ

| Tiêu chí | Giá trị |
|----------|---------|
| Biên dịch | ✅ Build Succeeded (0 Error, 0 Warning) |
| Tổng dòng code C# | ~3,500+ dòng |
| Custom Controls | 5 controls GDI+ |
| Giọng đọc | 14 giọng VieNeu-TTS 3 miền + SAPI5 liệt kê động theo máy |
| Themes | 6 bảng màu chuyên nghiệp |
| Phiên bản | 2.0.0.0 |

---

## 📝 License

MIT License © 2026 MinhTriTM

---

## 🙏 Credits

- **VieNeu-TTS** — Deep Learning TTS Engine cho tiếng Việt
- **System.Speech** — Microsoft SAPI5 API
- **.NET Framework 4.8** — Nền tảng phát triển ứng dụng Windows
