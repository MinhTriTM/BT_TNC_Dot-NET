namespace VoiceCraft_TTS.Models
{
    public class VoiceModel
    {
        public string Id { get; set; } = string.Empty;
        public string Name { get; set; } = string.Empty;
        public string Language { get; set; } = string.Empty;
        public string Gender { get; set; } = string.Empty;
        public string Source { get; set; } = "Windows Engine"; // "Windows Engine" hoặc "AI Neural Engine"

        /// <summary>
        /// Tên engine backend ("piper", "vieneu", "viettts", "edge"); rỗng với
        /// giọng Windows. Cần thiết vì mỗi giọng chỉ chạy được trên đúng engine
        /// của nó — gửi voice của Piper sang Edge là lỗi ngay.
        /// </summary>
        public string Engine { get; set; } = string.Empty;

        /// <summary>Vùng miền (Bắc/Trung/Nam) nếu engine có cung cấp.</summary>
        public string Region { get; set; } = string.Empty;

        public override string ToString()
        {
            return $"[{Source}] {Name}";
        }
    }

    public class HistoryItem
    {
        public string Id { get; set; } = System.Guid.NewGuid().ToString();
        public string Text { get; set; } = string.Empty;
        public string VoiceName { get; set; } = string.Empty;
        public string Engine { get; set; } = string.Empty;
        public System.DateTime Timestamp { get; set; } = System.DateTime.Now;
        public string? AudioFilePath { get; set; }
    }
}
