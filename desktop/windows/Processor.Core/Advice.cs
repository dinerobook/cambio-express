using System.Globalization;
using System.Text.RegularExpressions;

namespace DineroBook.Processor;

/// <summary>
/// What to do about a problem, in plain words, from the code behind it
/// (owner, 2026-12-25). Shown in the Manager under the problem, never in the
/// log, where a problem stays one line. Nothing here tells anyone to turn off
/// a protection of Windows.
/// </summary>
public static partial class Advice
{
    private const string SendLog = "send us the log (Log tab → Open log folder)";

    /// <summary>The advice for a problem as <see cref="Faults"/> writes it, or
    /// "" when there is none (or the sentence already says it).</summary>
    /// <param name="asked">Someone is waiting for the answer (Connect, Test
    /// connection): "it goes by itself" is no help to them.</param>
    public static string For(string problem, bool asked = false)
    {
        var code = CodeOf(problem);
        if (code.Length == 0) return "";
        if (asked) return ForServer(code, asked: true);
        // It says itself what must be allowed; the folder can be read.
        if (IsAboutDeleting(problem) && Number(code) is 5 or 65) return "";
        return AboutFolder().IsMatch(problem) ? ForFolder(code) : ForServer(code);
    }

    /// <summary>The problem with its advice on the next line.</summary>
    public static string Under(string problem, bool asked = false) =>
        For(problem, asked) is { Length: > 0 } advice ? $"{problem}\nWhat to do: {advice}" : problem;

    /// <summary>The advice for the Status page when the register cannot be
    /// read: names no folder (<see cref="StatusWords"/>); what does need the
    /// folder is under Check in Setup.</summary>
    internal static string ForRegister(string problem)
    {
        var code = CodeOf(problem);
        return IsUnreachable(code)
            ? "Check that the register's computer is on, and that this computer is on the same network as it, by cable or Wi-Fi. "
              + "Nothing is lost: it carries on by itself."
            : Number(code) switch
            {
                112 or 39 => DiskFull,
                32 or 33 => "It is tried again by itself. If this stays, " + SendLog + ".",
                _ => "Go to Setup and choose Check: it says why. If Check works and this stays, " + SendLog + ".",
            };
    }

    /// <summary>The advice when sending does not work, whatever the sentence
    /// is about.</summary>
    internal static string ForSending(string problem) => ForServer(CodeOf(problem));

    /// <summary>Reading works; the originals cannot be deleted.</summary>
    internal static bool IsAboutDeleting(string problem) => AboutDeleting().IsMatch(problem);

    /// <param name="code">As <see cref="Faults.Code"/> gives it.</param>
    internal static string ForFolder(string code)
    {
        if (IsUnreachable(code)) return Unreachable;
        return Number(code) switch
        {
            2 or 3 => "Check the folder's name in Setup, or choose it with Browse.",
            67 => "Check the name of the computer and of the shared folder in Setup, or choose it with Browse. If the name is right, check that the Passport computer is on.",
            5 or 65 => "The Passport computer does not let this computer into the folder. If Check works in Setup and the service still says this, the folder lets you in but not this computer. "
                       + "Ask whoever looks after the Passport computer to let this computer read it.",
            1326 or 1327 or 1311 or 1331 or 1385 or 1907 =>
                "The Passport computer refused the sign-in. Ask whoever looks after it to let this computer read the folder.",
            1219 => "Windows is already connected to the Passport computer under another name. Restart this computer.",
            1272 => "Windows on this computer does not open shared folders that ask for no sign-in. Leave that protection on. "
                    + "Ask whoever looks after the Passport computer to let this computer sign in to the folder, or " + SendLog + ".",
            384 => "The Passport computer shares its folder in an old, unsafe way (SMB1). Do not turn SMB1 on here. "
                   + "Ask whoever looks after the Passport computer to turn on SMB2, or " + SendLog + ".",
            32 or 33 => Busy,
            112 or 39 => DiskFull,
            _ => "",
        };
    }

    internal static string ForServer(string code, bool asked = false)
    {
        var noInternet = asked ? LookAtInternet + " Then try again." : LookAtInternet + " Files wait and are sent by themselves.";
        if (code == "timeout") return noInternet;
        if (code.StartsWith("SecureConnectionError", StringComparison.Ordinal))
        {
            return "Check this computer's date and time. If they are right, an antivirus or the network may be in the way: " + SendLog + ".";
        }
        if (code.StartsWith("HTTP 5", StringComparison.Ordinal))
        {
            if (asked) return "This is on DineroBook's side. Try again in a few minutes. If it lasts more than an hour, " + SendLog + ".";
            return "Nothing to do here: this is on DineroBook's side, and the files are sent by themselves once it works. If it lasts more than an hour, " + SendLog + ".";
        }
        return Number(code) switch
        {
            11001 or 11002 or 11004 => "Check that this computer has internet, and that the DineroBook address in Setup is right.",
            10050 or 10051 or 10053 or 10054 or 10060 or 10061 or 10064 or 10065 => noInternet,
            32 or 33 => Busy,
            112 or 39 => DiskFull,
            _ => "",
        };
    }

    private const string Unreachable =
        "Check that the Passport computer is on, and that this computer is on the same network as it, by cable or Wi-Fi. "
        + "Nothing is lost: it carries on by itself once the folder can be reached.";

    private const string LookAtInternet =
        "Check that this computer has internet: open DineroBook in a browser. If that works, a firewall or antivirus may be stopping this program.";

    private const string Busy = "Another program has the file open. It is tried again by itself; nothing to do unless it stays.";

    private const string DiskFull = "This computer's disk is full. Make room on it; it then carries on by itself.";

    private static bool IsUnreachable(string code) => code == "timeout"
        || Number(code) is 21 or 51 or 53 or 54 or 55 or 58 or 59 or 64 or 71 or 121 or 1203 or 1222 or 1225 or 1231 or 1232 or 1236 or 2250;

    /// <summary>The last code in brackets, or "".</summary>
    private static string CodeOf(string problem) => LastCode().Match(problem) is { Success: true } m ? m.Groups[1].Value : "";

    private static int Number(string code) =>
        WindowsNumber().Match(code) is { Success: true } m && int.TryParse(m.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var n) ? n : 0;

    /// <summary>The last code in brackets: "[Windows 53]", "[HTTP 503, request 3f0c]", "[timeout]".</summary>
    [GeneratedRegex(@"\[((?:Windows \d|HTTP \d|timeout|SecureConnectionError)[^\]]*)\]", RegexOptions.RightToLeft | RegexOptions.CultureInvariant)]
    private static partial Regex LastCode();

    [GeneratedRegex(@"^Windows (\d+)", RegexOptions.CultureInvariant)]
    private static partial Regex WindowsNumber();

    [GeneratedRegex("^Could not delete ", RegexOptions.CultureInvariant)]
    private static partial Regex AboutDeleting();

    /// <summary>Our own sentences about Passport's folder; the rest is about
    /// sending or this computer.</summary>
    [GeneratedRegex(@"Cannot open the Passport folder|from the Passport folder|^Cannot read the folder ", RegexOptions.CultureInvariant)]
    private static partial Regex AboutFolder();
}
