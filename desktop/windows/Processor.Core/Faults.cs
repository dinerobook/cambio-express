using System.ComponentModel;
using System.Diagnostics;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

namespace DineroBook.Processor;

/// <summary>
/// What went wrong, on one line, with its error code in square brackets at
/// the end (owner, 2026-12-25: a log someone sends us must say what the
/// problem is without a second question):
/// <code>
/// The network path was not found. [Windows 53]
/// No such host is known. (dinerobook.com:443) [Windows 11001 HostNotFound]
/// DineroBook answered with an error. [HTTP 503, request 3f0c…]
/// PJR001.XML did not answer within 30 seconds [timeout]
/// </code>
/// Every exception that reaches the log, the status page or a Manager
/// message goes through here (FaultTests reads the source for it).
/// </summary>
public static class Faults
{
    private const int Win32Facility = unchecked((int)0x80070000);
    private const int MaxPlaces = 5;

    /// <summary>The message in words and the code: for a failure we expect
    /// (a folder, a file, the network).</summary>
    public static string Describe(Exception ex) => WithCode(Message(ex), Code(ex));

    /// <summary>As <see cref="Describe(Exception)"/> without the folder Windows
    /// names behind its words: our own sentence says what it is, and where it
    /// is stays unsaid (<see cref="PlaceNames"/>).</summary>
    public static string Describe(Exception ex, string folder)
    {
        folder = folder.TrimEnd('\\');
        if (folder.Length == 0) return Describe(ex);
        return Describe(ex)
            .Replace($" : '{folder}'", "", StringComparison.OrdinalIgnoreCase)
            .Replace($" '{folder}'", "", StringComparison.OrdinalIgnoreCase)
            .Replace(folder + "\\", "", StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>For a failure nobody expected (a bug, a crash): also its
    /// type and where in our code it happened.</summary>
    public static string Unexpected(Exception ex)
    {
        var real = Unwrap(ex);
        var place = Place(real);
        return $"{real.GetType().Name}: {Describe(ex)}" + (place.Length > 0 ? " at " + place : "");
    }

    public static string WithCode(string text, string code) => code.Length > 0 ? $"{text} [{code}]" : text;

    /// <summary>The message on one line, with the inner one when it says
    /// more.</summary>
    public static string Message(Exception ex)
    {
        var outer = Unwrap(ex);
        if (Chain(outer).OfType<TimeoutException>().FirstOrDefault() is { } timeout)
        {
            // Of "The operation was canceled." and the sentence that says
            // which time limit ran out, either may be the outer one.
            return OneLine(timeout.Message.Length > outer.Message.Length ? timeout.Message : outer.Message);
        }
        var inner = Chain(outer).Last();
        return OneLine(outer.Message.Contains(inner.Message, StringComparison.Ordinal)
            ? outer.Message
            : outer.Message + " (" + inner.Message + ")");
    }

    /// <summary>The code without brackets: Windows' own number when there is
    /// one, else the most telling name there is. Never empty.</summary>
    public static string Code(Exception ex)
    {
        var chain = Chain(Unwrap(ex)).ToList();
        // First: a request that ran out of time carries the socket it then
        // closed (Windows 995), which says nothing.
        if (chain.Any(e => e is TimeoutException or FolderTimeoutException)) return "timeout";
        foreach (var e in Enumerable.Reverse(chain))
        {
            if (WindowsCode(e) is { } code) return code;
        }
        if (chain.OfType<HttpRequestException>().FirstOrDefault(e => e.HttpRequestError != HttpRequestError.Unknown) is { } http)
        {
            return http.HttpRequestError.ToString();
        }
        var last = chain[^1];
        return $"{last.GetType().Name} 0x{last.HResult:X8}";
    }

    /// <summary>Waits for a pass, but not once the service is told to stop: a
    /// call to a share that went away cannot be broken off, and waiting for it
    /// would make a normal stop look like a crash.</summary>
    public static Task<T> OrStop<T>(this Task<T> pass, CancellationToken stop)
    {
        Observe(pass);
        return pass.WaitAsync(stop);
    }

    /// <summary>Nobody waits for this call any more: whatever it ends with is
    /// not an error of its own.</summary>
    public static void Observe(Task task) =>
        _ = task.ContinueWith(t => _ = t.Exception, CancellationToken.None,
            TaskContinuationOptions.OnlyOnFaulted | TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);

    /// <summary>The folder or the way to it is gone, not just one file: the
    /// path (3), or one of Windows' network errors.</summary>
    public static bool IsFolderGone(IOException ex) =>
        ex is DirectoryNotFoundException or FolderTimeoutException
        || ((ex.HResult & unchecked((int)0xFFFF0000)) == Win32Facility
            && (ex.HResult & 0xFFFF) is 21 or 51 or 53 or 54 or 55 or 58 or 59 or 64 or 65 or 67 or 71 or 121 or 384
                or 1203 or 1219 or 1222 or 1225 or 1231 or 1232 or 1236 or 1272 or 1311 or 1326 or 2250);

    private static string? WindowsCode(Exception e) => e switch
    {
        SocketException s => $"Windows {s.NativeErrorCode} {s.SocketErrorCode}",
        Win32Exception w when w.NativeErrorCode != 0 => "Windows " + Number(w.NativeErrorCode),
        IOException or UnauthorizedAccessException or ExternalException or CryptographicException
            when (e.HResult & unchecked((int)0xFFFF0000)) == Win32Facility => $"Windows {e.HResult & 0xFFFF}",
        // DPAPI and the certificate store answer with whole HRESULTs.
        CryptographicException when (e.HResult & unchecked((int)0xFFFF0000)) != unchecked((int)0x80130000) => "Windows " + Number(e.HResult),
        _ => null,
    };

    private static string Number(int code) => code is >= 0 and <= 0xFFFF ? code.ToString() : $"0x{code:X8}";

    /// <summary>Our own methods the error went through, innermost first:
    /// "OutboxCollector.Collect:341 &lt; OutboxCollector.RunOnce:190".</summary>
    private static string Place(Exception ex)
    {
        var frames = new StackTrace(ex, fNeedFileInfo: true).GetFrames();
        var ours = frames.Where(f => f.GetMethod()?.DeclaringType?.Namespace?.StartsWith("DineroBook", StringComparison.Ordinal) == true).ToList();
        return string.Join(" < ", (ours.Count > 0 ? ours : frames.ToList()).Select(Name).Distinct().Take(MaxPlaces));

        static string Name(StackFrame f)
        {
            var method = f.GetMethod();
            var line = f.GetFileLineNumber();
            return MethodName(method) + (line > 0 ? ":" + line : "");
        }
    }

    /// <summary>"FolderLane.Loop", also for the classes the compiler makes
    /// for an async method or a lambda.</summary>
    private static string MethodName(MethodBase? method)
    {
        if (method is null) return "?";
        var name = Inside(method.Name) ?? method.Name;
        var type = method.DeclaringType;
        while (type is { DeclaringType: { } outer } && type.Name.StartsWith('<'))
        {
            name = Inside(type.Name) ?? name;
            type = outer;
        }
        return (type is null ? "" : type.Name + ".") + name;

        static string? Inside(string s)
        {
            var end = s.IndexOf('>');
            return s.StartsWith('<') && end > 1 ? s[1..end] : null;
        }
    }

    private static Exception Unwrap(Exception ex)
    {
        while (ex is AggregateException or TargetInvocationException && ex.InnerException is { } inner) ex = inner;
        return ex;
    }

    private static IEnumerable<Exception> Chain(Exception ex)
    {
        for (Exception? e = ex; e is not null; e = e.InnerException) yield return e;
    }

    /// <summary>Line breaks and tabs become spaces: one problem, one line.</summary>
    public static string OneLine(string text) =>
        string.Join(' ', text.Split((char[])['\r', '\n', '\t'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries));
}
