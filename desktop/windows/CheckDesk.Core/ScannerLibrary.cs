namespace DineroBook.CheckDesk;

/// <summary>
/// Where MagTek's scanner library is on this computer. MagTek's
/// installer (and other check programs) keep it in their own folder,
/// where Windows does not look for another program's libraries.
/// </summary>
public static class ScannerLibrary
{
    public const string FileName = "MTXMLMCR.dll";

    /// <summary>The files to try, in order: the one named in
    /// settings.json, then any in a MagTek folder under
    /// <paramref name="programFolders"/>.</summary>
    public static IReadOnlyList<string> Candidates(string? configured, IEnumerable<string> programFolders)
    {
        var found = new List<string>();
        if (!string.IsNullOrWhiteSpace(configured) && Path.IsPathFullyQualified(configured))
        {
            found.Add(configured);
        }
        foreach (var folder in programFolders.Where(f => !string.IsNullOrEmpty(f)).Distinct())
        {
            var magtek = Path.Combine(folder, "MagTek");
            if (!Directory.Exists(magtek)) continue;
            found.AddRange(Directory.EnumerateFiles(magtek, FileName, new EnumerationOptions
            {
                RecurseSubdirectories = true,
                IgnoreInaccessible = true,
                MatchCasing = MatchCasing.CaseInsensitive,
            }).Order(StringComparer.OrdinalIgnoreCase));
        }
        return found.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    }
}
