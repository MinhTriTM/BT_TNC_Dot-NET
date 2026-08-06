using System;
using System.Collections.Generic;
using System.IO;
using System.Speech.Synthesis;
using System.Threading.Tasks;
using System.Xml;
using VoiceCraft_TTS.Models;

namespace VoiceCraft_TTS.Services
{
    /// <summary>
    /// Bọc SAPI (System.Speech) cho nhánh offline.
    ///
    /// SpeechSynthesizer không có thuộc tính Pitch, nên muốn đổi cao độ phải đi
    /// qua SSML với thẻ &lt;prosody pitch&gt;. Bản cũ bỏ hẳn pitch khiến slider
    /// Cao độ không có tác dụng gì khi dùng Windows Engine.
    /// </summary>
    public class WindowsTtsService : IDisposable
    {
        private readonly SpeechSynthesizer _synthesizer;

        public event EventHandler<SpeakCompletedEventArgs>? SpeakCompleted;

        public WindowsTtsService()
        {
            _synthesizer = new SpeechSynthesizer();
            _synthesizer.SpeakCompleted += (s, e) => SpeakCompleted?.Invoke(this, e);
        }

        public List<VoiceModel> GetInstalledVoices()
        {
            var list = new List<VoiceModel>();
            foreach (var voice in _synthesizer.GetInstalledVoices())
            {
                // Giọng bị tắt trong Control Panel vẫn xuất hiện ở đây nhưng
                // SelectVoice sẽ ném lỗi, nên loại luôn từ đầu.
                if (!voice.Enabled) continue;

                var info = voice.VoiceInfo;
                list.Add(new VoiceModel
                {
                    Id = info.Name,
                    Name = info.Name,
                    Language = info.Culture.DisplayName,
                    Gender = info.Gender.ToString(),
                    Source = "Windows Engine"
                });
            }
            return list;
        }

        /// <summary>
        /// Chọn giọng; giọng không tồn tại/bị tắt thì giữ giọng mặc định thay vì
        /// làm cả lệnh đọc thất bại.
        /// </summary>
        private static void TrySelectVoice(SpeechSynthesizer synth, string voiceName)
        {
            if (string.IsNullOrEmpty(voiceName)) return;
            try
            {
                synth.SelectVoice(voiceName);
            }
            catch (ArgumentException ex)
            {
                System.Diagnostics.Debug.WriteLine(
                    $"Không chọn được giọng '{voiceName}', dùng giọng mặc định: {ex.Message}");
            }
        }

        /// <summary>
        /// Bọc văn bản thành SSML để áp cao độ.
        ///
        /// Thang pitch của slider là -10..10, còn SSML nhận phần trăm; nhân 5 cho
        /// ra khoảng ±50% — đủ nghe rõ mà không méo giọng thành robot.
        /// </summary>
        private static string BuildSsml(string text, int pitch, string culture)
        {
            int percent = Math.Clamp(pitch, -10, 10) * 5;
            string sign = percent >= 0 ? "+" : "-";
            string escaped = System.Security.SecurityElement.Escape(text) ?? string.Empty;

            return
                "<speak version=\"1.0\" xmlns=\"http://www.w3.org/2001/10/synthesis\" " +
                $"xml:lang=\"{culture}\">" +
                $"<prosody pitch=\"{sign}{Math.Abs(percent)}%\">{escaped}</prosody>" +
                "</speak>";
        }

        /// <summary>Culture của giọng đang chọn — SSML bắt buộc có xml:lang.</summary>
        private static string CultureOf(SpeechSynthesizer synth) =>
            synth.Voice?.Culture?.Name ?? "vi-VN";

        public void Speak(string text, string voiceName, int rate = 0, int volume = 100, int pitch = 0)
        {
            _synthesizer.SpeakAsyncCancelAll();
            TrySelectVoice(_synthesizer, voiceName);
            _synthesizer.Rate = Math.Clamp(rate, -10, 10);
            _synthesizer.Volume = Math.Clamp(volume, 0, 100);

            if (pitch == 0)
            {
                // Đường đi thẳng: không cần SSML thì tránh luôn rủi ro escape sai
                _synthesizer.SpeakAsync(text);
                return;
            }

            try
            {
                _synthesizer.SpeakSsmlAsync(BuildSsml(text, pitch, CultureOf(_synthesizer)));
            }
            catch (XmlException ex)
            {
                // Văn bản có ký tự khiến SSML không hợp lệ — vẫn phải đọc được,
                // chỉ mất phần cao độ.
                System.Diagnostics.Debug.WriteLine($"SSML không hợp lệ, đọc dạng thường: {ex.Message}");
                _synthesizer.SpeakAsync(text);
            }
        }

        public void Pause()
        {
            if (_synthesizer.State == SynthesizerState.Speaking)
            {
                _synthesizer.Pause();
            }
        }

        public void Resume()
        {
            if (_synthesizer.State == SynthesizerState.Paused)
            {
                _synthesizer.Resume();
            }
        }

        public void Stop()
        {
            _synthesizer.SpeakAsyncCancelAll();
        }

        /// <summary>
        /// Xuất WAV bằng một synthesizer riêng để không đụng tới phiên đang phát.
        /// </summary>
        public async Task ExportToWavAsync(
            string text, string voiceName, string outputFilePath,
            int rate = 0, int volume = 100, int pitch = 0)
        {
            await Task.Run(() =>
            {
                using var synth = new SpeechSynthesizer();
                TrySelectVoice(synth, voiceName);
                synth.Rate = Math.Clamp(rate, -10, 10);
                synth.Volume = Math.Clamp(volume, 0, 100);

                synth.SetOutputToWaveFile(outputFilePath);
                try
                {
                    if (pitch == 0) synth.Speak(text);
                    else synth.SpeakSsml(BuildSsml(text, pitch, CultureOf(synth)));
                }
                catch (XmlException ex)
                {
                    System.Diagnostics.Debug.WriteLine($"SSML không hợp lệ, xuất dạng thường: {ex.Message}");
                    synth.Speak(text);
                }
                finally
                {
                    // Không giải phóng file handle thì file WAV bị khoá, người dùng
                    // không mở được ngay sau khi xuất.
                    synth.SetOutputToNull();
                }
            });
        }

        public void Dispose()
        {
            _synthesizer?.Dispose();
            GC.SuppressFinalize(this);
        }
    }
}
