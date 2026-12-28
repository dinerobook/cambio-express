using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Text;

namespace DineroBook.Processor;

/// <summary>The Manager's "Check" button: does the folder exist, can it be
/// listed, and can a file in it be opened for reading? Reads only, and gives
/// up after <see cref="Timeout"/> instead of hanging on a share that went
/// away.</summary>
public static class FolderCheck
{
    public static readonly TimeSpan Timeout = TimeSpan.FromSeconds(10);

    /// <summary>How long Browse may wait for an address.</summary>
    public static readonly TimeSpan BrowseTimeout = TimeSpan.FromSeconds(5);

    public sealed record Result(bool Ok, string Message, int Files);

    /// <summary>Where Browse opens, so that the person sees what was chosen
    /// before (owner, 2026-12-28): at the address in the box, else at the one
    /// in use. "" when neither can be opened within <see cref="BrowseTimeout"/>:
    /// Windows' own window would hang on it.</summary>
    public static string BrowseStart(string typed, string inUse) =>
        BrowseStart(typed, inUse, BrowseTimeout, Directory.Exists);

    /// <param name="exists">Is the folder there? May take as long as Windows likes.</param>
    internal static string BrowseStart(string typed, string inUse, TimeSpan timeout, Func<string, bool> exists)
    {
        var clock = Stopwatch.StartNew();
        // Both asked at once, so that two dead addresses take no longer than one.
        var asked = new[] { typed, inUse }.Select(Bare).Where(Path.IsPathFullyQualified)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .Select(folder => (folder, there: Task.Run(() => exists(folder)))).ToList();
        foreach (var (folder, there) in asked)
        {
            var left = timeout - clock.Elapsed;
            if (there.Wait(left > TimeSpan.Zero ? left : TimeSpan.Zero) && there.Result) return folder;
        }
        return "";
    }

    /// <summary>Without a last "\": Windows' window would open inside the
    /// folder and name none. A whole drive keeps its own ("C:\").</summary>
    private static string Bare(string address)
    {
        var folder = address.Trim().TrimEnd('\\', '/');
        return folder.EndsWith(':') ? folder + "\\" : folder;
    }

    /// <param name="place"><see cref="PlaceNames.Register"/> or <see cref="PlaceNames.BackOffice"/>.</param>
    public static Result Check(string? folder, TimeSpan? timeout = null, string place = PlaceNames.Register)
    {
        var path = (folder ?? "").Trim();
        if (path.Length == 0) return new Result(false, "There is no address yet: choose Change address.", 0);
        if (!Path.IsPathFullyQualified(path))
        {
            return new Result(false, @"Use the full network address, like \\computer\folder.", 0);
        }
        try
        {
            return PassportFolder.Wait(Task.Run(() => CheckNow(path, place)), timeout ?? Timeout, "The register");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            return new Result(false, Advice.Under($"Cannot read {PlaceNames.InWords(place)}: {PlaceNames.Hide(Faults.Describe(ex, path))}"), 0);
        }
    }

    private static Result CheckNow(string path, string place)
    {
        var canBeRead = $"The {PlaceNames.InWords(place)[4..]} can be read";
        // No Directory.Exists first: it answers "no" to a wrong name, a
        // computer that is off and a refused sign-in alike.
        var listed = PassportFolder.ListNow(path).Where(f => FileNames.Sendable(f.Name)).ToList();
        if (listed.Count == 0) return new Result(true, canBeRead + ", but there is nothing yet.", 0);
        var newest = listed.MaxBy(f => f.LastWriteUtc)!;
        using (var fs = PassportFolder.OpenForRead(newest.FullPath))
        {
            _ = fs.ReadByte();
        }
        return new Result(true, string.Format(CultureInfo.CurrentCulture,
            canBeRead + ". The newest data is from {0:g}.", newest.LastWriteUtc.ToLocalTime()), listed.Count);
    }
}

/// <summary>What a drive letter is on this computer.</summary>
public interface IDriveMap
{
    /// <summary>True when the drive ("Z:") is a mapped network drive.</summary>
    bool IsNetworkDrive(string drive);

    /// <summary>The share a mapped drive points at ("\\server\share"), or
    /// null when Windows cannot say.</summary>
    string? ShareOf(string drive);
}

/// <summary>
/// The folder as the service must see it. A mapped drive letter (Z:) only
/// exists in the signed-in person's own Windows session; the service runs
/// in its own session under NetworkService and never sees it. So a mapped
/// drive is saved as the share it points at: <c>Z:\BOOutBox</c> becomes
/// <c>\\10.5.48.2\XMLGateway\BOOutBox</c> (the owner's LdPosService does the
/// same, its review point 18).
/// </summary>
public static class ServiceFolder
{
    public sealed record Result(string Path, string Note, string Problem)
    {
        public bool Ok => Problem.Length == 0;
    }

    public static bool IsShare(string path) => path.StartsWith(@"\\", StringComparison.Ordinal);

    public static Result Resolve(string? input, IDriveMap drives)
    {
        var path = (input ?? "").Trim();
        if (path.Length < 2 || IsShare(path) || path[1] != ':' || !char.IsAsciiLetter(path[0]))
        {
            return new Result(path, "", "");
        }
        var drive = char.ToUpperInvariant(path[0]) + ":";
        if (!drives.IsNetworkDrive(drive))
        {
            return new Result(path, "This address is on this computer. The register is normally read over the network.", "");
        }
        var share = drives.ShareOf(drive);
        if (share is null || !IsShare(share))
        {
            return new Result(path, "",
                $@"{drive} is a network drive, and the service cannot use a drive letter. Choose the network address instead, like \\computer\folder.");
        }
        var rest = path[2..].TrimStart('\\');
        var unc = rest.Length > 0 ? share.TrimEnd('\\') + @"\" + rest : share.TrimEnd('\\');
        return new Result(unc, $"{drive} is a network drive; the service uses its network address.", "");
    }
}

/// <summary>Windows' own answer: <see cref="DriveInfo"/> for the drive type,
/// WNetGetConnection (mpr.dll) for the share behind a mapped letter.</summary>
[SupportedOSPlatform("windows")]
public sealed class WindowsDriveMap : IDriveMap
{
    public bool IsNetworkDrive(string drive)
    {
        try
        {
            return new DriveInfo(drive).DriveType == DriveType.Network;
        }
        catch (ArgumentException)
        {
            return false;
        }
    }

    public string? ShareOf(string drive)
    {
        var length = 512;
        var buffer = new StringBuilder(length);
        var error = WNetGetConnection(drive, buffer, ref length);
        if (error == ErrorMoreData)
        {
            buffer = new StringBuilder(length);
            error = WNetGetConnection(drive, buffer, ref length);
        }
        // A remembered connection that is not connected right now still
        // names its share.
        return error is 0 or ErrorConnectionUnavailable && buffer.Length > 0 ? buffer.ToString() : null;
    }

    private const int ErrorMoreData = 234;
    private const int ErrorConnectionUnavailable = 1201;

    [DllImport("mpr.dll", EntryPoint = "WNetGetConnectionW", CharSet = CharSet.Unicode)]
    private static extern int WNetGetConnection(string localName, StringBuilder remoteName, ref int length);
}
