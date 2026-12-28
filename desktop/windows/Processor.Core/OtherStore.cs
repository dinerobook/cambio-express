using System.Globalization;

namespace DineroBook.Processor;

/// <summary>
/// This computer is being connected to another store than before. What it
/// still held belongs to the old one: its waiting files must not go to the
/// new store's books, and its lists would keep the new store's files of the
/// same name from ever going. So, with the service stopped and before the new
/// key is saved, the lists are cleared and the temp folder's files are moved
/// to <c>state\other-store\{store}-{time}\</c>. Nothing is deleted but the
/// lists.
/// </summary>
public static class OtherStore
{
    public sealed record Aside(int Files, string Folder);

    /// <summary>Whether this computer's files belong to another store than
    /// <paramref name="now"/>.</summary>
    public static bool Is(ProcessorSettings before, int now) => before.FilesOfStoreId is { } was && was != now;

    public static Aside SetAside(DataPaths paths, int oldStoreId, DateTimeOffset at)
    {
        var folder = Path.Combine(paths.State, "other-store",
            oldStoreId.ToString(CultureInfo.InvariantCulture) + "-" + at.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture));
        var files = 0;
        foreach (var (lane, name) in new[] { (paths, PlaceNames.Register), (paths.ForBoInBox(), PlaceNames.BackOffice) })
        {
            if (!Directory.Exists(lane.Inbox)) continue;
            var here = Directory.EnumerateFiles(lane.Inbox).ToList();
            foreach (var file in here)
            {
                var into = Path.Combine(folder, name);
                Directory.CreateDirectory(into);
                File.Move(file, Path.Combine(into, Path.GetFileName(file)));
            }
            files += here.Count;
        }
        StateCache.Clear(paths);
        return new Aside(files, folder);
    }
}
