using DineroBook.CheckDesk.OldProgram;
using Xunit;

namespace CheckDesk.Tests;

/// <summary>The look at the old program's data: right about the layout,
/// and never a value of a real person in it.</summary>
public sealed class OldProgramTests : IDisposable
{
    private static readonly byte[] AccessStart = [0, 1, 0, 0, .. "Standard Jet DB\0"u8, 1, 0, 0, 0];

    private readonly string _root = Directory.CreateTempSubdirectory("oldprogram").FullName;
    private readonly string _database;
    private readonly string _work;

    public OldProgramTests()
    {
        var program = Directory.CreateDirectory(Path.Combine(_root, "program")).FullName;
        _database = Path.Combine(program, "check.mdb");
        _work = Path.Combine(_root, "work");
        File.WriteAllBytes(_database, AccessStart);
    }

    public void Dispose() => Directory.Delete(_root, recursive: true);

    private sealed class FakeData(params (OldTable Table, object?[][] Rows)[] tables) : IOldData
    {
        public IReadOnlyList<OldTable> Tables => tables.Select(t => t.Table).ToList();
        public IReadOnlyList<OldLink> Links { get; init; } = [];
        public bool Closed { get; private set; }
        public Exception? BreaksAfterRows { get; init; }

        public IEnumerable<IReadOnlyList<object?>> Rows(OldTable table)
        {
            Assert.False(table.Elsewhere, "a table in another file was opened");
            foreach (var row in tables.Single(t => t.Table == table).Rows) yield return row;
            if (BreaksAfterRows is not null) throw BreaksAfterRows;
        }

        public void Dispose() => Closed = true;
    }

    private static readonly OldTable Customers = new(
        "Customer",
        [new("ID", "Integer"), new("FullName", "VarWChar"), new("SSN", "VarWChar"), new("DOB", "Date"),
         new("Fee", "Currency"), new("Photo", "LongVarBinary"), new("Fax", "VarWChar")],
        ["ID"]);

    private static FakeData OneCustomer() => new((Customers,
    [
        [41873, "Marisol Quintanilla", "412-55-9083", new DateTime(1983, 7, 19), 1.75m, new byte[] { 0xFF, 0xD8, 0xFF, 1 }, null],
        [41874, "Ed O'Neil", "k3Jx9QpLm2Zt7RvB", new DateTime(1990, 2, 3), 0m, new byte[] { 0x91, 0x02, 0xAB }, "  "],
    ]))
    { Links = [new("Check", "CustomerID", "Customer", "ID")] };

    private string Report(IOldData data) => LayoutReport.Make(_database, _work, _ => data);

    [Fact]
    public void Tells_the_layout()
    {
        var report = Report(OneCustomer());
        Assert.Contains("[Customer] 2 rows", report);
        Assert.Contains("key: ID", report);
        Assert.Contains("FullName (VarWChar): letters (50%), letters and signs (50%); 9 to 19 long", report);
        Assert.Contains("3 digits - 2 digits - 4 digits", report);
        Assert.Contains("scrambled text, may be encrypted", report);
        Assert.Contains("DOB (Date): date; years 1983 to 1990", report);
        Assert.Contains("JPEG picture (50%), unknown, may be encrypted (50%)", report);
        Assert.Contains("Fax (VarWChar): always blank", report);
        Assert.Contains("Check.CustomerID -> Customer.ID", report);
    }

    [Theory]
    [InlineData("Marisol")]
    [InlineData("Quintanilla")]
    [InlineData("O'Neil")]
    [InlineData("412")]
    [InlineData("9083")]
    [InlineData("k3Jx")]
    [InlineData("41873")]
    [InlineData("1.75")]
    [InlineData("7/19")]
    [InlineData("07-19")]
    public void Never_shows_a_value(string value)
    {
        Assert.DoesNotContain(value, Report(OneCustomer()), StringComparison.OrdinalIgnoreCase);
    }

    [Theory]
    [InlineData("123456789", "9 digits")]
    [InlineData("TX 1234567", "2 letters space 7 digits")]
    [InlineData("(956) 555-0101", "( 3 digits ) space 3 digits - 4 digits")]
    [InlineData("12*4", "2 digits sign 1 digit")]
    [InlineData("1204 Nowhere Street, Laredo", "text with digits")]
    [InlineData("a@b.com", "letters and signs")]
    [InlineData("0F1E2D3C4B5A69788796A5B4C3D2E1F0", "scrambled text, may be encrypted")]
    [InlineData(0, "zero")]
    [InlineData(-12.5, "minus, 2 digits with decimals")]
    [InlineData(1000, "4 digits")]
    [InlineData(true, "yes or no")]
    public void Shapes(object value, string shape)
    {
        Assert.Equal(shape, ColumnShape.ShapeOf(value));
    }

    [Fact]
    public void Codes_are_counted_not_shown()
    {
        var shape = new ColumnShape();
        for (var i = 0; i < 300; i++) shape.Add(i % 3 == 0 ? "NSF" : i % 3 == 1 ? "STOP" : "PAID");
        Assert.Equal("letters; 3 to 4 long; 3 different", shape.Describe());
    }

    [Fact]
    public void Works_on_a_copy_that_is_deleted_and_leaves_the_file_alone()
    {
        var before = File.ReadAllBytes(_database);
        Directory.CreateDirectory(_work);
        File.WriteAllText(Path.Combine(_work, "left behind"), "x");
        var data = OneCustomer();
        string? opened = null;
        var report = LayoutReport.Make(_database, _work, file =>
        {
            opened = file;
            Assert.Equal(before, File.ReadAllBytes(file));
            return data;
        });
        Assert.StartsWith(_work, opened);
        Assert.True(data.Closed);
        Assert.False(Directory.Exists(_work));
        Assert.Contains("copy of the database was deleted", report);
        Assert.Equal(before, File.ReadAllBytes(_database));
        Assert.Equal(["check.mdb"], Directory.GetFileSystemEntries(Path.GetDirectoryName(_database)!).Select(Path.GetFileName));
    }

    [Fact]
    public void The_copy_goes_when_the_database_does_not_open()
    {
        Assert.Throws<OldDataException>(() =>
            LayoutReport.Make(_database, _work, _ => throw new OldDataException("password")));
        Assert.False(Directory.Exists(_work));
    }

    [Fact]
    public void Another_kind_of_file_is_not_copied()
    {
        File.WriteAllText(_database, "Just some notes");
        var e = Assert.Throws<OldDataException>(() => Report(OneCustomer()));
        Assert.Contains("not a Microsoft Access database (it starts like: text)", e.Message);
        Assert.Throws<OldDataException>(() =>
            LayoutReport.Make(Path.Combine(_root, "missing.mdb"), _work, _ => OneCustomer()));
        Assert.False(Directory.Exists(_work));
    }

    [Fact]
    public void A_table_in_another_file_is_named_and_not_opened()
    {
        var report = Report(new FakeData((new OldTable("Archive", [], [], Elsewhere: true), [])));
        Assert.Contains("[Archive] points at another file, not opened", report);
    }

    [Fact]
    public void A_damaged_table_is_told_without_the_errors_words()
    {
        var report = Report(new FakeData((Customers, [[1, "A", null, null, null, null, null]]))
        {
            BreaksAfterRows = new InvalidOperationException("bad row Quintanilla"),
        });
        Assert.Contains("[Customer] 1 rows; stopped by an error (InvalidOperationException", report);
        Assert.DoesNotContain("Quintanilla", report);
    }

    [Fact]
    public void Files_beside_it_are_counted_by_kind_never_named()
    {
        var pictures = Directory.CreateDirectory(Path.Combine(_root, "program", "Quintanilla M")).FullName;
        File.WriteAllBytes(Path.Combine(pictures, "Marisol 412559083.jpg"), [0xFF, 0xD8, 0xFF, 0]);
        File.WriteAllBytes(Path.Combine(pictures, "2.jpg"), [0x91, 0x02, 0xAB]);
        File.WriteAllBytes(Path.Combine(pictures, "id.Quintanilla"), [1]);
        var report = Report(OneCustomer());
        Assert.Contains("jpg: 2 files", report);
        Assert.Contains("JPEG picture 1", report);
        Assert.Contains("unknown, may be encrypted 1", report);
        Assert.Contains("no usual ending: 1 files", report);
        Assert.DoesNotContain("Quintanilla", report);
        Assert.DoesNotContain("Marisol", report);
    }

    [Fact]
    public void Knows_when_the_old_program_is_open()
    {
        Assert.False(CopyOfFile.InUse(_database));
        File.WriteAllText(Path.ChangeExtension(_database, ".ldb"), "");
        Assert.True(CopyOfFile.InUse(_database));
    }

    [Fact]
    public void Stops_when_the_window_is_closed()
    {
        using var stop = new CancellationTokenSource();
        Assert.Throws<OperationCanceledException>(() => LayoutReport.Make(
            _database, _work, _ => OneCustomer(), _ => stop.Cancel(), stop.Token));
        Assert.False(Directory.Exists(_work));
    }
}
