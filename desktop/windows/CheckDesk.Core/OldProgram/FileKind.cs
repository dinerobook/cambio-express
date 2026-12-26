namespace DineroBook.CheckDesk.OldProgram;

/// <summary>What a file or a stored picture is, from its first bytes
/// alone. A picture that starts like none of these is likely locked
/// (encrypted), which is what the look has to find out.</summary>
public static class FileKind
{
    public const int HeadBytes = 64;
    public const string Unknown = "unknown, may be encrypted";
    public const string Access = "Access database";

    public static string Of(ReadOnlySpan<byte> head)
    {
        if (head.IsEmpty) return "empty";
        if (head.StartsWith(new byte[] { 0xFF, 0xD8, 0xFF })) return "JPEG picture";
        if (head.StartsWith(new byte[] { 0x89, 0x50, 0x4E, 0x47 })) return "PNG picture";
        if (head.StartsWith("GIF8"u8)) return "GIF picture";
        if (head.StartsWith("BM"u8)) return "BMP picture";
        if (head.StartsWith("II*\0"u8) || head.StartsWith("MM\0*"u8)) return "TIFF picture";
        if (head.StartsWith("%PDF"u8)) return "PDF";
        if (head.StartsWith("PK"u8)) return "ZIP";
        if (head.StartsWith("MZ"u8)) return "program";
        if (head.StartsWith("SQLite format 3"u8)) return "SQLite database";
        if (head.StartsWith(new byte[] { 0x15, 0x1C })) return "picture wrapped by Access";
        if (head.Length > 19 && (head[4..].StartsWith("Standard Jet DB"u8) || head[4..].StartsWith("Standard ACE DB"u8)))
        {
            return Access;
        }
        return IsText(head) ? "text" : Unknown;
    }

    /// <summary>The first bytes of a file another program may have open.</summary>
    public static byte[] Head(string file)
    {
        using var stream = new FileStream(
            file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        var head = new byte[HeadBytes];
        return head[..stream.ReadAtLeast(head, HeadBytes, throwOnEndOfStream: false)];
    }

    private static bool IsText(ReadOnlySpan<byte> head)
    {
        foreach (var b in head)
        {
            if (b is not ((byte)'\t' or (byte)'\r' or (byte)'\n' or (>= 0x20 and < 0x7F))) return false;
        }
        return true;
    }
}
