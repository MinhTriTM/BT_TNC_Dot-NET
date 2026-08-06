using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using NAudio.Wave;
using VoiceCraft_TTS.Models;

namespace VoiceCraft_TTS.Services
{
    /// <summary>
    /// Client gọi AI Backend (FastAPI) để tổng hợp giọng nói.
    ///
    /// Backend hỗ trợ nhiều engine với định dạng audio khác nhau: Piper/VieNeu/
    /// VietTTS trả WAV (22050 / 48000 / 24000 Hz) còn Edge trả MP3. Vì vậy
    /// KHÔNG được cố định Mp3FileReader như phiên bản cũ — phải đọc header
    /// Content-Type để chọn đúng reader, nếu không WAV sẽ ném lỗi khi phát.
    /// </summary>
    public class AiTtsService : IDisposable
    {
        private readonly HttpClient _httpClient;
        private readonly string _baseUrl;

        private WaveOutEvent? _waveOut;
        private WaveStream? _reader;
        private MemoryStream? _audioStream;

        /// <summary>Phân biệt người dùng bấm Stop với phát xong tự nhiên.</summary>
        private bool _manualStop;

        private float _volume = 1.0f;

        public event EventHandler? PlaybackStopped;

        /// <summary>Engine backend đang chọn; rỗng = để backend tự chọn mặc định.</summary>
        public string SelectedEngine { get; set; } = string.Empty;

        public PlaybackState State => _waveOut?.PlaybackState ?? PlaybackState.Stopped;

        /// <summary>Âm lượng 0..100, khớp thang của WindowsTtsService.</summary>
        public int Volume
        {
            get => (int)Math.Round(_volume * 100f);
            set
            {
                _volume = Math.Clamp(value, 0, 100) / 100f;
                if (_waveOut != null) _waveOut.Volume = _volume;
            }
        }

        public AiTtsService(string? baseUrl = null, TimeSpan? timeout = null)
        {
            // Port không hardcode: cho phép cấu hình để không đụng ứng dụng khác.
            _baseUrl = (baseUrl ?? "http://127.0.0.1:8000").TrimEnd('/');
            // Timeout cũ 30s là quá ngắn: lần chạy đầu của VieNeu phải tải model
            // từ Hugging Face nên có thể mất vài phút.
            _httpClient = new HttpClient { Timeout = timeout ?? TimeSpan.FromMinutes(10) };
        }

        /// <summary>Lấy danh sách engine kèm lý do không khả dụng (nếu có).</summary>
        public async Task<List<EngineInfo>> GetEnginesAsync(CancellationToken ct = default)
        {
            var list = new List<EngineInfo>();
            try
            {
                var json = await _httpClient.GetStringAsync($"{_baseUrl}/engines", ct);
                using var doc = JsonDocument.Parse(json);
                foreach (var el in Unwrap(doc.RootElement, "engines"))
                {
                    list.Add(new EngineInfo
                    {
                        Name = GetStr(el, "name"),
                        DisplayName = GetStr(el, "display_name"),
                        Description = GetStr(el, "description"),
                        Available = el.TryGetProperty("available", out var a) && a.GetBoolean(),
                        UnavailableReason = GetStr(el, "unavailable_reason"),
                    });
                }
            }
            catch (HttpRequestException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Không gọi được /engines: {ex.Message}");
            }
            catch (JsonException ex)
            {
                System.Diagnostics.Debug.WriteLine($"JSON /engines không hợp lệ: {ex.Message}");
            }
            catch (TaskCanceledException)
            {
                // Người dùng huỷ hoặc timeout — trả danh sách rỗng, UI tự xử lý
            }
            return list;
        }

        public async Task<List<VoiceModel>> GetAiVoicesAsync(CancellationToken ct = default)
        {
            var list = new List<VoiceModel>();
            try
            {
                var json = await _httpClient.GetStringAsync($"{_baseUrl}/voices", ct);
                using var doc = JsonDocument.Parse(json);
                foreach (var el in Unwrap(doc.RootElement, "voices"))
                {
                    list.Add(new VoiceModel
                    {
                        Id = GetStr(el, "id"),
                        Name = GetStr(el, "name"),
                        Language = GetStr(el, "lang"),
                        Gender = GetStr(el, "gender"),
                        Engine = GetStr(el, "engine"),
                        Region = GetStr(el, "region"),
                        Source = "AI Neural Engine"
                    });
                }
            }
            catch (HttpRequestException ex)
            {
                System.Diagnostics.Debug.WriteLine($"Lỗi lấy danh sách giọng AI: {ex.Message}");
            }
            catch (JsonException ex)
            {
                System.Diagnostics.Debug.WriteLine($"JSON /voices không hợp lệ: {ex.Message}");
            }
            catch (TaskCanceledException)
            {
                // Huỷ là hành vi bình thường, không phải lỗi cần báo
            }
            return list;
        }

        /// <summary>Đọc chuỗi an toàn: field vắng mặt hoặc null đều trả rỗng.</summary>
        private static string GetStr(JsonElement el, string name) =>
            el.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String
                ? v.GetString() ?? string.Empty
                : string.Empty;

        /// <summary>
        /// Lấy mảng phần tử từ response.
        ///
        /// Backend bọc kết quả trong object (<c>{"voices": [...], "count": n}</c>)
        /// chứ không trả mảng trần, nên gọi thẳng EnumerateArray() sẽ ném
        /// InvalidOperationException. Vẫn chấp nhận mảng trần để không vỡ nếu
        /// backend đổi contract về sau.
        /// </summary>
        private static IEnumerable<JsonElement> Unwrap(JsonElement root, string arrayName)
        {
            if (root.ValueKind == JsonValueKind.Array)
                return root.EnumerateArray();

            if (root.ValueKind == JsonValueKind.Object
                && root.TryGetProperty(arrayName, out var arr)
                && arr.ValueKind == JsonValueKind.Array)
            {
                return arr.EnumerateArray();
            }

            return Array.Empty<JsonElement>();
        }

        /// <summary>Kết quả tổng hợp kèm MIME để bên gọi chọn đúng reader / phần mở rộng.</summary>
        public sealed record SynthesisResult(byte[] Audio, string Mime, int SampleRate)
        {
            public string FileExtension => Mime == "audio/mpeg" ? ".mp3" : ".wav";
        }

        public async Task<SynthesisResult> SynthesizeAsync(
            string text, string voiceId, int rate = 0, int pitch = 0,
            string? engine = null, CancellationToken ct = default)
        {
            if (string.IsNullOrWhiteSpace(text))
                throw new ArgumentException("Văn bản trống.", nameof(text));

            var payload = new Dictionary<string, object?>
            {
                ["text"] = text,
                ["voice"] = voiceId,
                ["rate"] = rate,
                ["pitch"] = pitch,
            };

            // Chỉ gửi engine khi biết rõ, để backend tự chọn mặc định nếu không
            string eng = engine ?? SelectedEngine;
            if (!string.IsNullOrWhiteSpace(eng)) payload["engine"] = eng;

            var content = new StringContent(
                JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");

            using var response = await _httpClient.PostAsync($"{_baseUrl}/synthesize", content, ct);

            if (!response.IsSuccessStatusCode)
            {
                string errText = await response.Content.ReadAsStringAsync(ct);
                // 503 nghĩa là engine chưa cài/chưa chạy — thông báo khác hẳn lỗi 500
                string hint = response.StatusCode == System.Net.HttpStatusCode.ServiceUnavailable
                    ? " (engine chưa sẵn sàng — chạy scripts/setup_engines.ps1)"
                    : string.Empty;
                throw new InvalidOperationException(
                    $"AI Engine lỗi {(int)response.StatusCode}{hint}: {Trim(errText)}");
            }

            byte[] audio = await response.Content.ReadAsByteArrayAsync(ct);

            string mime = response.Content.Headers.ContentType?.MediaType ?? "audio/wav";
            int sampleRate = 0;
            if (response.Headers.TryGetValues("X-TTS-Sample-Rate", out var srValues))
            {
                foreach (var s in srValues)
                {
                    if (int.TryParse(s, out sampleRate)) break;
                }
            }

            return new SynthesisResult(audio, mime, sampleRate);
        }

        private static string Trim(string s) =>
            s.Length <= 400 ? s : s.Substring(0, 400) + "...";

        /// <summary>Giữ chữ ký cũ để code hiện có không vỡ.</summary>
        public async Task<byte[]> SynthesizeAudioAsync(
            string text, string voiceId, int rate = 0, int pitch = 0)
            => (await SynthesizeAsync(text, voiceId, rate, pitch)).Audio;

        /// <summary>
        /// Tạo reader phù hợp với định dạng trả về.
        /// Dựa vào MIME trước, nhưng vẫn dò 4 byte "RIFF" phòng khi backend
        /// hoặc proxy đặt Content-Type sai.
        /// </summary>
        private static WaveStream CreateReader(MemoryStream stream, string mime)
        {
            bool looksWav = stream.Length >= 4
                && stream.GetBuffer()[0] == (byte)'R' && stream.GetBuffer()[1] == (byte)'I'
                && stream.GetBuffer()[2] == (byte)'F' && stream.GetBuffer()[3] == (byte)'F';

            if (looksWav || mime.Contains("wav", StringComparison.OrdinalIgnoreCase))
                return new WaveFileReader(stream);

            return new Mp3FileReader(stream);
        }

        public async Task PlayAsync(
            string text, string voiceId, int rate = 0, int pitch = 0,
            string? engine = null, CancellationToken ct = default)
        {
            Stop();

            var result = await SynthesizeAsync(text, voiceId, rate, pitch, engine, ct);
            ct.ThrowIfCancellationRequested();

            _manualStop = false;
            _audioStream = new MemoryStream(result.Audio);
            _reader = CreateReader(_audioStream, result.Mime);

            _waveOut = new WaveOutEvent { Volume = _volume };
            _waveOut.Init(_reader);
            _waveOut.PlaybackStopped += OnWaveOutStopped;
            _waveOut.Play();
        }

        private void OnWaveOutStopped(object? sender, StoppedEventArgs e)
        {
            // Stop() chủ động cũng kích hoạt event này; chỉ báo cho UI khi audio
            // thật sự phát hết, tránh reset trạng thái hai lần.
            if (_manualStop) return;

            if (e.Exception != null)
                System.Diagnostics.Debug.WriteLine($"Lỗi phát audio: {e.Exception.Message}");

            PlaybackStopped?.Invoke(this, EventArgs.Empty);
        }

        public void Pause()
        {
            if (_waveOut?.PlaybackState == PlaybackState.Playing) _waveOut.Pause();
        }

        public void Resume()
        {
            if (_waveOut?.PlaybackState == PlaybackState.Paused) _waveOut.Play();
        }

        public void Stop()
        {
            _manualStop = true;

            if (_waveOut != null)
            {
                _waveOut.PlaybackStopped -= OnWaveOutStopped;
                _waveOut.Stop();
                _waveOut.Dispose();
                _waveOut = null;
            }

            _reader?.Dispose();
            _reader = null;

            _audioStream?.Dispose();
            _audioStream = null;
        }

        /// <summary>
        /// Xuất ra file. Nếu phần mở rộng người dùng chọn không khớp định dạng
        /// backend trả về (vd chọn .mp3 nhưng Piper trả WAV) thì đổi lại cho
        /// đúng, vì ghi WAV vào file .mp3 sẽ không mở được bằng trình phát nào.
        /// </summary>
        public async Task<string> ExportToFileAsync(
            string text, string voiceId, string filePath, int rate = 0, int pitch = 0,
            string? engine = null, CancellationToken ct = default)
        {
            var result = await SynthesizeAsync(text, voiceId, rate, pitch, engine, ct);

            string actual = filePath;
            if (!string.Equals(Path.GetExtension(filePath), result.FileExtension,
                               StringComparison.OrdinalIgnoreCase))
            {
                actual = Path.ChangeExtension(filePath, result.FileExtension);
            }

            await File.WriteAllBytesAsync(actual, result.Audio, ct);
            return actual;
        }

        public void Dispose()
        {
            Stop();
            _httpClient.Dispose();
            GC.SuppressFinalize(this);
        }
    }

    /// <summary>Thông tin một engine trả về từ GET /engines.</summary>
    public class EngineInfo
    {
        public string Name { get; set; } = string.Empty;
        public string DisplayName { get; set; } = string.Empty;
        public string Description { get; set; } = string.Empty;
        public bool Available { get; set; }
        public string UnavailableReason { get; set; } = string.Empty;

        public override string ToString() =>
            Available ? DisplayName : $"{DisplayName} (chưa sẵn sàng)";
    }
}
