using System.Globalization;

namespace DineroBook.CheckDesk;

/// <summary>
/// The window's own log (app.log beside settings.json), so a problem on
/// a store PC can be read afterwards. Never what is on a check: no
/// MICR line, number, amount, picture or page address goes in here.
/// Starts over once it passes <see cref="MaxBytes"/>, keeping the one
/// before as app.old.log.
/// </summary>
public sealed class AppLog
{
    public const long MaxBytes = 1_000_000;

    private readonly string _file;
    private readonly object _lock = new();

    public AppLog(string folder)
    {
        _file = Path.Combine(folder, "app.log");
    }

    public void Write(string line)
    {
        lock (_lock)
        {
            try
            {
                if (File.Exists(_file) && new FileInfo(_file).Length > MaxBytes)
                {
                    File.Move(_file, Path.ChangeExtension(_file, ".old.log"), overwrite: true);
                }
                var stamp = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture);
                File.AppendAllText(_file, $"{stamp} {line.ReplaceLineEndings(" ")}{Environment.NewLine}");
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                // A full or locked disk must never stop the counter.
            }
        }
    }
}
