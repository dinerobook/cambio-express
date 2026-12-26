namespace DineroBook.CheckDesk;

/// <summary>What the scanner read from one check. The routing, account
/// and check number come from the scanner's own MICR parse; the page
/// parses <see cref="Raw"/> itself when they are empty.</summary>
public sealed record ScanResult(
    string Raw,
    string Routing,
    string Account,
    string Number,
    long? AmountCents,
    byte[]? Front,
    byte[]? Back);

/// <summary>The reasons a scan gives nothing, as the page knows them
/// (frontend/src/lib/scanner.ts ScanErrorCode).</summary>
public static class ScanErrors
{
    public const string NotConnected = "not_connected";
    public const string NoCheck = "no_check";
    public const string Jam = "jam";
    public const string Busy = "busy";
    public const string Failed = "failed";
}

/// <summary>Why the scanner is not ready, as the page knows them
/// (frontend/src/lib/scanner.ts ScannerProblem).</summary>
public static class ScannerProblems
{
    /// <summary>Still looking: it has not answered yet.</summary>
    public const string Looking = "looking";
    /// <summary>MagTek's library is not on this computer.</summary>
    public const string NoDriver = "no_driver";
    /// <summary>It is there, but cannot be used.</summary>
    public const string BadDriver = "bad_driver";
    /// <summary>Nothing answered and Windows sees nothing from MagTek.</summary>
    public const string NotFound = "not_found";
    /// <summary>Windows sees it, but it does not answer: off, stuck or
    /// held by another program.</summary>
    public const string NoAnswer = "no_answer";
}

/// <summary>How the scanner is doing. <see cref="Detail"/> is for the
/// person setting it up or helping them, never shown on the page.</summary>
public sealed record ScannerInfo(
    bool Ready,
    string Problem = "",
    string Model = "",
    string Serial = "",
    string Firmware = "",
    string Detail = "");

public sealed class ScannerException : Exception
{
    public string Code { get; }

    public ScannerException(string code, string message = "") : base(message == "" ? code : message)
    {
        Code = code;
    }
}

/// <summary>A check scanner. <see cref="ScanAsync"/> gets it ready and
/// returns when a check has gone through, or throws a
/// <see cref="ScannerException"/>.</summary>
public interface IScanner
{
    /// <summary>Look for the scanner. Answers within a few seconds,
    /// with <see cref="ScannerProblems.Looking"/> when the scanner
    /// itself has not answered by then.</summary>
    Task<ScannerInfo> LookAsync();

    Task<ScanResult> ScanAsync(CancellationToken cancel);
}
