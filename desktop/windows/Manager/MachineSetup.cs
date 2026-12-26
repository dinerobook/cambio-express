using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.Versioning;
using System.Security.Principal;
using DineroBook.Processor;
using DineroBook.Processor.Connect;

namespace DineroBook.Manager;

/// <summary>Is this Manager running as administrator, and how to ask for it.</summary>
[SupportedOSPlatform("windows")]
internal static class Elevation
{
    public static bool IsElevated
    {
        get
        {
            using var id = WindowsIdentity.GetCurrent();
            return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
        }
    }

    /// <summary>Starts this Manager again as administrator (Windows asks).
    /// False when the person said no.</summary>
    public static bool RestartElevated(IReadOnlyList<string> args)
    {
        try
        {
            Process.Start(new ProcessStartInfo(Environment.ProcessPath!)
            {
                UseShellExecute = true,
                Verb = "runas",
                Arguments = string.Join(" ", args.Select(Quote)),
            });
            return true;
        }
        catch (Win32Exception ex) when (ex.NativeErrorCode == 1223)
        {
            return false;
        }
    }

    private static string Quote(string a) => a.Length > 0 && !a.Any(c => char.IsWhiteSpace(c) || c == '"') ? a : "\"" + a.Replace("\"", "\\\"") + "\"";
}

/// <summary>
/// The Manager's writes to the data folder: settings.json and the agent
/// key, with the folder's permissions. For the machine's own folder
/// (ProgramData) this needs administrator rights. A <c>--data-dir</c> test
/// folder is left with its normal permissions, and its key file also admits
/// the person running the Manager, so a <c>--console</c> Processor started
/// by the same person can read it.
/// </summary>
[SupportedOSPlatform("windows")]
internal sealed class MachineSetup(DataPaths paths)
{
    public DataPaths Paths => paths;

    /// <summary>Connecting and settings may be saved from here.</summary>
    public bool CanWrite => paths.IsCustom || Elevation.IsElevated;

    /// <summary>Who besides SYSTEM and Administrators reads the key: the
    /// service's account (NetworkService) and its own service SID.</summary>
    public IReadOnlyList<SecurityIdentifier> ServiceIdentities()
    {
        var list = new List<SecurityIdentifier> { DataFolderSecurity.NetworkService };
        if (ServiceControl.ServiceSid() is { } service) list.Add(service);
        if (paths.IsCustom && WindowsIdentity.GetCurrent().User is { } me) list.Add(me);
        return list.Distinct().ToList();
    }

    /// <summary>Creates the folders and (machine folder only) sets their
    /// permissions.</summary>
    public void SecureFolder()
    {
        if (paths.IsCustom)
        {
            Directory.CreateDirectory(paths.Root);
            Directory.CreateDirectory(paths.State);
            return;
        }
        RequireElevation();
        DataFolderSecurity.Apply(paths, ServiceIdentities(), ownedByAdministrators: true);
    }

    private ProcessorSettings? _last;

    /// <summary>What is wrong with settings.json, or "".</summary>
    public string SettingsProblem { get; private set; } = "";

    /// <summary>The settings to show. While another program holds the file
    /// (a backup, a virus scanner), the ones read last.</summary>
    public ProcessorSettings LoadSettings()
    {
        try
        {
            _last = ProcessorSettings.Load(paths, out var problem);
            SettingsProblem = problem;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            if (_last is null) SettingsProblem = "settings.json cannot be read: " + Faults.Describe(ex);
        }
        return _last ?? new ProcessorSettings();
    }

    public void SaveSettings(ProcessorSettings settings)
    {
        RequireWrite();
        SecureFolder();
        settings.Save(paths);
    }

    /// <summary>Said after connecting to another store than before.</summary>
    public string OtherStoreNote { get; private set; } = "";

    /// <summary>Saves a newly issued key, then records which store it is.
    /// Another store than before: with the service stopped, and what waited
    /// for the old one put aside first (<see cref="OtherStore"/>).</summary>
    public void SaveKey(IssuedKey key, ConnectedStore store)
    {
        RequireWrite();
        SecureFolder();
        OtherStoreNote = "";
        var before = ProcessorSettings.Load(paths, out _);
        if (!OtherStore.Is(before, store.StoreId))
        {
            Record(key, store);
            return;
        }
        var aside = paths.IsCustom ? Switch() : ServiceControl.WhileStopped(Switch);
        OtherStoreNote = "This computer sent another store's files before. Its lists were cleared"
                         + (aside.Files == 0 ? "." : $", and {aside.Files:N0} file(s) still waiting for that store were not sent. They are kept in {aside.Folder}.");

        OtherStore.Aside Switch()
        {
            var moved = OtherStore.SetAside(paths, before.FilesOfStoreId!.Value, DateTimeOffset.Now);
            Record(key, store);
            return moved;
        }
    }

    private void Record(IssuedKey key, ConnectedStore store)
    {
        AgentKeyStore.Save(paths.AgentKey, key.Key,
            DataFolderSecurity.ForKeyFile(ServiceIdentities(), ownedByAdministrators: !paths.IsCustom));
        var settings = ProcessorSettings.Load(paths, out _);
        settings.StoreId = settings.FilesOfStoreId = store.StoreId;
        settings.StoreName = store.StoreName;
        settings.KeyId = key.Id;
        settings.KeyLabel = key.Label;
        settings.ConnectedBy = store.ConnectedBy;
        settings.ConnectedAt = DateTimeOffset.Now;
        settings.Save(paths);
    }

    /// <summary>The saved key (for Test connection). Null when none.</summary>
    public string? LoadKey()
    {
        RequireWrite();
        return AgentKeyStore.Load(paths.AgentKey);
    }

    public void ForgetKey()
    {
        RequireWrite();
        AgentKeyStore.Delete(paths.AgentKey);
        var settings = ProcessorSettings.Load(paths, out _);
        settings.StoreId = null;
        settings.StoreName = "";
        settings.KeyId = null;
        settings.KeyLabel = "";
        settings.ConnectedBy = "";
        settings.ConnectedAt = null;
        settings.Save(paths);
    }

    private void RequireWrite()
    {
        if (!CanWrite) throw new UnauthorizedAccessException("This needs administrator rights: choose Restart as administrator.");
    }

    private static void RequireElevation()
    {
        if (!Elevation.IsElevated) throw new UnauthorizedAccessException("This needs administrator rights: choose Restart as administrator.");
    }

    /// <summary>The adapter the connect call saves through.</summary>
    public IKeySink Sink() => new KeySink(this);

    private sealed class KeySink(MachineSetup setup) : IKeySink
    {
        public void Save(IssuedKey key, ConnectedStore store) => setup.SaveKey(key, store);
    }
}
