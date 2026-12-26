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
        // not found, not answering, no connection (24 on: the network
        // calls the library makes to the scanner)
        6 or 8 or 25 or 26 or 30 or 31 or 32 or 47 or 49 => ScanErrors.NotConnected,
        10 or 15 or 23 => ScanErrors.NoCheck, // hopper empty, nothing to process, timed out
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

    /// <summary>True when the scanner is gone, not just unhappy with
    /// one question.</summary>
    public static bool IsLost(uint status) =>
        status == 23 || FromCall(status) == ScanErrors.NotConnected;

    /// <summary>The status in MagTek's words, for the scanner check and
    /// the log.</summary>
    public static string Describe(uint status) => status switch
    {
        0 => "0, success",
        2 => "2, bad parameter",
        6 => "6, device not found",
        7 => "7, access denied",
        8 => "8, device not responding",
        9 => "9, device not ready",
        10 => "10, hopper empty",
        23 => "23, timed out",
        25 => "25, could not connect to the device",
        26 => "26, device is not open",
        27 or 28 => $"{status}, MSXML problem",
        30 => "30, no network connection",
        49 => "49, bad connection",
        _ => $"{status}",
    };
}
