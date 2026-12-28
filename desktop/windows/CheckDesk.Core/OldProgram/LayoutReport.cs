using System.Data.Common;
using System.Globalization;
using System.Text;

namespace DineroBook.CheckDesk.OldProgram;

/// <summary>
/// The look at an old check cashing program's data (Emaginet): which
/// tables and columns it has and what their values look like, so the
/// move to DineroBook can be built without anyone sending us a store's
/// customers. It sends nothing; a person reads the report and decides.
/// </summary>
public static class LayoutReport
{
    public const string Promise =
        "This report shows how the data is laid out. It has no customer's name, number, address, "
        + "date or picture in it. Nothing was sent anywhere and the old program's file was not changed.";

    /// <param name="original">The database the person picked.</param>
    /// <param name="workFolder">Where our copy goes meanwhile.</param>
    /// <param name="open">Opens the copy.</param>
    public static string Make(
        string original, string workFolder, Func<string, IOldData> open,
        Action<string>? progress = null, CancellationToken stop = default)
    {
        byte[] head;
        long size;
        try
        {
            head = FileKind.Head(original);
            size = new FileInfo(original).Length;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new OldDataException($"The file could not be opened. ({e.Message})");
        }
        var kind = FileKind.Of(head);
        if (kind != FileKind.Access)
        {
            throw new OldDataException(
                $"This is not a Microsoft Access database (it starts like: {kind}). "
                + "Pick the old program's database, often check.mdb.");
        }

        var text = new StringBuilder();
        text.AppendLine("Layout of the old check cashing program's data");
        text.AppendLine(Promise);
        text.AppendLine();
        text.AppendLine(CultureInfo.InvariantCulture,
            $"Database: {kind}, {Math.Ceiling(size / 1e6):N0} MB, version byte {(head.Length > 20 ? head[20] : 0)}");

        progress?.Invoke("Copying the file…");
        using var copy = new CopyOfFile(original, workFolder);
        using (var data = open(copy.File))
        {
            var done = 0;
            text.AppendLine(CultureInfo.InvariantCulture, $"Tables: {data.Tables.Count}");
            foreach (var table in data.Tables)
            {
                stop.ThrowIfCancellationRequested();
                progress?.Invoke($"Looking at table {++done} of {data.Tables.Count}…");
                AddTable(text, data, table, stop);
            }
            text.AppendLine().AppendLine("How the tables hang together");
            if (data.Links.Count == 0) text.AppendLine("  (the database does not say)");
            foreach (var link in data.Links)
            {
                text.AppendLine($"  {link.Table}.{link.Column} -> {link.ToTable}.{link.ToColumn}");
            }
        }

        progress?.Invoke("Looking at the files beside it…");
        text.AppendLine().AppendLine("Files in the same folder and below, by kind");
        text.Append(FolderShape.Describe(Path.GetDirectoryName(Path.GetFullPath(original))!, stop));
        copy.Dispose();
        text.AppendLine().AppendLine(copy.Gone
            ? "Our copy of the database was deleted."
            : $"Our copy of the database could not be deleted. Delete this folder: {workFolder}");
        return text.ToString();
    }

    private static void AddTable(StringBuilder text, IOldData data, OldTable table, CancellationToken stop)
    {
        text.AppendLine();
        if (table.Elsewhere)
        {
            text.AppendLine($"[{table.Name}] points at another file, not opened");
            return;
        }
        var shapes = table.Columns.Select(_ => new ColumnShape()).ToList();
        long rows = 0;
        string? problem = null;
        try
        {
            foreach (var row in data.Rows(table))
            {
                stop.ThrowIfCancellationRequested();
                rows++;
                for (var i = 0; i < shapes.Count; i++) shapes[i].Add(row[i]);
            }
        }
        catch (Exception e) when (e is DbException or InvalidOperationException or InvalidCastException)
        {
            // The code, not the words: those can quote a value.
            problem = $"; stopped by an error ({e.GetType().Name} 0x{e.HResult:X8})";
        }
        text.AppendLine(CultureInfo.InvariantCulture, $"[{table.Name}] {rows:N0} rows{problem}");
        if (table.Key.Count > 0) text.AppendLine($"  key: {string.Join(" + ", table.Key)}");
        for (var i = 0; i < shapes.Count; i++)
        {
            var column = table.Columns[i];
            text.AppendLine($"  {column.Name} ({column.Type}): {(rows == 0 ? "no rows" : shapes[i].Describe())}");
        }
    }
}
