using System.Collections.Concurrent;
using System.Text.RegularExpressions;
using DineroBook.Processor;
using Microsoft.Extensions.Logging;
using Xunit;

namespace Processor.Tests;

/// <summary>No screen and no log says where the register's data is read
/// (owner, 2026-12-27).</summary>
public class PlaceNamesTests
{
    private static readonly Regex Names = new("BOOut|BOIn|XMLGateway|Passport folder", RegexOptions.IgnoreCase);

    /// <summary>What an older version wrote, still on the Log page for a week,
    /// and what Windows and .NET say by themselves.</summary>
    [Theory]
    [InlineData(@"ERROR [BOInBox] Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOInBox: Access to the path is denied. [Windows 5]",
        "ERROR [Back office] Cannot open the register: Access to the path is denied. [Windows 5]")]
    [InlineData(@"INFO  [BOOutBox] Settings: folder \\10.5.48.2\XMLGateway\BOOutBox; delete there off; send on to https://dinerobook.com; key saved.",
        "INFO  [Register] Settings: folder (address hidden); delete there off; send on to https://dinerobook.com; key saved.")]
    [InlineData(@"INFO  [BOOutBox] Watching \\BOPC\My Share\BOOutBox: each file is copied to C:\ProgramData\DineroBook\Processor\state\inbox the moment it is complete.",
        @"INFO  [Register] Watching (address hidden): each file is copied to C:\ProgramData\DineroBook\Processor\state\inbox the moment it is complete.")]
    [InlineData(@"Access to the path '\\10.5.48.2\XML Gateway\Out Box\PJR001.XML' is denied. [Windows 5]", "Access to the path (address hidden) is denied. [Windows 5]")]
    [InlineData(@"Could not write C:\ProgramData\DineroBook\Processor\state\boinbox\sent.txt: The disk is full. [Windows 112]",
        "Could not write (address hidden): The disk is full. [Windows 112]")]
    [InlineData(@"Settings saved: BOOutBox D:\Test\XMLGateway\BOOutbox; delete in XMLGateway True, in the temp folder True.",
        "Settings saved: Register (address hidden); delete in the register True, in the temp folder True.")]
    [InlineData(@"started on PC (Windows) as NT AUTHORITY\NetworkService; its files are in C:\ProgramData\DineroBook\Processor.",
        @"started on PC (Windows) as NT AUTHORITY\NetworkService; its files are in C:\ProgramData\DineroBook\Processor.")]
    [InlineData("Could not send PJR001.XML: No such host is known. [Windows 11001 HostNotFound]", "Could not send PJR001.XML: No such host is known. [Windows 11001 HostNotFound]")]
    [InlineData("", "")]
    public void An_address_is_taken_out_and_the_rest_stays(string line, string shown)
    {
        Assert.Equal(shown, PlaceNames.Hide(line));
        Assert.Equal(shown, PlaceNames.Hide(PlaceNames.Hide(line)));
    }

    [Fact]
    public void Every_line_of_a_log_keeps_its_place()
    {
        const string log = "1 INFO [BOOutBox] Up to date.\r\n2 WARN [BOInBox] \\\\a\\b\\BOInBox stopped\r\n3 INFO end\r\n";
        Assert.Equal("1 INFO [Register] Up to date.\r\n2 WARN [Back office] (address hidden) stopped\r\n3 INFO end\r\n", PlaceNames.Hide(log));
    }

    [Theory]
    [InlineData(@"\\10.5.48.2\XMLGateway\BOOutBox", "its usual address")]
    [InlineData(@"\\10.5.48.2\xmlgateway\boinbox\", "its usual address")]
    [InlineData("", "its usual address")]
    [InlineData(@"\\BOPC\Out", "an address set on this computer")]
    public void Only_whether_it_is_the_usual_one_is_said(string path, string said) => Assert.Equal(said, PlaceNames.At(path));

    /// <summary>Owner, 2026-12-28: he picked a folder, chose "Use this
    /// address", opened Change address again, and the path was not there.</summary>
    [Theory]
    [InlineData(@"D:\Files", true, @"D:\Files")] // chosen just now
    [InlineData(@"D:\Files", false, @"D:\Files")] // chosen and saved another day
    [InlineData(@"\\10.5.48.2\XMLGateway\BOOutBox", true, @"\\10.5.48.2\XMLGateway\BOOutBox")] // the usual one, but chosen by hand
    [InlineData(@"\\10.5.48.2\XMLGateway\BOOutBox", false, "")] // nobody chose it: not written anywhere
    [InlineData(@"\\10.5.48.2\xmlgateway\boOutBox\", false, "")]
    [InlineData("", false, "")]
    public void Change_address_shows_what_a_person_chose_and_not_the_one_the_program_came_with(string path, bool chosen, string shown) =>
        Assert.Equal(shown, PlaceNames.ToShow(path, ProcessorSettings.DefaultWatchFolder, chosen));

    /// <summary>The log file is the last gate: whoever writes to it.</summary>
    [Fact]
    public void The_log_file_never_holds_an_address()
    {
        using var dir = new TempDir();
        using (var provider = new RollingFileLoggerProvider(dir.Path))
        {
            provider.CreateLogger("x").LogError(new IOException(@"The path '\\10.5.48.2\XMLGateway\BOOutBox' is gone."), "At {Where}", @"\\10.5.48.2\XMLGateway\BOInBox");
        }
        var text = File.ReadAllText(Assert.Single(Directory.GetFiles(dir.Path)));
        Assert.DoesNotMatch(Names, text);
        Assert.DoesNotContain("10.5.48.2", text);
        Assert.Contains("ERROR At (address hidden) | IOException", text);
    }

    /// <summary>The Windows Event Log writes an exception out in its own words:
    /// it is given the finished line and never the exception.</summary>
    [Fact]
    public void No_log_is_given_an_exception_with_an_address()
    {
        var log = new QueueLogger();
        new SafeLogger(log, PlaceNames.Register).LogError(new InvalidOperationException(@"Nobody expected '\\10.5.48.2\XMLGateway\BOOutBox'."), "Unexpected error {Where}", @"\\10.5.48.2\XMLGateway\BOInBox");
        var line = Assert.Single(log.Lines);
        Assert.StartsWith("[Register] Unexpected error (address hidden) | InvalidOperationException: Nobody expected (address hidden)", line);
        Assert.DoesNotContain("10.5.48.2", line);
    }

    /// <summary>Both lanes through a day: files, a missing folder, a refused
    /// delete. Where they read is an address nobody could guess, so it is found
    /// wherever it slips out, before any hiding of the known names.</summary>
    [Fact]
    public async Task What_the_service_says_never_carries_its_address()
    {
        using var data = new TempDir();
        using var register = new TempDir();
        var gone = Path.Combine(register.Path, "nobody-knows");
        var paths = new DataPaths(data.Path, isCustom: true);
        var config = new EngineConfig(new ProcessorSettings
        {
            WatchFolder = register.Path, BoInBoxFolder = gone, ReadBoInBox = true, DeleteFromOutbox = true, PollSeconds = 1, StoreName = "Main St",
        }, new Uri("https://dinerobook.com"), EngineTests.Key, "", "");
        var log = new QueueLogger();
        File.WriteAllText(Path.Combine(register.Path, "PJR001.XML"), "<x/>");
        var kept = Path.Combine(register.Path, "PJR002.XML");
        File.WriteAllText(kept, "<x/>");
        File.SetAttributes(kept, FileAttributes.ReadOnly); // its delete is refused
        using var stop = new CancellationTokenSource();
        using var one = Lane(PlaceNames.Register, paths, () => new FixedSource(config));
        using var two = Lane(PlaceNames.BackOffice, paths.ForBoInBox(), () => new BoInBoxConfigSource(new FixedSource(config)));
        var running = Task.WhenAll(one.RunAsync(stop.Token), two.RunAsync(stop.Token));
        try
        {
            var until = DateTime.UtcNow.AddSeconds(20);
            while (DateTime.UtcNow < until && !(Said("Could not delete PJR002.XML") && Said("[Back office] Cannot read the register"))) await Task.Delay(50);
        }
        finally
        {
            stop.Cancel();
            await running.WaitAsync(TimeSpan.FromSeconds(20));
            File.SetAttributes(kept, FileAttributes.Normal);
        }
        Assert.True(Said("Could not delete PJR002.XML"), string.Join("\n", log.Lines));
        Assert.True(Said("[Back office] Cannot read the register"), string.Join("\n", log.Lines));
        Assert.True(Said("[Register] Settings: read at an address set on this computer"), string.Join("\n", log.Lines));
        Assert.All(log.Lines, l => Assert.DoesNotContain(register.Path, l, StringComparison.OrdinalIgnoreCase));
        Assert.All(log.Lines, l => Assert.DoesNotMatch(Names, l));

        bool Said(string what) => log.Lines.Any(l => l.Contains(what, StringComparison.Ordinal));

        FolderLane Lane(string name, DataPaths files, Func<IConfigSource> source) => new(name, files, source, () => new PassportFolder(),
            (_, _) => new Accepts(), TimeProvider.System, log, "0.0.0", watcherFor: f => OutboxWatcher.Start(f));
    }

    /// <summary>Our own words, in all three programs: a name in a sentence is
    /// caught here, before anybody sees it.</summary>
    [Fact]
    public void No_sentence_in_the_code_names_a_folder_of_the_register()
    {
        var root = FaultTests.SourceRoot();
        var literal = new Regex("\"(?:[^\"\\\\]|\\\\.)*(?:BOOut|BOIn|XMLGateway|Passport)(?:[^\"\\\\]|\\\\.)*\"", RegexOptions.IgnoreCase);
        var found = new[] { "Processor", "Processor.Core", "Manager" }
            .SelectMany(p => Directory.EnumerateFiles(Path.Combine(root, p), "*.cs", SearchOption.AllDirectories))
            .Where(f => !f.Contains($"{Path.DirectorySeparatorChar}obj{Path.DirectorySeparatorChar}") && Path.GetFileName(f) != "PlaceNames.cs")
            // A variable's name inside a sentence is not read by anybody.
            .SelectMany(f => File.ReadLines(f).Select(l => (File: Path.GetFileName(f), Line: Regex.Replace(l.Trim(), @"\{[^{}]*\}", "{}"))))
            .Where(x => !x.Line.StartsWith("//") && literal.IsMatch(x.Line))
            .Select(x => $"{x.File}: {x.Line}")
            // The addresses themselves, the name one is known by, our own
            // folder on disk, and the server's address for the uploads.
            .Where(x => !x.Contains("const string Default") && !x.Contains("Split('\\\\', '/')[^1]")
                        && !x.StartsWith("DataPaths.cs") && !x.Contains("UploadPath"))
            .ToList();
        Assert.Empty(found);
    }

    private sealed class QueueLogger : ILogger
    {
        public ConcurrentQueue<string> Lines { get; } = new();
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Lines.Enqueue(formatter(state, exception) + (exception is null ? "" : " " + exception));
    }

    private sealed class FixedSource(EngineConfig config) : IConfigSource
    {
        private bool _read;

        public EngineConfig Current(out bool changed)
        {
            changed = !_read;
            _read = true;
            return config;
        }
    }

    private sealed class Accepts : IAgentUploader
    {
        public Task<UploadResult> UploadAsync(string fileName, byte[] content, CancellationToken ct) => Task.FromResult(FakeServer.Ok());
    }
}
