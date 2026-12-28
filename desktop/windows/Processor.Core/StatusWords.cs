namespace DineroBook.Processor;

/// <summary>
/// What the Manager says under the Windows service when the service runs and
/// something is wrong. It names no folder, no file and no place on the
/// register's computer: where the data is read is ours to know (owner,
/// 2026-12-27). So the sentence is chosen by the state and the code, and the
/// service's own message is shown only for the states whose message is about
/// the key or the account. The full story is in the log.
/// </summary>
public static class StatusWords
{
    /// <summary>A running service that says nothing for this long is not well.</summary>
    public static readonly TimeSpan Late = TimeSpan.FromMinutes(2);

    private const string InstallAgain = "Choose Install / Update.";
    private const string OrCall = " If this stays, " + Advice.CallSupport + ".";

    /// <param name="ToDo">What to do about it, or "" when the problem says it itself.</param>
    public sealed record Trouble(string Problem, string ToDo);

    /// <summary>What is wrong, or null while it works or is just starting.</summary>
    /// <param name="status">What a running service wrote last, or null when
    /// it has written nothing yet.</param>
    /// <param name="silentFor">With no status: for how long.</param>
    /// <param name="tooOld">The service that runs is an older one that does
    /// not know this part.</param>
    /// <param name="place">Whose status it is: <see cref="PlaceNames.Register"/>
    /// or <see cref="PlaceNames.BackOffice"/>.</param>
    public static Trouble? For(ProcessorStatus? status, DateTimeOffset now, TimeSpan silentFor = default, bool tooOld = false,
        string place = PlaceNames.Register)
    {
        var what = PlaceNames.InWords(place);
        if (tooOld) return new("The service on this computer is an older one.", InstallAgain);
        if (status is null) return silentFor > Late ? new("The service runs, but does not answer.", InstallAgain + OrCall) : null;
        if (now - status.UpdatedAt > Late && status.State != ProcessorState.Stopped) return new("The service has stopped answering.", "Choose Restart." + OrCall);
        return status.State switch
        {
            ProcessorState.Idle or ProcessorState.Sending or ProcessorState.Waiting
                or ProcessorState.CollectOnly or ProcessorState.Off or ProcessorState.Starting => null,
            // Ours, and each says itself what to do.
            ProcessorState.NotSignedIn or ProcessorState.KeyUnreadable or ProcessorState.KeyRejected
                or ProcessorState.StoreClosed or ProcessorState.UpdateNeeded => new(status.Message, ""),
            ProcessorState.SettingsInvalid or ProcessorState.FolderUnavailable when Advice.IsAboutDataFolder(status.Message) =>
                new("The service cannot use its own folder on this computer.", Advice.ForDataFolder(status.Message)),
            ProcessorState.SettingsInvalid => new("The settings on this computer cannot be used.",
                "Call DineroBook support: Advanced settings have to be looked at and saved again."),
            ProcessorState.FolderUnavailable when Advice.IsAboutDeleting(status.Message) =>
                new("The data is safe, but cleaning up on the register's computer does not work.", OrCall.TrimStart()),
            ProcessorState.FolderUnavailable => new($"The {what[4..]} cannot be read right now.", Advice.ForRegister(status.Message)),
            ProcessorState.RetryLater => new("Sending to DineroBook does not work right now. It is tried again by itself.",
                Advice.ForSending(status.Message)),
            ProcessorState.FileStuck => new($"A part of {(place == PlaceNames.BackOffice ? what : "the register's data")} cannot be sent. The rest goes on.", OrCall.TrimStart()),
            ProcessorState.Stopped => new("The service is stopped.", "Choose Start."),
            _ => new("The service has a problem.", OrCall.TrimStart()),
        };
    }
}
