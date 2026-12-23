namespace DineroBook.CheckDesk;

/// <summary>
/// What the Excella's numbers mean for the page (Excella &amp; Excella
/// STX manual 99875340). Two sets: the status a library call returns
/// (appendix B), and the ReturnCode the scanner itself puts in
/// CommandStatus after a document (tables 6-1 to 6-8). A call can
/// return "success" while the document jammed or never came, so both
/// are read.
/// </summary>
public static class ExcellaCodes
{
    public const uint Ok = 0;

    /// <summary>The page's error for a library call that failed.</summary>
    public static string FromCall(uint status) => status switch
    {
        6 or 8 or 25 or 26 or 49 => ScanErrors.NotConnected, // not found, not answering, no connection
        10 or 23 => ScanErrors.NoCheck, // hopper empty, timed out
        _ => ScanErrors.Failed,
    };

    /// <summary>The page's error for the scanner's own ReturnCode, or
    /// null when the document went through (0, or nothing there).</summary>
    public static string? FromDocument(string? returnCode)
    {
        if (!int.TryParse(returnCode?.Trim(), out var code) || code == 0) return null;
        return code switch
        {
            202 or 209 or 250 => ScanErrors.NoCheck, // no document, stopped, timed out
            203 or 204 or 205 or 210 => ScanErrors.Jam, // blocked, jammed, two at once, feed path
            _ => ScanErrors.Failed,
        };
    }
}
