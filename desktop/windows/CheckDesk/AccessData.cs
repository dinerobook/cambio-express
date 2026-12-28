using System.Data;
using System.Data.OleDb;
using DineroBook.CheckDesk.OldProgram;

namespace DineroBook.CheckDesk;

/// <summary>Our copy of the old program's Access database, read through
/// Microsoft's Jet engine, which comes with Windows (32-bit only, as
/// this program is), or through Office's ACE when that is what opens
/// it. A file with a password is left alone.</summary>
internal sealed class AccessData : IOldData
{
    private static readonly string[] Engines =
        ["Microsoft.Jet.OLEDB.4.0", "Microsoft.ACE.OLEDB.16.0", "Microsoft.ACE.OLEDB.12.0"];

    /// <summary>OLE DB's "authentication failed": Jet's "Not a valid
    /// password", whatever language Windows is in.</summary>
    private const int WrongPassword = unchecked((int)0x80040E4D);

    private readonly OleDbConnection _connection;

    public AccessData(string file)
    {
        _connection = Open(file);
        try
        {
            Tables = ReadTables();
            Links = ReadLinks();
        }
        catch
        {
            _connection.Dispose();
            throw;
        }
    }

    public IReadOnlyList<OldTable> Tables { get; }

    public IReadOnlyList<OldLink> Links { get; }

    public IEnumerable<IReadOnlyList<object?>> Rows(OldTable table)
    {
        var columns = string.Join(", ", table.Columns.Select(c => $"[{c.Name}]"));
        using var command = new OleDbCommand($"SELECT {columns} FROM [{table.Name}]", _connection);
        // One value at a time, so a picture is never read whole.
        using var reader = command.ExecuteReader(CommandBehavior.SequentialAccess);
        while (reader.Read())
        {
            var row = new object?[table.Columns.Count];
            for (var i = 0; i < row.Length; i++)
            {
                if (reader.IsDBNull(i)) continue;
                row[i] = reader.GetFieldType(i) == typeof(byte[]) ? Head(reader, i) : reader.GetValue(i);
            }
            yield return row;
        }
    }

    public void Dispose() => _connection.Dispose();

    private static byte[] Head(OleDbDataReader reader, int column)
    {
        var head = new byte[FileKind.HeadBytes];
        return head[..(int)reader.GetBytes(column, 0, head, 0, head.Length)];
    }

    private static OleDbConnection Open(string file)
    {
        var problems = new List<string>();
        foreach (var engine in Engines)
        {
            // No pooling: the copy is deleted right after.
            var connection = new OleDbConnection(
                $"Provider={engine};Data Source=\"{file}\";Mode=Read;OLE DB Services=-4");
            try
            {
                connection.Open();
                return connection;
            }
            catch (OleDbException e) when (e.ErrorCode == WrongPassword)
            {
                connection.Dispose();
                throw new OldDataException(
                    "The old program locks its database with a password, so we stopped here. Tell us: we need another way.");
            }
            catch (Exception e) when (e is OleDbException or InvalidOperationException)
            {
                connection.Dispose();
                problems.Add($"{engine}: {e.Message} (0x{e.HResult:X8})");
            }
        }
        throw new OldDataException($"Windows could not open the database.\n\n{string.Join("\n", problems)}");
    }

    private List<OldTable> ReadTables()
    {
        var columns = Schema(OleDbSchemaGuid.Columns)
            .OrderBy(r => Convert.ToInt32(r["ORDINAL_POSITION"]))
            .ToLookup(r => (string)r["TABLE_NAME"], r => new OldColumn(
                (string)r["COLUMN_NAME"], ((OleDbType)Convert.ToInt32(r["DATA_TYPE"])).ToString()));
        var keys = Schema(OleDbSchemaGuid.Primary_Keys)
            .OrderBy(r => Convert.ToInt32(r["ORDINAL"]))
            .ToLookup(r => (string)r["TABLE_NAME"], r => (string)r["COLUMN_NAME"]);
        return Schema(OleDbSchemaGuid.Tables)
            .Where(r => r["TABLE_TYPE"] is "TABLE" or "LINK" or "PASS-THROUGH")
            .Select(r => (Name: (string)r["TABLE_NAME"], Elsewhere: r["TABLE_TYPE"] is not "TABLE"))
            .OrderBy(t => t.Name, StringComparer.OrdinalIgnoreCase)
            .Select(t => new OldTable(t.Name, [.. columns[t.Name]], [.. keys[t.Name]], t.Elsewhere))
            .ToList();
    }

    private List<OldLink> ReadLinks() =>
        Schema(OleDbSchemaGuid.Foreign_Keys)
            .Where(r => !((string)r["PK_TABLE_NAME"]).StartsWith("MSys", StringComparison.OrdinalIgnoreCase))
            .Select(r => new OldLink(
                (string)r["FK_TABLE_NAME"], (string)r["FK_COLUMN_NAME"],
                (string)r["PK_TABLE_NAME"], (string)r["PK_COLUMN_NAME"]))
            .ToList();

    private List<DataRow> Schema(Guid what)
    {
        using var table = _connection.GetOleDbSchemaTable(what, null);
        return table is null ? [] : [.. table.Rows.Cast<DataRow>()];
    }
}
