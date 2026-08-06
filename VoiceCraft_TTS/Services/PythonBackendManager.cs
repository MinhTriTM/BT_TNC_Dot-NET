using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace VoiceCraft_TTS.Services
{
    /// <summary>
    /// Khởi động và giám sát tiến trình Python của AI Backend.
    ///
    /// Ba điểm phiên bản cũ làm sai, đã sửa ở đây:
    /// 1. Gọi thẳng "python" trên PATH — thường bắt nhầm interpreter không có
    ///    FastAPI. Nay ưu tiên .venv của repo.
    /// 2. Redirect stdout/stderr nhưng không hề đọc — pipe đầy là uvicorn treo.
    ///    Nay dùng BeginOutputReadLine để hệ thống tự bơm.
    /// 3. `catch { return false; }` nuốt sạch lỗi, vi phạm quy tắc coding.
    /// </summary>
    public class PythonBackendManager : IDisposable
    {
        private Process? _pythonProcess;
        private readonly string _backendUrl;
        private readonly HttpClient _httpClient;

        /// <summary>Giữ vài dòng log cuối để báo lỗi có nội dung thay vì "không rõ".</summary>
        private readonly Queue<string> _recentLog = new();
        private const int MaxLogLines = 40;
        private readonly object _logLock = new();

        public bool IsRunning { get; private set; }

        /// <summary>Tiến trình do chính app này khởi động (khác với backend chạy sẵn).</summary>
        public bool OwnsProcess => _pythonProcess is { HasExited: false };

        public PythonBackendManager(string? backendUrl = null)
        {
            _backendUrl = (backendUrl ?? AppSettings.Current.BackendUrl).TrimEnd('/') + "/";
            _httpClient = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
        }

        /// <summary>Nhật ký gần nhất của tiến trình backend (để hiện khi khởi động lỗi).</summary>
        public string GetRecentLog()
        {
            lock (_logLock) return string.Join(Environment.NewLine, _recentLog);
        }

        private void AppendLog(string? line)
        {
            if (string.IsNullOrWhiteSpace(line)) return;
            lock (_logLock)
            {
                _recentLog.Enqueue(line);
                while (_recentLog.Count > MaxLogLines) _recentLog.Dequeue();
            }
            Debug.WriteLine($"[backend] {line}");
        }

        /// <summary>
        /// Tìm thư mục gốc repo bằng cách đi ngược lên từ thư mục chạy exe.
        /// Không dùng chuỗi "..\..\..\.." cố định vì số cấp thay đổi theo cấu
        /// hình build (Debug/Release, publish single-file...).
        /// </summary>
        private static DirectoryInfo? FindProjectRoot()
        {
            var dir = new DirectoryInfo(AppContext.BaseDirectory);
            while (dir != null)
            {
                if (Directory.Exists(Path.Combine(dir.FullName, "AI_Backend")))
                    return dir;
                dir = dir.Parent;
            }
            return null;
        }

        /// <summary>
        /// Chọn interpreter: .venv của repo → python trên PATH.
        /// Trả về null nếu máy không có Python nào.
        /// </summary>
        private static string? ResolvePython(DirectoryInfo root)
        {
            string[] candidates =
            {
                Path.Combine(root.FullName, ".venv", "Scripts", "python.exe"),
                Path.Combine(root.FullName, ".venv", "bin", "python"),
            };
            foreach (var c in candidates)
            {
                if (File.Exists(c)) return c;
            }

            // Không kiểm tra được PATH bằng File.Exists nên trả tên lệnh; nếu sai
            // thì Process.Start ném Win32Exception và ta bắt ở StartBackendAsync.
            return "python";
        }

        public async Task StartBackendAsync(CancellationToken ct = default)
        {
            if (await CheckBackendOnlineAsync(ct))
            {
                // Backend đã chạy sẵn (người dùng tự bật bằng tay) — dùng luôn,
                // và không được kill nó khi đóng app.
                IsRunning = true;
                return;
            }

            var root = FindProjectRoot();
            if (root == null)
            {
                AppendLog("Không tìm thấy thư mục AI_Backend từ vị trí chạy ứng dụng.");
                return;
            }

            string python = ResolvePython(root) ?? "python";

            var startInfo = new ProcessStartInfo
            {
                FileName = python,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                WorkingDirectory = root.FullName,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            // Chạy dạng module để import tương đối trong AI_Backend hoạt động;
            // gọi thẳng main.py sẽ vỡ ở `from .config import ...`.
            startInfo.ArgumentList.Add("-m");
            startInfo.ArgumentList.Add("AI_Backend.main");
            startInfo.Environment["PYTHONIOENCODING"] = "utf-8";
            startInfo.Environment["PYTHONUNBUFFERED"] = "1";

            try
            {
                _pythonProcess = new Process { StartInfo = startInfo, EnableRaisingEvents = true };
                _pythonProcess.OutputDataReceived += (_, e) => AppendLog(e.Data);
                _pythonProcess.ErrorDataReceived += (_, e) => AppendLog(e.Data);
                _pythonProcess.Start();
                // Bắt buộc: có Redirect thì phải đọc, nếu không pipe đầy là treo
                _pythonProcess.BeginOutputReadLine();
                _pythonProcess.BeginErrorReadLine();
            }
            catch (System.ComponentModel.Win32Exception ex)
            {
                AppendLog($"Không chạy được '{python}': {ex.Message}");
                _pythonProcess = null;
                return;
            }
            catch (InvalidOperationException ex)
            {
                AppendLog($"Khởi động tiến trình thất bại: {ex.Message}");
                _pythonProcess = null;
                return;
            }

            // Chờ tối đa 30s: uvicorn nạp engine registry nên lâu hơn 10s cũ
            for (int i = 0; i < 30; i++)
            {
                if (_pythonProcess.HasExited)
                {
                    AppendLog($"Tiến trình backend thoát sớm (exit {_pythonProcess.ExitCode}).");
                    return;
                }
                await Task.Delay(1000, ct);
                if (await CheckBackendOnlineAsync(ct))
                {
                    IsRunning = true;
                    return;
                }
            }

            AppendLog("Backend không phản hồi sau 30 giây.");
        }

        /// <summary>
        /// Dùng khi AutoStartBackend = false: chỉ dò xem có backend chạy sẵn không
        /// rồi cập nhật IsRunning. Tách riêng vì IsRunning cố tình chỉ cho phép
        /// lớp này ghi — bên ngoài gán bừa sẽ làm trạng thái lệch với tiến trình thật.
        /// </summary>
        public async Task<bool> AttachToExistingBackendAsync(CancellationToken ct = default)
        {
            IsRunning = await CheckBackendOnlineAsync(ct);
            if (!IsRunning)
                AppendLog("Không tìm thấy backend chạy sẵn (AutoStartBackend đang tắt).");
            return IsRunning;
        }

        public async Task<bool> CheckBackendOnlineAsync(CancellationToken ct = default)
        {
            try
            {
                // /health cố tình nhẹ: không đụng tới engine registry như "/" nên
                // poll mỗi giây không làm chậm quá trình khởi động backend.
                using var response = await _httpClient.GetAsync($"{_backendUrl}health", ct);
                return response.IsSuccessStatusCode;
            }
            catch (HttpRequestException)
            {
                // Chưa có ai lắng nghe ở port đó — trạng thái bình thường lúc khởi động
                return false;
            }
            catch (TaskCanceledException)
            {
                // Hết timeout 3s hoặc người dùng huỷ
                return false;
            }
        }

        public void StopBackend()
        {
            IsRunning = false;

            if (_pythonProcess == null) return;

            try
            {
                if (!_pythonProcess.HasExited)
                {
                    // Kill cả cây tiến trình: uvicorn có thể sinh worker con
                    _pythonProcess.Kill(entireProcessTree: true);
                    _pythonProcess.WaitForExit(5000);
                }
            }
            catch (InvalidOperationException ex)
            {
                Debug.WriteLine($"Tiến trình backend đã kết thúc trước đó: {ex.Message}");
            }
            catch (System.ComponentModel.Win32Exception ex)
            {
                Debug.WriteLine($"Không kill được backend: {ex.Message}");
            }
            finally
            {
                _pythonProcess.Dispose();
                _pythonProcess = null;
            }
        }

        public void Dispose()
        {
            StopBackend();
            _httpClient.Dispose();
            GC.SuppressFinalize(this);
        }
    }
}
