using System.Text.Json;
using System.Text.Json.Serialization;

namespace DineroBook.Processor;

/// <summary>
/// settings.json: what the Manager set. Every key is optional. The agent
/// key itself is NOT here (agent-key.bin); the store fields only say which
/// store that key belongs to, for the status page.
/// <para>
/// Keys an older version wrote (<c>patterns</c>, <c>maxConcurrentUploads</c>)
/// are ignored: every file goes, and the server's rate limit is the only
/// limit on uploads at once (owner, 2026-11-18).
/// </para>
/// </summary>
public sealed class ProcessorSettings
{
    /// <summary>Passport's BOOutbox is always a network share on the
    /// Passport server, which sits at this address at Gilbarco sites (the
    /// owner's LdPosService install guide uses the same path).</summary>
    public const string DefaultWatchFolder = @"\\10.5.48.2\XMLGateway\BOOutBox";
    /// <summary>The folder beside it: what a back office writes for
    /// Passport to take in (item changes, fuel prices, report requests).</summary>
    public const string DefaultBoInBoxFolder = @"\\10.5.48.2\XMLGateway\BOInBox";
    public const int DefaultPollSeconds = 5;

    public string ApiUrl { get; set; } = ServerContract.DefaultApiUrl;
    public string WatchFolder { get; set; } = DefaultWatchFolder;

    /// <summary>"Send back office changes too" in DineroBook Manager (owner,
    /// 2026-12-25): the files a back office writes for the register go to
    /// DineroBook as well, beside the BOOutbox ones. Off by default. Only
    /// ever read: DineroBook writes nothing there and deletes nothing
    /// there, whatever <see cref="DeleteFromOutbox"/> says.</summary>
    public bool ReadBoInBox { get; set; }
    public string BoInBoxFolder { get; set; } = DefaultBoInBoxFolder;

    public int PollSeconds { get; set; } = DefaultPollSeconds;

    /// <summary>"Delete files from the register" in DineroBook Manager: once a
    /// file is safely copied to this computer, delete it from Passport's
    /// folder (the way Modisoft's service works). Off by default: while
    /// Modisoft or another back office reads the same folder it must stay
    /// off, or they would never see the files (owner, 2026-11-20).</summary>
    public bool DeleteFromOutbox { get; set; }

    /// <summary>"Delete files from the temp folder" in DineroBook Manager:
    /// once DineroBook has a file (or refused it for good), delete its copy
    /// from this computer's temp folder (<see cref="DataPaths.Inbox"/>).
    /// Unticked, the copy is moved to <see cref="DataPaths.Archive"/>
    /// (one folder per day) and kept on this computer. On by default.</summary>
    public bool DeleteFromInbox { get; set; } = true;

    /// <summary>"Send to DineroBook", the switch beside the DineroBook
    /// address. Off: files are only collected in the temp folder
    /// (<see cref="DataPaths.Inbox"/>) for someone to take away by hand —
    /// nothing goes to the server, and no connection is needed. The owner
    /// uses it to gather files from any Passport folder (BOInBox too).
    /// Turned on again, the files waiting there are sent, then every file
    /// still at the register once more, as after a start. On by default.</summary>
    public bool SendToDineroBook { get; set; } = true;

    /// <summary>Whether the service may delete there now: never in a folder
    /// that is BOInBox, whichever box it was typed in.</summary>
    [JsonIgnore]
    public bool DeletesOriginals => DeleteFromOutbox && !IsBoInBox(WatchFolder);

    // Which store the saved key belongs to (written by the Manager on connect).
    public int? StoreId { get; set; }
    public string StoreName { get; set; } = "";
    /// <summary>The store this computer's lists and waiting files belong to
    /// (<see cref="OtherStore"/>); kept when the key is deleted.</summary>
    public int? FilesOfStoreId { get; set; }
    public int? KeyId { get; set; }
    public string KeyLabel { get; set; } = "";
    public string ConnectedBy { get; set; } = "";
    public DateTimeOffset? ConnectedAt { get; set; }

    [JsonIgnore]
    public int EffectivePollSeconds => Math.Clamp(PollSeconds, 2, 300);

    internal static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true,
    };

    /// <summary>Reads settings.json. A missing file (null) is the defaults; one
    /// that is empty or not valid JSON is the defaults plus a problem to show.</summary>
    public static ProcessorSettings Parse(string? json, out string problem)
    {
        problem = "";
        if (json is null) return new ProcessorSettings();
        try
        {
            var settings = JsonSerializer.Deserialize<ProcessorSettings>(json, Json) ?? throw new JsonException("It holds no settings.");
            settings.FilesOfStoreId ??= settings.StoreId;
            return settings;
        }
        catch (JsonException)
        {
            problem = "The settings file (settings.json) is damaged.";
            return new ProcessorSettings();
        }
    }

    /// <summary>The same settings as the BOInBox lane reads them: its own
    /// folder, and never a delete there.</summary>
    internal ProcessorSettings ForBoInBox()
    {
        var copy = (ProcessorSettings)MemberwiseClone();
        copy.WatchFolder = BoInBoxFolder;
        copy.DeleteFromOutbox = false;
        return copy;
    }

    /// <summary>Two ways of writing one folder (capitals, a last
    /// backslash)?</summary>
    public static bool SameFolder(string a, string b) =>
        string.Equals(a.Trim().TrimEnd('\\'), b.Trim().TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);

    /// <summary>A folder called BOInBox, however it is reached.</summary>
    public static bool IsBoInBox(string folder) =>
        string.Equals(folder.Trim().TrimEnd('\\').Split('\\', '/')[^1], "BOInBox", StringComparison.OrdinalIgnoreCase);

    public static ProcessorSettings Load(DataPaths paths, out string problem) =>
        Parse(AtomicFile.TryReadShared(paths.Settings), out problem);

    public string ToJson() => JsonSerializer.Serialize(this, Json);

    /// <summary>Writes settings.json. A damaged one is kept beside it
    /// (<c>settings.json.damaged</c>), not lost.</summary>
    public void Save(DataPaths paths)
    {
        Directory.CreateDirectory(paths.Root);
        Load(paths, out var problem);
        if (problem.Length > 0) File.Copy(paths.Settings, paths.Settings + ".damaged", overwrite: true);
        AtomicFile.WriteAllText(paths.Settings, ToJson());
    }
}
