using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

// Long-lived, local-only worker. Frames carry encoded image bytes, then UTF-8 text.
internal static class DriveFinderOcr
{
    private static readonly Regex NumberPart = new Regex(@"^[0-9][0-9.,%]*$");

    private static string FormatLine(OcrLine line)
    {
        var text = new StringBuilder();
        OcrWord previous = null;
        foreach (var word in line.Words)
        {
            if (previous != null)
            {
                var left = previous.BoundingRect;
                var right = word.BoundingRect;
                double gap = right.X - left.X - left.Width;
                bool sameNumber = NumberPart.IsMatch(previous.Text) && NumberPart.IsMatch(word.Text)
                    && gap >= -1 && gap <= Math.Max(2, Math.Min(left.Height, right.Height) * 0.45);
                if (!sameNumber) text.Append(' ');
            }
            text.Append(word.Text);
            previous = word;
        }
        return text.ToString();
    }

    private static string ReadImage(OcrEngine engine, byte[] bytes)
    {
        using (var stream = new InMemoryRandomAccessStream())
        {
            using (var writer = new DataWriter(stream.GetOutputStreamAt(0)))
            {
                writer.WriteBytes(bytes);
                writer.StoreAsync().AsTask().GetAwaiter().GetResult();
                writer.DetachStream().Dispose();
            }
            stream.Seek(0);
            var decoder = BitmapDecoder.CreateAsync(stream).AsTask().GetAwaiter().GetResult();
            // Request decoder-side scaling before allocating the OCR bitmap.
            var transform = new BitmapTransform();
            double scale = Math.Min(1.0, 2800.0 / Math.Max(decoder.PixelWidth, decoder.PixelHeight));
            transform.ScaledWidth = (uint)Math.Max(1.0, Math.Round(decoder.PixelWidth * scale));
            transform.ScaledHeight = (uint)Math.Max(1.0, Math.Round(decoder.PixelHeight * scale));
            using (var bitmap = decoder.GetSoftwareBitmapAsync(
                BitmapPixelFormat.Bgra8, BitmapAlphaMode.Premultiplied, transform,
                ExifOrientationMode.RespectExifOrientation, ColorManagementMode.DoNotColorManage
            ).AsTask().GetAwaiter().GetResult())
            {
                var result = engine.RecognizeAsync(bitmap).AsTask().GetAwaiter().GetResult();
                var text = new StringBuilder();
                foreach (var line in result.Lines) text.AppendLine(FormatLine(line));
                return text.ToString();
            }
        }
    }

    private static void WriteFrame(BinaryWriter writer, bool ok, string text)
    {
        var bytes = Encoding.UTF8.GetBytes(text);
        writer.Write(ok ? bytes.Length : -bytes.Length - 1);
        writer.Write(bytes);
        writer.Flush();
    }

    private static void Main()
    {
        using (var input = new BinaryReader(Console.OpenStandardInput()))
        using (var output = new BinaryWriter(Console.OpenStandardOutput()))
        {
            var engine = OcrEngine.TryCreateFromLanguage(new Language("zh-Hans"));
            if (engine == null) engine = OcrEngine.TryCreateFromUserProfileLanguages();
            if (engine == null)
            {
                WriteFrame(output, false, "Windows OCR language unavailable");
                return;
            }
            WriteFrame(output, true, engine.RecognizerLanguage.LanguageTag);
            while (true)
            {
                int size;
                try { size = input.ReadInt32(); } catch (EndOfStreamException) { return; }
                if (size <= 0 || size > 134217728) return;
                var image = input.ReadBytes(size);
                if (image.Length != size) return;
                try { WriteFrame(output, true, ReadImage(engine, image)); }
                catch (Exception ex) { WriteFrame(output, false, ex.Message); }
            }
        }
    }
}
