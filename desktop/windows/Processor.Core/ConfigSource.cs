using System.Security.Cryptography;

namespace DineroBook.Processor;

/// <summary>What the engine runs with. <see cref="State"/> is empty when it
/// can run; otherwise it is the <see cref="ProcessorState"/> that explains
/// why not, with <see cref="Problem"/> in words. A class, not a record: a
/// record's generated ToString would print the key.</summary>
public sealed class EngineConfig(ProcessorSettings settings, Uri? apiBase, string? agentKey, string state, string problem)
{
    public ProcessorSettings Settings { get; } = settings;
    public Uri? ApiBase { get; } = apiBase;
    public string? AgentKey { get; } = agentKey;
    public string State { get; } = state;
    public string Problem { get; } = problem;

    public bool CanRun => State.Length == 0 && ApiBase is not null && AgentKey is not null;

    /// <summary>Whether files are copied out of Passport's folder: when the
    /// service can send them, or when "Send to DineroBook" is off and they
    /// are only being collected (no key or address needed for that).</summary>
    public bool CanCollect => State != ProcessorState.Off && (CanRun || !Settings.SendToDineroBook);

    public override string ToString() => $"EngineConfig({State}, {ApiBase}, key {(AgentKey is null ? "missing" : "present")})";
}

public interface IConfigSource
{
    /// <summary>The current settings and key; <paramref name="changed"/> is
    /// true when they differ from the previous call.</summary>
    EngineConfig Current(out bool changed);
}

/// <summary>
/// settings.json and agent-key.bin, read again whenever either file changes,
/// so "Connect again" or a new Passport folder takes effect within one poll
/// without restarting the service.
/// </summary>
public sealed class FileConfigSource(DataPaths paths, TimeProvider? time = null) : IConfigSource
{
    /// <summary>A file another program holds for a moment (the Manager saving,
    /// a virus scanner) is no reason to stop: the last settings are used this
    /// long before the failure counts.</summary>
    public static readonly TimeSpan Patience = TimeSpan.FromMinutes(1);

    private readonly SteadyTime _time = new(time ?? TimeProvider.System);
    private DateTimeOffset? _unreadableSince;
    private (Stamp Settings, Stamp Key)? _stamps;
    private EngineConfig? _current;
    /// <summary>The settings last read whole.</summary>
    private ProcessorSettings? _good;

    private readonly record struct Stamp(bool Exists, long Length, DateTime Write);

    private static Stamp StampOf(string path)
    {
        try
        {
            var fi = new FileInfo(path);
            return fi.Exists ? new Stamp(true, fi.Length, fi.LastWriteTimeUtc) : default;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return default;
        }
    }

    public EngineConfig Current(out bool changed)
    {
        var stamps = (StampOf(paths.Settings), StampOf(paths.AgentKey));
        if (_current is not null && _stamps == stamps)
        {
            changed = false;
            return _current;
        }
        var next = Load(out var passing);
        if (!passing)
        {
            _unreadableSince = null;
            _stamps = stamps;
            _current = next;
            changed = true;
            return next;
        }
        // Tried again on the next call.
        _stamps = null;
        _unreadableSince ??= _time.Now;
        if (_current is not null && (_current.Problem == next.Problem || _time.Now - _unreadableSince < Patience))
        {
            changed = false;
            return _current;
        }
        _current = next;
        changed = true;
        return next;
    }

    /// <param name="passing">A file could not be read just now.</param>
    private EngineConfig Load(out bool passing)
    {
        passing = false;
        ProcessorSettings settings;
        string settingsProblem;
        try
        {
            settings = ProcessorSettings.Load(paths, out settingsProblem);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            passing = true;
            return new EngineConfig(_current?.Settings ?? new ProcessorSettings(), null, null, ProcessorState.SettingsInvalid,
                $"Cannot read {paths.Settings}: {Faults.Describe(ex)} Trying again.");
        }
        if (settingsProblem.Length > 0)
        {
            // The defaults are not what the store chose: with them Send would
            // turn itself on. What was read before still holds.
            settingsProblem += " Open Advanced settings in DineroBook Manager, look at every box, then choose Save settings.";
            if (_good is null) return new EngineConfig(settings, null, null, ProcessorState.SettingsInvalid, settingsProblem);
            settings = _good;
        }
        _good = settings;
        if (!ApiAddress.TryParse(settings.ApiUrl, out var apiBase, out var addressError))
        {
            return new EngineConfig(settings, null, null, ProcessorState.SettingsInvalid,
                "settings.json: " + addressError);
        }
        string? key;
        try
        {
            key = AgentKeyStore.Load(paths.AgentKey);
        }
        catch (CryptographicException ex)
        {
            return new EngineConfig(settings, apiBase, null, ProcessorState.KeyUnreadable,
                Faults.WithCode("The saved agent key cannot be read on this computer. Open DineroBook Manager and choose Connect again.", Faults.Code(ex)));
        }
        catch (UnauthorizedAccessException ex)
        {
            return new EngineConfig(settings, apiBase, null, ProcessorState.KeyUnreadable,
                Faults.WithCode("The service may not read the saved agent key. Open DineroBook Manager and choose Install / Update to fix the permissions.", Faults.Code(ex)));
        }
        catch (IOException ex)
        {
            passing = true;
            return new EngineConfig(settings, apiBase, null, ProcessorState.KeyUnreadable,
                $"Cannot read the saved agent key just now: {Faults.Describe(ex)} Trying again.");
        }
        if (key is null)
        {
            return new EngineConfig(settings, apiBase, null, ProcessorState.NotSignedIn,
                "Not connected yet. Open DineroBook Manager and choose Connect, with a connect code from DineroBook (Account → Devices → Connect a computer).");
        }
        return new EngineConfig(settings, apiBase, key, "", settingsProblem);
    }
}

/// <summary>
/// The settings as the BOInBox lane sees them
/// (<see cref="ProcessorSettings.ForBoInBox"/>), and
/// <see cref="ProcessorState.Off"/> while "Send back office changes too" is off, or
/// while it names the BOOutbox folder (its files would go twice).
/// </summary>
public sealed class BoInBoxConfigSource(IConfigSource machine) : IConfigSource
{
    private EngineConfig? _current;

    public EngineConfig Current(out bool changed)
    {
        var cfg = machine.Current(out changed);
        if (_current is null || changed)
        {
            _current = For(cfg);
            changed = true;
        }
        return _current;
    }

    private static EngineConfig For(EngineConfig cfg)
    {
        var settings = cfg.Settings.ForBoInBox();
        if (!cfg.Settings.ReadBoInBox) return Off(settings, "The back office's changes are not read.");
        if (ProcessorSettings.SameFolder(settings.WatchFolder, cfg.Settings.WatchFolder))
        {
            return Off(settings, "The back office has the same address as the register, so it is not read. Give it its own in Advanced settings.");
        }
        return new EngineConfig(settings, cfg.ApiBase, cfg.AgentKey, cfg.State, cfg.Problem);
    }

    // No key while off: turned on again, the engine sees a new key and
    // starts sending with it.
    private static EngineConfig Off(ProcessorSettings settings, string why) =>
        new(settings, null, null, ProcessorState.Off, why);
}
