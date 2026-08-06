using System;
using System.IO;
using System.Text.Json;

namespace VoiceCraft_TTS.Services
{
    /// <summary>
    /// Cấu hình runtime của ứng dụng, đọc từ appsettings.json cạnh file exe.
    ///
    /// Lý do tồn tại: port backend và engine mặc định trước đây bị hardcode rải
    /// rác trong code. Người dùng chạy sẵn backend ở port khác (hoặc port 8000
    /// đã bị ứng dụng khác chiếm) thì không có cách nào đổi ngoài sửa mã nguồn.
    ///
    /// File cấu hình là TUỲ CHỌN: thiếu file, file hỏng, hoặc field sai kiểu đều
    /// lùi về giá trị mặc định thay vì làm app chết lúc khởi động.
    /// </summary>
    public class AppSettings
    {
        /// <summary>URL gốc của AI Backend (FastAPI).</summary>
        public string BackendUrl { get; set; } = "http://127.0.0.1:8000";

        /// <summary>Engine mặc định; rỗng = để backend tự chọn.</summary>
        public string DefaultEngine { get; set; } = string.Empty;

        /// <summary>Tự khởi động tiến trình Python khi mở app.</summary>
        public bool AutoStartBackend { get; set; } = true;

        /// <summary>Timeout một lần tổng hợp (phút). Lần đầu VieNeu tải model rất lâu.</summary>
        public int SynthesisTimeoutMinutes { get; set; } = 10;

        private static AppSettings? _current;
        private static readonly object _lock = new();

        /// <summary>Instance dùng chung; nạp lười ở lần truy cập đầu tiên.</summary>
        public static AppSettings Current
        {
            get
            {
                if (_current != null) return _current;
                lock (_lock)
                {
                    _current ??= Load();
                }
                return _current;
            }
        }

        /// <summary>Đường dẫn file cấu hình, suy ra từ thư mục chạy exe (không hardcode ổ đĩa).</summary>
        public static string ConfigPath =>
            Path.Combine(AppContext.BaseDirectory, "appsettings.json");

        private static AppSettings Load()
        {
            string path = ConfigPath;
            if (!File.Exists(path)) return new AppSettings();

            try
            {
                string json = File.ReadAllText(path);
                var loaded = JsonSerializer.Deserialize<AppSettings>(
                    json,
                    new JsonSerializerOptions
                    {
                        PropertyNameCaseInsensitive = true,
                        ReadCommentHandling = JsonCommentHandling.Skip,
                        AllowTrailingCommas = true,
                    });
                return loaded ?? new AppSettings();
            }
            catch (JsonException ex)
            {
                System.Diagnostics.Debug.WriteLine($"appsettings.json sai cú pháp: {ex.Message}");
            }
            catch (IOException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Không đọc được appsettings.json: {ex.Message}");
            }
            catch (UnauthorizedAccessException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Không có quyền đọc appsettings.json: {ex.Message}");
            }

            return new AppSettings();
        }

        /// <summary>
        /// Ghi cấu hình xuống đĩa theo kiểu atomic (ghi .tmp rồi đổi tên) để
        /// mất điện giữa chừng không để lại file JSON cụt.
        /// </summary>
        public void Save()
        {
            string path = ConfigPath;
            string tmp = path + ".tmp";
            string json = JsonSerializer.Serialize(
                this, new JsonSerializerOptions { WriteIndented = true });

            try
            {
                File.WriteAllText(tmp, json);
                File.Move(tmp, path, overwrite: true);
            }
            catch (IOException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Không ghi được appsettings.json: {ex.Message}");
            }
            catch (UnauthorizedAccessException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Không có quyền ghi appsettings.json: {ex.Message}");
            }
        }
    }
}
