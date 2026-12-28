namespace DineroBook.CheckDesk.OldProgram;

/// <summary>Our own copy of the old program's database: the only thing
/// the look ever opens as a database. The original is read once, to
/// copy it. The copy holds real customers, so it goes when the look
/// ends, and one a stopped look left behind goes at the next.</summary>
public sealed class CopyOfFile : IDisposable
{
    private readonly string _folder;

    public CopyOfFile(string original, string folder)
    {
        _folder = folder;
        DeleteFolder();
        Directory.CreateDirectory(folder);
        File = Path.Combine(folder, "copy" + Path.GetExtension(original));
        try
        {
            using var from = new FileStream(
                original, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using var to = new FileStream(File, FileMode.CreateNew, FileAccess.Write);
            from.CopyTo(to);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            DeleteFolder();
            throw new OldDataException(
                $"The file could not be copied. Close the old program on every computer and try again. ({e.Message})");
        }
        catch
        {
            DeleteFolder();
            throw;
        }
    }

    public string File { get; }

    /// <summary>False when the copy is still there.</summary>
    public bool Gone => !Directory.Exists(_folder);

    public void Dispose() => DeleteFolder();

    /// <summary>Access keeps a lock file beside a database while a
    /// program has it open (or stopped without closing it).</summary>
    public static bool InUse(string original) =>
        System.IO.File.Exists(Path.ChangeExtension(original, ".ldb"))
        || System.IO.File.Exists(Path.ChangeExtension(original, ".laccdb"));

    private void DeleteFolder()
    {
        try
        {
            if (Directory.Exists(_folder)) Directory.Delete(_folder, recursive: true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            // Told to the person through Gone.
        }
    }
}
