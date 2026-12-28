using System.Text.RegularExpressions;

namespace DineroBook.Processor;

/// <summary>
/// Where the data is read is not said on a screen or in a log (owner,
/// 2026-12-27: whoever looks could build a back office of their own with
/// it). Our own sentences say "the register" and "the back office". This is
/// for what does not come from us, a path inside Windows' own words, and for
/// the logs an older version wrote. Both logs and the Log page go through
/// <see cref="Hide"/>.
/// </summary>
public static partial class PlaceNames
{
    /// <summary>What the register writes, as the log calls it.</summary>
    public const string Register = "Register";

    /// <summary>What a back office writes for the register.</summary>
    public const string BackOffice = "Back office";

    private const string Hidden = "(address hidden)";

    /// <summary>What cannot be read, in a sentence: "the register".</summary>
    /// <param name="place"><see cref="Register"/> or <see cref="BackOffice"/>.</param>
    public static string InWords(string place) => place == BackOffice ? "the back office's changes" : "the register";

    /// <summary>Where it is read, without the address: "its usual address".</summary>
    public static string At(string path) =>
        IsUsual(path, ProcessorSettings.DefaultWatchFolder) || IsUsual(path, ProcessorSettings.DefaultBoInBoxFolder)
            ? "its usual address"
            : "an address set on this computer";

    /// <summary>What "Change address" shows: an address a person chose, so
    /// that they find their own choice again (owner, 2026-12-28). The one the
    /// program came with is not written, "": support's code may be typed by
    /// somebody at the store.</summary>
    /// <param name="chosen">Chosen in this window, also when it is the usual one.</param>
    public static string ToShow(string path, string usual, bool chosen) =>
        chosen || !IsUsual(path, usual) ? path : "";

    public static bool IsUsual(string path, string usual) =>
        string.IsNullOrWhiteSpace(path) || ProcessorSettings.SameFolder(path, usual);

    public static string Hide(string text)
    {
        if (text.Length == 0) return text;
        text = Quoted().Replace(text, Hidden);
        text = Share().Replace(text, Hidden);
        text = Local().Replace(text, Hidden);
        // An older version: "Cannot open the Passport folder \\…: …".
        text = OldPhrase().Replace(text, "the register");
        text = Outbox().Replace(text, Register);
        text = Inbox().Replace(text, BackOffice);
        return Gateway().Replace(text, "the register");
    }

    /// <summary>A network path in quotes, as .NET writes it: all of it, spaces too.</summary>
    [GeneratedRegex("""(['"])\\\\[^'"]*\1""", RegexOptions.CultureInvariant)]
    private static partial Regex Quoted();

    /// <summary>A network path: its folders may hold spaces, its last part ends
    /// at one. The only shares this program knows are the register's.</summary>
    [GeneratedRegex("""\\\\(?:[^\\:;,'"<>|\r\n]+\\)*[^\\\s:;,'"<>|]*""", RegexOptions.CultureInvariant)]
    private static partial Regex Share();

    /// <summary>A path on this computer that carries one of the names (a test
    /// folder, or our own state\boinbox).</summary>
    [GeneratedRegex("""[A-Z]:\\(?:[^\\:;,'"<>|\r\n]+\\)*?(?:XMLGateway|BOOutBox|BOInBox)(?:\\[^\\\s:;,'"<>|]*)*""",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Local();

    [GeneratedRegex(@"the Passport folder(?: \(address hidden\))?", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex OldPhrase();

    [GeneratedRegex("BOOutBox", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Outbox();

    [GeneratedRegex("BOInBox", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Inbox();

    [GeneratedRegex("XMLGateway", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Gateway();
}
