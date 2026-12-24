using DineroBook.CheckDesk;
using Xunit;

namespace CheckDesk.Tests;

/// <summary>What touches the disk: finding MagTek's library, and the log.</summary>
public sealed class FilesTests : IDisposable
{
    private readonly string _root = Directory.CreateTempSubdirectory("checkdesk").FullName;

    public void Dispose() => Directory.Delete(_root, recursive: true);

    private string Library(params string[] folders)
    {
        var folder = Path.Combine([_root, .. folders]);
        Directory.CreateDirectory(folder);
        var file = Path.Combine(folder, ScannerLibrary.FileName);
        File.WriteAllText(file, "");
        return file;
    }

    [Fact]
    public void Finds_the_library_inside_a_MagTek_folder_only()
    {
        var demo = Library("MagTek", "Excella Demo");
        Library("Another program");
        Assert.Equal([demo], ScannerLibrary.Candidates(null, [_root, _root, ""]));
    }

    [Fact]
    public void The_one_in_settings_comes_first()
    {
        var demo = Library("MagTek", "Excella Demo");
        var own = Library("Tools");
        Assert.Equal([own, demo], ScannerLibrary.Candidates(own, [_root]));
    }

    [Fact]
    public void No_MagTek_folder_and_a_relative_setting_give_nothing()
    {
        Assert.Empty(ScannerLibrary.Candidates("MTXMLMCR.dll", [_root, Path.Combine(_root, "missing")]));
    }

    [Fact]
    public void The_log_keeps_one_line_per_entry()
    {
        var log = new AppLog(_root);
        log.Write("start");
        log.Write("two\nlines");
        var lines = File.ReadAllLines(Path.Combine(_root, "app.log"));
        Assert.Equal(2, lines.Length);
        Assert.EndsWith(" start", lines[0]);
        Assert.EndsWith(" two lines", lines[1]);
    }

    [Fact]
    public void A_full_log_starts_over_and_keeps_the_one_before()
    {
        var file = Path.Combine(_root, "app.log");
        File.WriteAllText(file, new string('x', (int)AppLog.MaxBytes + 1));
        new AppLog(_root).Write("fresh");
        Assert.Single(File.ReadAllLines(file));
        Assert.True(File.Exists(Path.Combine(_root, "app.old.log")));
    }

    [Fact]
    public void A_log_that_cannot_be_written_is_quiet()
    {
        new AppLog(Path.Combine(_root, "missing")).Write("nothing happens");
    }
}
