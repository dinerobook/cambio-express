using System.Globalization;
using System.Text;

namespace DineroBook.CheckDesk.OldProgram;

/// <summary>What kinds of files sit beside the database, to find where
/// the pictures are and whether they are locked. How many, how big and
/// what they start like; never a file's or a folder's name, which can
/// be a customer's.</summary>
public static class FolderShape
{
    private const int MostFiles = 500_000;
    private const int OpenedPerKind = 200;

    private sealed class Kind
    {
        public long Files;
        public long Bytes;
        public readonly Dictionary<string, int> Starts = [];
    }

    public static string Describe(string folder, CancellationToken stop = default)
    {
        var kinds = new SortedDictionary<string, Kind>(StringComparer.Ordinal);
        var files = 0;
        foreach (var file in new DirectoryInfo(folder).EnumerateFiles("*", new EnumerationOptions
        {
            RecurseSubdirectories = true,
            IgnoreInaccessible = true,
        }))
        {
            stop.ThrowIfCancellationRequested();
            if (++files > MostFiles) break;
            try
            {
                var name = EndingOf(file.Name);
                if (!kinds.TryGetValue(name, out var kind)) kinds[name] = kind = new Kind();
                kind.Files++;
                kind.Bytes += file.Length;
                if (kind.Files > OpenedPerKind) continue;
                var start = FileKind.Of(FileKind.Head(file.FullName));
                kind.Starts[start] = kind.Starts.GetValueOrDefault(start) + 1;
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                // Gone or locked meanwhile: counted, not opened.
            }
        }

        var text = new StringBuilder();
        foreach (var (name, kind) in kinds)
        {
            var starts = kind.Starts.OrderByDescending(p => p.Value).Select(p => $"{p.Key} {p.Value}");
            text.AppendLine(CultureInfo.InvariantCulture,
                $"  {name}: {kind.Files:N0} files, {Size(kind.Bytes)}; starts like: {string.Join(", ", starts)}");
        }
        if (files > MostFiles) text.AppendLine("  (more files than we count)");
        return text.ToString();
    }

    private static string EndingOf(string name)
    {
        var ending = Path.GetExtension(name).TrimStart('.').ToLowerInvariant();
        return ending.Length is > 0 and <= 5 && ending.All(char.IsAsciiLetterOrDigit) && !ending.All(char.IsDigit)
            ? ending : "no usual ending";
    }

    private static string Size(long bytes) => bytes switch
    {
        >= 1_000_000_000 => $"{(bytes / 1e9).ToString("0.0", CultureInfo.InvariantCulture)} GB",
        >= 1_000_000 => $"{(bytes / 1e6).ToString("0.0", CultureInfo.InvariantCulture)} MB",
        _ => $"{Math.Ceiling(bytes / 1e3).ToString("0", CultureInfo.InvariantCulture)} KB",
    };
}
