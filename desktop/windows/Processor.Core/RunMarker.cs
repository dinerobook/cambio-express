using System.Globalization;

namespace DineroBook.Processor;

/// <summary>
/// Notices that the last run of the service ended without closing: a power
/// cut, a crash Windows ended on the spot, the process ended in Task
/// Manager. Nothing can be logged at that moment, so the next start says it.
/// <c>state\running.txt</c> holds when this run started and is deleted by a
/// normal stop; still there at the next start, that run never closed.
/// </summary>
public sealed class RunMarker(DataPaths paths)
{
    private string File => Path.Combine(paths.State, "running.txt");

    /// <summary>Marks this run as started. Returns what to log about the
    /// last one, or null when it closed normally.</summary>
    /// <param name="startedWindows">When this computer was last started.</param>
    public string? Begin(DateTimeOffset now, DateTimeOffset startedWindows)
    {
        var told = LastRun(startedWindows);
        Directory.CreateDirectory(paths.State);
        AtomicFile.WriteAllText(File, now.ToString("O", CultureInfo.InvariantCulture));
        return told;
    }

    /// <summary>This run closed normally.</summary>
    public void End() => System.IO.File.Delete(File);

    private string? LastRun(DateTimeOffset startedWindows)
    {
        if (AtomicFile.TryReadShared(File) is not { } text) return null;
        var started = DateTimeOffset.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var at) ? at : (DateTimeOffset?)null;
        // Both folders write their status every few seconds. A status older
        // than the start is the run before's: this one ended before its first.
        var seen = new[] { paths.Status, paths.ForBoInBox().Status }
            .Select(p => ProcessorStatus.TryRead(p)?.UpdatedAt).Append(started).Max();
        var why = seen is null || startedWindows > seen
            ? $"This computer was started again at {Local(startedWindows)}: a power cut or a restart."
            : "This computer stayed on, so the service itself crashed or was ended: Windows Event Viewer → Windows Logs → Application has the details (.NET Runtime, Application Error).";
        return $"The last run ended without closing: started {Local(started)}, last seen working {Local(seen)}. {why} Files not sent yet are sent now.";
    }

    private static string Local(DateTimeOffset? at) =>
        at is { } t ? t.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) : "at an unknown time";
}
