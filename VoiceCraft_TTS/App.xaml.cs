using System;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Threading;

namespace VoiceCraft_TTS;

/// <summary>
/// Điểm vào ứng dụng.
///
/// Bản cũ không bắt exception toàn cục: một lỗi bất kỳ trên UI thread là app
/// biến mất không dấu vết, người dùng không có gì để báo lại. Ở đây ta chặn
/// lại, ghi log ra file cạnh exe rồi vẫn cho app sống tiếp nếu có thể.
/// </summary>
public partial class App : Application
{
    /// <summary>Log lỗi nằm cạnh exe — không hardcode ổ đĩa.</summary>
    private static string CrashLogPath =>
        Path.Combine(AppContext.BaseDirectory, "voicecraft_errors.log");

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);

        DispatcherUnhandledException += OnDispatcherUnhandledException;
        AppDomain.CurrentDomain.UnhandledException += OnDomainUnhandledException;
        System.Threading.Tasks.TaskScheduler.UnobservedTaskException += OnUnobservedTaskException;
    }

    private void OnDispatcherUnhandledException(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        WriteLog("UI thread", e.Exception);

        MessageBox.Show(
            $"Đã xảy ra lỗi không mong muốn:\n\n{e.Exception.Message}\n\n" +
            $"Chi tiết đã ghi vào:\n{CrashLogPath}",
            "Lỗi", MessageBoxButton.OK, MessageBoxImage.Error);

        // Đánh dấu đã xử lý để app không tự tắt: phần lớn lỗi ở đây là lỗi một
        // thao tác (đọc file, gọi backend), không làm hỏng trạng thái chung.
        e.Handled = true;
    }

    /// <summary>
    /// Lỗi ở thread nền thì CLR sẽ kết thúc tiến trình dù ta làm gì — chỉ kịp
    /// ghi log để còn manh mối điều tra.
    /// </summary>
    private void OnDomainUnhandledException(object sender, UnhandledExceptionEventArgs e)
    {
        WriteLog("Background thread", e.ExceptionObject as Exception);
    }

    /// <summary>
    /// Task lỗi mà không ai await: ghi log rồi đánh dấu đã quan sát để GC không
    /// ném lại và giết tiến trình.
    /// </summary>
    private void OnUnobservedTaskException(object? sender,
        System.Threading.Tasks.UnobservedTaskExceptionEventArgs e)
    {
        WriteLog("Task chưa await", e.Exception);
        e.SetObserved();
    }

    private static void WriteLog(string source, Exception? ex)
    {
        if (ex == null) return;

        string entry =
            $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] ({source}) {ex.GetType().Name}: {ex.Message}"
            + Environment.NewLine + ex.StackTrace + Environment.NewLine + new string('-', 60)
            + Environment.NewLine;

        System.Diagnostics.Debug.WriteLine(entry);

        try
        {
            File.AppendAllText(CrashLogPath, entry, Encoding.UTF8);
        }
        catch (IOException ioEx)
        {
            // Ghi log thất bại thì thôi — không được để chính handler ném tiếp
            System.Diagnostics.Debug.WriteLine($"Không ghi được log lỗi: {ioEx.Message}");
        }
        catch (UnauthorizedAccessException uaEx)
        {
            System.Diagnostics.Debug.WriteLine($"Không có quyền ghi log lỗi: {uaEx.Message}");
        }
    }
}
