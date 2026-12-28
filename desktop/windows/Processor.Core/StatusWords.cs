namespace DineroBook.Processor;

/// <summary>
/// What the Manager's Status page says about the service. Status names no
/// folder, no file and no place on the register's computer: where the data is
/// read is ours to know (owner, 2026-12-27). So the sentence is chosen by the
/// state and the code, and the service's own message, which names them, is
/// shown only for the states whose message is about the key or the account.
/// The full story is in the log.
/// </summary>
public static class StatusWords
{
    /// <summary>A running service that says nothing for this long is not well.</summary>
    public static readonly TimeSpan Late = TimeSpan.FromMinutes(2);

    private const string InstallAgain = "Go to Setup → Install / Update.";
    private const string OrSendLog = " If this stays, send us the log (Log tab → Open log folder).";

    public enum Health { Fine, Starting, NeedsYou }

    /// <param name="Problem">What is wrong, or "".</param>
    /// <param name="ToDo">What to do about it, or "" when the problem says it itself.</param>
    public sealed record Line(Health Health, string Problem = "", string ToDo = "");

    /// <summary>One line for everything the service reads: a problem first,
    /// then what is still starting.</summary>
    public static Line Together(params Line[] lines) => lines.MaxBy(l => l.Health) ?? new Line(Health.Fine);

    /// <param name="status">What a running service wrote last, or null when
    /// it has written nothing yet.</param>
    /// <param name="silentFor">With no status: for how long.</param>
    /// <param name="tooOld">The service that runs is an older one that does
    /// not know this part.</param>
    public static Line For(ProcessorStatus? status, DateTimeOffset now, TimeSpan silentFor = default, bool tooOld = false)
    {
        if (tooOld) return Wrong("The service on this computer is an older one.", InstallAgain);
        if (status is null)
        {
            return silentFor > Late
                ? Wrong("The service runs, but does not answer.", InstallAgain + OrSendLog)
                : new Line(Health.Starting);
        }
        if (now - status.UpdatedAt > Late && status.State != ProcessorState.Stopped) return Wrong("The service has stopped answering.", "Go to Setup → Restart." + OrSendLog);
        return status.State switch
        {
            ProcessorState.Idle or ProcessorState.Sending or ProcessorState.Waiting
                or ProcessorState.CollectOnly or ProcessorState.Off => new Line(Health.Fine),
            ProcessorState.Starting => new Line(Health.Starting),
            // Ours, and each says itself what to do.
            ProcessorState.NotSignedIn or ProcessorState.KeyUnreadable or ProcessorState.KeyRejected
                or ProcessorState.StoreClosed or ProcessorState.UpdateNeeded => Wrong(status.Message, ""),
            ProcessorState.SettingsInvalid => Wrong("The settings on this computer cannot be used.",
                "Go to Setup, look at every box, then choose Save settings. If that does not help, choose Install / Update."),
            ProcessorState.FolderUnavailable when Advice.IsAboutDeleting(status.Message) =>
                Wrong("The data is safe, but cleaning up on the register's computer does not work.", OrSendLog.TrimStart()),
            ProcessorState.FolderUnavailable => Wrong("The register cannot be read right now.", Advice.ForRegister(status.Message)),
            ProcessorState.RetryLater => Wrong("Sending to DineroBook does not work right now. It is tried again by itself.",
                Advice.ForSending(status.Message)),
            ProcessorState.FileStuck => Wrong("A part of the register's data cannot be sent. The rest goes on.", OrSendLog.TrimStart()),
            ProcessorState.Stopped => Wrong("The service is stopped.", "Go to Setup → Start."),
            _ => Wrong("The service has a problem.", OrSendLog.TrimStart()),
        };
    }

    private static Line Wrong(string problem, string toDo) => new(Health.NeedsYou, problem, toDo);
}
