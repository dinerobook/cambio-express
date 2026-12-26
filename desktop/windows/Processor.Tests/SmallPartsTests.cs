using DineroBook.Processor;
using Microsoft.Extensions.Logging;
using Xunit;

namespace Processor.Tests;

/// <summary>Small parts of the service, from the review of 2026-12-25.</summary>
public class SmallPartsTests
{
    private sealed class FullLog : ILogger
    {
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter) => throw new AggregateException(new InvalidOperationException("The event log file is full."));
    }

    [Fact]
    public void A_full_Windows_event_log_stops_nothing()
    {
        new SafeLogger(new FullLog()).LogError("Something {Went}", "wrong");
    }

    [Fact]
    public void A_log_with_a_name_says_its_folder_first()
    {
        var log = new ListLogger();
        new SafeLogger(log, "BOInBox").LogInformation("Hello");
        new SafeLogger(log).LogInformation("Hello");
        Assert.Equal(["[BOInBox] Hello", "Hello"], log.Lines.Select(l => l.Message));
    }

    [Fact]
    public void Steady_time_does_not_follow_a_clock_that_is_set()
    {
        var clock = new ManualClock(new DateTimeOffset(2026, 11, 18, 12, 0, 0, TimeSpan.Zero));
        var steady = new SteadyTime(clock);
        var start = steady.Now;
        clock.Set(TimeSpan.FromHours(-3));
        clock.Advance(TimeSpan.FromSeconds(7));
        Assert.Equal(start + TimeSpan.FromSeconds(7), steady.Now);
    }

    [Fact]
    public void Connecting_to_another_store_puts_the_old_ones_files_aside_and_clears_the_lists()
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        foreach (var lane in new[] { paths, paths.ForBoInBox() })
        {
            Directory.CreateDirectory(lane.Inbox);
            File.WriteAllText(Path.Combine(lane.Inbox, "A.xml"), "old store");
            File.WriteAllText(lane.SentLedger, "x");
        }

        var aside = OtherStore.SetAside(paths, 7, new DateTimeOffset(2026, 12, 25, 10, 0, 0, TimeSpan.Zero));

        Assert.Equal(2, aside.Files);
        Assert.Empty(Directory.GetFiles(paths.Inbox));
        Assert.Empty(Directory.GetFiles(paths.ForBoInBox().Inbox));
        Assert.Empty(StateCache.Files(paths));
        Assert.Equal("old store", File.ReadAllText(Path.Combine(aside.Folder, "BOOutBox", "A.xml")));
        Assert.Equal("old store", File.ReadAllText(Path.Combine(aside.Folder, "BOInBox", "A.xml")));
        Assert.EndsWith("7-20261225-100000", aside.Folder);
    }

    /// <summary>The same store again (a new key) keeps everything, and so
    /// does a computer connected for the first time.</summary>
    [Fact]
    public void Only_another_store_counts_as_another_store()
    {
        Assert.False(OtherStore.Is(new ProcessorSettings(), 7));
        // Written by the version before this one: no FilesOfStoreId.
        var older = ProcessorSettings.Parse("{\"storeId\": 7}", out _);
        Assert.False(OtherStore.Is(older, 7));
        Assert.True(OtherStore.Is(older, 8));
        // The key was deleted: the files still belong to store 7.
        older.StoreId = null;
        Assert.True(OtherStore.Is(ProcessorSettings.Parse(older.ToJson(), out _), 8));
    }

    [Fact]
    public async Task A_program_file_still_held_is_replaced_once_it_is_let_go()
    {
        using var dir = new TempDir();
        File.WriteAllText(dir.File("new"), "new");
        File.WriteAllText(dir.File("old"), "old");
        var held = new FileStream(dir.File("old"), FileMode.Open, FileAccess.Read, FileShare.Read);
        Assert.ThrowsAny<IOException>(() => FileCopy.Over(dir.File("new"), dir.File("old"), TimeSpan.FromMilliseconds(300)));

        var copying = Task.Run(() => FileCopy.Over(dir.File("new"), dir.File("old")));
        await Task.Delay(400);
        held.Dispose();
        await copying;

        Assert.Equal("new", File.ReadAllText(dir.File("old")));
    }

    [Fact]
    public void A_sent_file_is_remembered_even_when_the_list_cannot_be_written()
    {
        using var dir = new TempDir();
        var path = dir.File("sent.txt");
        var ledger = FileLedger.Open(path, TimeZoneInfo.Utc);
        using (new FileStream(path, FileMode.OpenOrCreate, FileAccess.Read, FileShare.None))
        {
            Assert.ThrowsAny<IOException>(() => ledger.Add("A.xml", DateTimeOffset.UtcNow, "staged"));
        }
        Assert.True(ledger.Contains("A.xml"));
    }

    [Fact]
    public void Sent_today_is_nothing_when_the_last_file_went_another_day()
    {
        var status = new ProcessorStatus { TodayDate = "2026-12-24", TodayCount = 40 };
        Assert.Equal(40, status.SentOn(new DateOnly(2026, 12, 24)));
        Assert.Equal(0, status.SentOn(new DateOnly(2026, 12, 25)));
    }

    [Fact]
    public void A_service_that_does_not_know_BOInBox_is_told_from_one_just_starting()
    {
        var now = new DateTimeOffset(2026, 12, 25, 12, 0, 0, TimeSpan.Zero);
        var old = new ProcessorStatus { StartedAt = now.AddHours(-1) };
        var starting = new ProcessorStatus { StartedAt = now.AddSeconds(-5) };
        Assert.True(ProcessorStatus.TooOldForBoInBox(old, null, now));
        Assert.False(ProcessorStatus.TooOldForBoInBox(starting, null, now));
        Assert.False(ProcessorStatus.TooOldForBoInBox(old, new ProcessorStatus(), now));
        Assert.False(ProcessorStatus.TooOldForBoInBox(null, null, now));
    }

    /// <summary>With the defaults a damaged file would turn Send on by itself.</summary>
    [Fact]
    public void A_damaged_settings_file_changes_nothing_the_store_chose()
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        new ProcessorSettings { SendToDineroBook = false, WatchFolder = @"\\a\b\BOOutBox" }.Save(paths);
        var clock = new ManualClock(DateTimeOffset.UtcNow);
        var source = new FileConfigSource(paths, clock);
        Assert.False(source.Current(out _).Settings.SendToDineroBook);

        File.WriteAllText(paths.Settings, "");
        clock.Advance(TimeSpan.FromMinutes(5));
        var after = source.Current(out _);
        Assert.False(after.Settings.SendToDineroBook);
        Assert.Equal(@"\\a\b\BOOutBox", after.Settings.WatchFolder);

        // A service that starts with it does nothing until someone looks.
        var fresh = new FileConfigSource(paths, clock).Current(out _);
        Assert.Equal(ProcessorState.SettingsInvalid, fresh.State);
        Assert.Contains("Save settings", fresh.Problem);

        // Saving keeps the damaged one beside it.
        new ProcessorSettings().Save(paths);
        Assert.True(File.Exists(paths.Settings + ".damaged"));
        ProcessorSettings.Load(paths, out var problem);
        Assert.Equal("", problem);
    }

    [Theory]
    [InlineData(@"\\10.5.48.2\XMLGateway\BOInBox", true)]
    [InlineData(@"\\10.5.48.2\XMLGateway\boinbox\ ", true)]
    [InlineData(@"\\10.5.48.2\XMLGateway\BOOutBox", false)]
    [InlineData("", false)]
    public void BOInBox_is_known_by_its_name(string folder, bool expected)
    {
        Assert.Equal(expected, ProcessorSettings.IsBoInBox(folder));
        Assert.Equal(!expected, new ProcessorSettings { WatchFolder = folder, DeleteFromOutbox = true }.DeletesOriginals);
    }

    [Fact]
    public void One_old_log_that_is_held_open_does_not_keep_the_others()
    {
        var now = DateTimeOffset.Now;
        foreach (var held in new[] { 40, 42 }) // first or last in the folder
        {
            using var dir = new TempDir();
            string Old(int days) => dir.File(RollingFileLoggerProvider.FileNameFor("processor", DateOnly.FromDateTime(now.LocalDateTime).AddDays(-days)));
            foreach (var d in new[] { 40, 41, 42 }) File.WriteAllText(Old(d), "x");
            using var open = new FileStream(Old(held), FileMode.Open, FileAccess.Read, FileShare.None);
            using (var provider = new RollingFileLoggerProvider(dir.Path)) provider.CreateLogger("t").LogInformation("x");

            Assert.Equal([Old(held)], new[] { 40, 41, 42 }.Select(Old).Where(File.Exists));
        }
    }
}
