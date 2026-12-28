using DineroBook.Processor;
using Microsoft.Extensions.Logging;
using Xunit;

namespace Processor.Tests;

/// <summary>A watcher the test feeds by hand.</summary>
internal sealed class FakeWatcher : IOutboxWatcher
{
    public readonly List<string> Names = new();
    public bool Alive { get; set; } = true;
    public string Failure { get; set; } = "";
    public Task Noticed => Task.CompletedTask;

    public IReadOnlyList<string> TakeNames()
    {
        var list = Names.ToList();
        Names.Clear();
        return list;
    }

    public void Dispose() => Alive = false;
}

/// <summary>
/// <see cref="OutboxCollector"/>: each Passport file is copied to this
/// computer's inbox the moment nobody is writing it, never twice, and its
/// original is deleted only when "Delete files from the register" is on.
/// Real folders on disk (the share is a temp folder here).
/// </summary>
public class CollectorTests
{
    private const string D = "2026-11-17";

    private sealed class Rig : IDisposable
    {
        public readonly TempDir Share = new();
        public readonly TempDir Data = new();
        public readonly ManualClock Clock = new(new DateTimeOffset(2026, 11, 18, 12, 0, 0, TimeSpan.Zero));
        public readonly ListLogger Log = new();
        public readonly FixedConfig Config;
        public readonly DataPaths Paths;
        public FakeWatcher? Watcher;
        public int WatchersMade;
        public bool WatcherFails;
        private readonly bool _watch;
        public int Copied;
        public OutboxCollector Collector;

        private readonly bool _othersMayWrite;
        public Action? OnCopied;

        public Rig(bool delete = false, bool watch = false, string? folder = null, bool othersMayWrite = false)
        {
            _othersMayWrite = othersMayWrite;
            Paths = new DataPaths(Data.Path, isCustom: true);
            Config = new FixedConfig(Settings(folder ?? Share.Path, delete));
            _watch = watch;
            Collector = New();
        }

        public static EngineConfig Settings(string folder, bool delete) =>
            new(new ProcessorSettings { WatchFolder = folder, DeleteFromOutbox = delete, StoreName = "Main St" },
                new Uri("https://dinerobook.com"), EngineTests.Key, "", "");

        public OutboxCollector New() => new(Paths, Config, new PassportFolder(), Clock, Log,
            watcherFor: _watch ? _ => NewWatcher() : null,
            onCopied: () =>
            {
                Copied++;
                OnCopied?.Invoke();
            }, othersMayWrite: _othersMayWrite);

        private FakeWatcher? NewWatcher()
        {
            WatchersMade++;
            if (WatcherFails) throw new FileNotFoundException("The directory name is invalid.");
            Watcher = new FakeWatcher();
            return Watcher;
        }

        public string CollectedToday =>
            Path.Combine(Paths.CollectedLedgers, Clock.GetUtcNow().ToString("yyyy-MM-dd") + ".txt");

        public string Put(string name, string? xml = null)
        {
            var path = Share.File(name);
            File.WriteAllBytes(path, Naxml.Bytes(xml ?? Naxml.Sale(D)));
            return path;
        }

        public string InInbox(string name) => Path.Combine(Paths.Inbox, name);

        public TimeSpan Pass() => Collector.RunOnce();

        public void Dispose()
        {
            Collector.Dispose();
            foreach (var f in Directory.EnumerateFiles(Share.Path))
            {
                File.SetAttributes(f, FileAttributes.Normal);
            }
            Share.Dispose();
            Data.Dispose();
        }
    }

    [Fact]
    public void A_new_file_is_copied_to_the_inbox_and_the_original_is_left_alone()
    {
        using var rig = new Rig();
        var original = rig.Put("PJR001.xml");

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR001.xml")));
        Assert.Equal(File.ReadAllBytes(original), File.ReadAllBytes(rig.InInbox("PJR001.xml")));
        Assert.True(File.Exists(original), "unticked: Passport's file stays for Modisoft");
        Assert.Equal(1, rig.Copied);
        Assert.Equal(1, rig.Collector.CopiedCount);
        Assert.Equal(0, rig.Collector.Pending);
        // Moved in whole: nothing half-written is left beside the inbox.
        Assert.Empty(Directory.EnumerateFiles(rig.Paths.Incoming));
        // One ledger file per day.
        Assert.Contains("PJR001.xml", File.ReadAllText(rig.CollectedToday));
    }

    [Fact]
    public void The_original_is_deleted_only_when_the_box_is_ticked()
    {
        using var rig = new Rig(delete: true);
        var original = rig.Put("PJR001.xml");

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR001.xml")));
        Assert.False(File.Exists(original));
        Assert.Equal(1, rig.Collector.DeletedCount);
        Assert.Equal("", rig.Collector.Problem);
    }

    [Fact]
    public void A_file_Passport_is_still_writing_waits_until_it_is_closed()
    {
        // The watcher reports a file the moment it is created; a listing
        // may still show it as 0 bytes until Passport closes it.
        using var rig = new Rig(watch: true);
        rig.Pass();
        var path = rig.Share.File("PJR002.xml");
        using (var writer = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.Read))
        {
            var bytes = Naxml.Bytes(Naxml.Sale(D));
            writer.Write(bytes, 0, bytes.Length);
            writer.Flush();
            rig.Watcher!.Names.Add("PJR002.xml");
            rig.Clock.Advance(TimeSpan.FromSeconds(1));

            rig.Pass();

            Assert.False(File.Exists(rig.InInbox("PJR002.xml")), "copied while still being written");
            Assert.Equal(1, rig.Collector.Pending);
        }

        rig.Clock.Advance(OutboxCollector.RetryBusyEvery);
        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR002.xml")));
        Assert.Equal(0, rig.Collector.Pending);
    }

    [Fact]
    public void A_file_is_never_copied_twice_not_even_after_a_restart()
    {
        using var rig = new Rig();
        rig.Put("PJR003.xml");
        rig.Pass();
        // Sent and tidied away; the original is still in BOOutbox.
        File.Delete(rig.InInbox("PJR003.xml"));

        rig.Clock.Advance(TimeSpan.FromMinutes(1));
        rig.Pass();
        Assert.False(File.Exists(rig.InInbox("PJR003.xml")));

        rig.Collector.Dispose();
        rig.Collector = rig.New();
        rig.Pass();
        Assert.False(File.Exists(rig.InInbox("PJR003.xml")));
        Assert.Equal(1, rig.Copied);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void Files_that_came_while_the_service_was_stopped_are_taken_when_it_starts(bool watch)
    {
        // The owner's question, 2026-12-28: stop, start or restart the service,
        // and what already lies in the folder must still go, however old it is.
        using var rig = new Rig(watch: watch);
        rig.Put("PJR010.xml");
        rig.Pass();
        File.Delete(rig.InInbox("PJR010.xml")); // sent
        rig.Collector.Dispose();

        foreach (var name in new[] { "PJR011.xml", "PJR012.xml", "FGM1.xml" }) rig.Put(name);
        File.SetLastWriteTimeUtc(rig.Share.File("PJR012.xml"), rig.Clock.GetUtcNow().UtcDateTime.AddDays(-40));
        rig.Clock.Advance(TimeSpan.FromDays(3));

        rig.Collector = rig.New();
        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR011.xml")));
        Assert.True(File.Exists(rig.InInbox("PJR012.xml")));
        Assert.True(File.Exists(rig.InInbox("FGM1.xml")));
        Assert.False(File.Exists(rig.InInbox("PJR010.xml")), "sent before the stop: not again");
        Assert.Equal(4, rig.Copied);
    }

    [Fact]
    public void Empty_and_hidden_files_are_left()
    {
        using var rig = new Rig();
        File.WriteAllBytes(rig.Share.File("PJR-empty.xml"), Array.Empty<byte>());
        var hidden = rig.Put("PJR-temp.xml");
        File.SetAttributes(hidden, FileAttributes.Hidden);

        rig.Pass();

        Assert.Empty(Directory.EnumerateFiles(rig.Paths.Inbox));
    }

    [Fact]
    public void A_delete_that_fails_is_reported_and_the_copy_still_goes()
    {
        using var rig = new Rig(delete: true);
        var original = rig.Put("PJR004.xml");
        File.SetAttributes(original, FileAttributes.ReadOnly);

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR004.xml")));
        Assert.True(File.Exists(original));
        Assert.StartsWith("Could not delete PJR004.xml from the register", rig.Collector.Problem);
        Assert.Equal(0, rig.Collector.DeletedCount);
    }

    [Fact]
    public void A_folder_that_cannot_be_opened_is_reported()
    {
        using var rig = new Rig(folder: @"C:\definitely\not\here\BOOutBox");

        rig.Pass();

        Assert.StartsWith("Cannot read the register: ", rig.Collector.Problem);
        Assert.DoesNotContain("not\\here", rig.Collector.Problem); // nor where it is (PlaceNames)
    }

    [Fact]
    public void The_watcher_brings_a_file_in_before_the_next_listing()
    {
        using var rig = new Rig(watch: true);
        rig.Pass(); // first listing: nothing yet
        rig.Put("PJR005.xml");
        rig.Watcher!.Names.Add("PJR005.xml");
        rig.Clock.Advance(TimeSpan.FromSeconds(1)); // the next listing is 5 s away

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR005.xml")));
    }

    [Fact]
    public void A_file_taken_by_another_program_first_counts_as_missed()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        rig.Watcher!.Names.Add("PJR006.xml"); // noticed, then gone before the copy

        rig.Pass();

        Assert.Equal(1, rig.Collector.MissedCount);
        Assert.Equal(0, rig.Collector.Pending);
        Assert.Contains("left the register before it could be copied", rig.Log.All);
    }

    /// <summary>The network dropping is not "another program took it":
    /// nothing is lost, and the file comes once the folder is back.</summary>
    [Fact]
    public void A_folder_that_goes_away_never_counts_its_files_as_missed()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        rig.Put("PJR006.xml");
        rig.Watcher!.Names.Add("PJR006.xml");
        for (var i = 0; i < 30; i++) rig.Watcher.Names.Add($"PJR1{i:D2}.xml"); // waiting too
        var away = rig.Share.Path + "-away";
        Directory.Move(rig.Share.Path, away);

        rig.Pass();

        Assert.Equal(0, rig.Collector.MissedCount);
        for (var i = 0; i < 20; i++)
        {
            rig.Clock.Advance(TimeSpan.FromSeconds(5));
            rig.Pass();
        }
        Assert.StartsWith("Cannot read the register", rig.Collector.Problem);
        // One line for the folder, not one for each of the 31 files.
        var line = Assert.Single(rig.Log.Lines, l => l.Level == LogLevel.Error);
        Assert.EndsWith("[Windows 3]", line.Message);

        Directory.Move(away, rig.Share.Path);
        rig.Clock.Advance(TimeSpan.FromSeconds(5));
        rig.Pass();
        Assert.True(File.Exists(rig.InInbox("PJR006.xml")));
        Assert.Equal("", rig.Collector.Problem);
    }

    [Fact]
    public void A_copy_that_keeps_failing_is_shown_and_logged_once()
    {
        using var rig = new Rig();
        rig.Put("PJR008.xml");
        rig.Pass(); // makes the folders
        rig.Put("PJR009.xml");
        Directory.CreateDirectory(Path.Combine(rig.Paths.Incoming, "PJR009.xml")); // in the copy's way

        for (var i = 0; i < 20; i++)
        {
            rig.Clock.Advance(TimeSpan.FromSeconds(5));
            rig.Pass();
        }

        Assert.StartsWith("Could not copy PJR009.xml", rig.Collector.Problem);
        var line = Assert.Single(rig.Log.Lines, l => l.Message.Contains("PJR009.xml"));
        Assert.Contains("[Windows 5]", line.Message);

        Directory.Delete(Path.Combine(rig.Paths.Incoming, "PJR009.xml"));
        rig.Clock.Advance(TimeSpan.FromSeconds(5));
        rig.Pass();
        Assert.Equal("", rig.Collector.Problem);
        Assert.True(File.Exists(rig.InInbox("PJR009.xml")));
    }

    /// <summary>One file answers with a network error while the folder itself
    /// can be listed: it is about the file, said once.</summary>
    [Fact]
    public void A_file_that_alone_cannot_be_reached_is_not_the_folder_being_down()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        // A name the watcher gave whose own folder is not there: Windows 3.
        rig.Watcher!.Names.Add(@"gone\PJR007.xml");
        for (var i = 0; i < 20; i++)
        {
            rig.Clock.Advance(TimeSpan.FromSeconds(5));
            rig.Pass();
        }
        var line = Assert.Single(rig.Log.Lines, l => l.Level == LogLevel.Error);
        Assert.StartsWith("Could not copy", line.Message);
        Assert.Equal(1, rig.WatchersMade);
    }

    [Fact]
    public void Delete_turned_off_in_the_middle_of_a_pass_stops_at_once()
    {
        using var rig = new Rig(delete: true);
        for (var i = 0; i < 5; i++) rig.Put($"PJR01{i}.xml");
        rig.OnCopied = () =>
        {
            if (rig.Copied == 2) rig.Config.Set(Rig.Settings(rig.Share.Path, delete: false));
        };

        rig.Pass();

        Assert.Equal(5, rig.Copied);
        Assert.Equal(1, rig.Collector.DeletedCount);
        Assert.Equal(4, Directory.GetFiles(rig.Share.Path).Length);
    }

    [Fact]
    public void In_a_long_pass_a_file_the_watcher_sees_does_not_wait_for_all_the_rest()
    {
        using var rig = new Rig(watch: true);
        for (var i = 0; i < 30; i++) rig.Put($"OLD{i:D2}.xml");
        rig.OnCopied = () => rig.Clock.Advance(TimeSpan.FromSeconds(1)); // a slow share

        Assert.Equal(TimeSpan.Zero, rig.Pass());
        Assert.InRange(rig.Copied, 1, 3);
        rig.Put("NEW.xml");
        rig.Watcher!.Names.Add("NEW.xml");
        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("NEW.xml")));
        for (var i = 0; i < 40; i++) rig.Pass();
        Assert.Equal(31, rig.Copied);
    }

    [Fact]
    public void Nothing_is_deleted_in_BOInBox_even_when_it_was_typed_in_the_other_box()
    {
        using var dir = new TempDir();
        var boInBox = Directory.CreateDirectory(dir.File("BOInBox")).FullName;
        File.WriteAllText(Path.Combine(boInBox, "ITT1.xml"), "<x/>");
        using var rig = new Rig(delete: true, folder: boInBox + @"\");

        rig.Pass();

        Assert.Equal(1, rig.Copied);
        Assert.True(File.Exists(Path.Combine(boInBox, "ITT1.xml")));
    }

    [Fact]
    public void In_BOInBox_a_program_that_writes_is_not_refused_and_only_the_finished_file_is_kept()
    {
        using var rig = new Rig(othersMayWrite: true);
        var path = rig.Share.File("ITT1.xml");
        using (var writer = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
        {
            writer.Write("<half"u8);
            writer.Flush(flushToDisk: true);
            rig.Pass();
            Assert.Equal(0, rig.Copied);
            writer.Write(" done/>"u8);
        }
        rig.Clock.Advance(OutboxCollector.StillFor);
        rig.Pass(); // it changed: copied afresh, looked at once more
        Assert.Equal(0, rig.Copied);
        rig.Clock.Advance(OutboxCollector.StillFor);
        rig.Pass();

        Assert.Equal("<half done/>", File.ReadAllText(rig.InInbox("ITT1.xml")));
        Assert.Equal(1, rig.Copied);
    }

    [Fact]
    public void In_BOInBox_a_file_the_register_takes_within_the_second_is_not_lost()
    {
        using var rig = new Rig(othersMayWrite: true);
        rig.Put("ITT1.xml", "<x/>");
        rig.Pass();
        File.Delete(rig.Share.File("ITT1.xml"));
        rig.Clock.Advance(OutboxCollector.StillFor);
        rig.Pass();

        Assert.Equal("<x/>", File.ReadAllText(rig.InInbox("ITT1.xml")));
        Assert.Equal(0, rig.Collector.MissedCount);
    }

    [Fact]
    public void The_clock_set_back_does_not_stop_the_listing()
    {
        using var rig = new Rig();
        rig.Pass();
        rig.Clock.Set(TimeSpan.FromHours(-1));
        rig.Put("PJR001.xml");
        rig.Clock.Advance(TimeSpan.FromSeconds(5));
        rig.Pass();

        Assert.Equal(1, rig.Copied);
    }

    [Fact]
    public void Unticking_delete_takes_its_warning_away()
    {
        using var rig = new Rig(delete: true);
        File.SetAttributes(rig.Put("PJR008.xml"), FileAttributes.ReadOnly);
        rig.Pass();
        Assert.StartsWith("Could not delete", rig.Collector.Problem);

        rig.Config.Set(Rig.Settings(rig.Share.Path, delete: false));
        rig.Pass();

        Assert.Equal("", rig.Collector.Problem);
    }

    [Fact]
    public void A_full_disk_does_not_write_a_line_for_every_file()
    {
        using var rig = new Rig();
        rig.Pass(); // makes the folders
        for (var i = 0; i < 50; i++)
        {
            rig.Put($"PJR2{i:D2}.xml");
            Directory.CreateDirectory(Path.Combine(rig.Paths.Incoming, $"PJR2{i:D2}.xml"));
        }
        for (var i = 0; i < 20; i++)
        {
            rig.Clock.Advance(TimeSpan.FromSeconds(5));
            rig.Pass();
        }
        var lines = rig.Log.Lines.Where(l => l.Level == LogLevel.Error).ToList();
        Assert.Equal(OutboxCollector.FailingFilesNamed + 1, lines.Count);
        Assert.EndsWith("they are not listed one by one.", lines[^1].Message);
    }

    [Fact]
    public void A_file_held_open_for_minutes_is_said_once_with_its_code()
    {
        using var rig = new Rig();
        rig.Put("PJR010.xml");
        using (new FileStream(rig.Share.File("PJR010.xml"), FileMode.Open, FileAccess.Write, FileShare.ReadWrite))
        {
            for (var i = 0; i < 60; i++)
            {
                rig.Pass();
                rig.Clock.Advance(TimeSpan.FromSeconds(10));
            }
        }
        var line = Assert.Single(rig.Log.Lines, l => l.Message.Contains("PJR010.xml"));
        Assert.EndsWith("[Windows 32]", line.Message);
        rig.Pass();
        rig.Pass();
        Assert.True(File.Exists(rig.InInbox("PJR010.xml")));
    }

    [Fact]
    public void A_watcher_that_died_is_replaced_and_the_folder_listed_again()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        rig.Watcher!.Failure = "The network name is no longer available. [Windows 64]";
        rig.Watcher.Alive = false;
        rig.Put("PJR007.xml");
        rig.Clock.Advance(TimeSpan.FromSeconds(1));

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR007.xml")), "the listing after the watcher died picks it up");
        Assert.Contains("stopped; making a new one", rig.Log.All);
        Assert.Contains("[Windows 64]", rig.Log.All);
    }

    [Fact]
    public void Nothing_is_collected_until_the_store_is_connected()
    {
        using var rig = new Rig();
        rig.Config.Set(new EngineConfig(new ProcessorSettings { WatchFolder = rig.Share.Path }, null, null,
            ProcessorState.NotSignedIn, "Not connected."));
        rig.Put("PJR008.xml");

        rig.Pass();

        Assert.False(Directory.Exists(rig.Paths.Inbox) && File.Exists(rig.InInbox("PJR008.xml")));
    }

    [Fact]
    public void With_sending_off_files_are_collected_even_without_a_connection()
    {
        using var rig = new Rig();
        rig.Config.Set(new EngineConfig(new ProcessorSettings { WatchFolder = rig.Share.Path, SendToDineroBook = false },
            null, null, ProcessorState.NotSignedIn, "Not connected."));
        rig.Put("PJR012.xml");
        rig.Put("ItemMaintenance0001.xml", "<ItemMaintenance/>"); // BOInBox files too

        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR012.xml")));
        Assert.True(File.Exists(rig.InInbox("ItemMaintenance0001.xml")));
    }

    [Fact]
    public void A_watcher_that_stops_reporting_without_a_word_is_made_again()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        Assert.Equal(1, rig.WatchersMade);
        rig.Put("PJR009.xml"); // the watcher stays silent
        rig.Clock.Advance(TimeSpan.FromSeconds(31));

        rig.Pass();
        Assert.True(File.Exists(rig.InInbox("PJR009.xml")), "the 5-second listing still brings it in");
        Assert.DoesNotContain("did not report", rig.Log.All); // it has 2 seconds to report it

        rig.Clock.Advance(OutboxCollector.WatcherGrace);
        rig.Pass();

        Assert.Contains("did not report PJR009.xml; making a new one", rig.Log.All);
        Assert.Equal(2, rig.WatchersMade);
    }

    [Fact]
    public void A_watcher_a_moment_behind_the_listing_does_not_count_as_dead()
    {
        using var rig = new Rig(watch: true);
        rig.Pass();
        rig.Put("PJR011.xml");
        rig.Clock.Advance(TimeSpan.FromSeconds(5));
        rig.Pass(); // the listing finds it first

        rig.Watcher!.Names.Add("PJR011.xml"); // the watcher's word arrives
        rig.Clock.Advance(TimeSpan.FromSeconds(1));
        rig.Pass();
        rig.Clock.Advance(TimeSpan.FromSeconds(10));
        rig.Pass();

        Assert.DoesNotContain("did not report", rig.Log.All);
        Assert.Equal(1, rig.WatchersMade);
        Assert.Equal(1, rig.Collector.CopiedCount);
    }

    [Fact]
    public void Files_already_there_when_the_watcher_starts_do_not_count_against_it()
    {
        using var rig = new Rig(watch: true);
        rig.Put("PJR010.xml");
        rig.Clock.Advance(TimeSpan.FromSeconds(10));

        rig.Pass();
        rig.Clock.Advance(TimeSpan.FromSeconds(10));
        rig.Pass();

        Assert.True(File.Exists(rig.InInbox("PJR010.xml")));
        Assert.DoesNotContain("did not report", rig.Log.All);
        Assert.Equal(1, rig.WatchersMade);
    }

    [Fact]
    public void A_watcher_that_cannot_be_made_is_tried_again_every_30_seconds()
    {
        using var rig = new Rig(watch: true) { WatcherFails = true };
        rig.Pass();
        Assert.Contains("The directory name is invalid. [Windows 2]", rig.Log.All);
        rig.Clock.Advance(TimeSpan.FromSeconds(29));
        rig.Pass();
        Assert.Equal(1, rig.WatchersMade);

        rig.Clock.Advance(TimeSpan.FromSeconds(1));
        rig.WatcherFails = false;
        rig.Pass();

        Assert.Equal(2, rig.WatchersMade);
        Assert.Contains("trying the watcher again in 30 seconds", rig.Log.All);
    }

    [Fact]
    public void When_the_share_comes_back_the_watcher_is_made_again()
    {
        var share = new TempDir();
        var path = share.Path;
        share.Dispose(); // the share is down
        using var rig = new Rig(watch: true, folder: path);
        rig.Pass();
        Assert.StartsWith("Cannot read the register", rig.Collector.Problem);
        var before = rig.WatchersMade;

        Directory.CreateDirectory(path); // back again
        try
        {
            rig.Clock.Advance(TimeSpan.FromSeconds(31));
            rig.Pass();
            rig.Pass();

            Assert.Equal("", rig.Collector.Problem);
            Assert.True(rig.WatchersMade > before, "a new watcher after the share came back");
        }
        finally
        {
            Directory.Delete(path, recursive: true);
        }
    }

    [Fact]
    public void The_collected_ledger_is_one_file_a_day_and_remembers_every_day()
    {
        using var dir = new TempDir();
        var folder = Path.Combine(dir.Path, "collected");
        var day1 = new DateTimeOffset(2026, 11, 20, 15, 0, 0, TimeSpan.Zero);
        var ledger = DailyLedger.Open(folder, TimeZoneInfo.Utc);
        ledger.Add("PJR-A.xml", day1, "copied");
        ledger.Add("PJR-B.xml", day1.AddDays(1), "copied");

        Assert.True(File.Exists(Path.Combine(folder, "2026-11-20.txt")));
        Assert.True(File.Exists(Path.Combine(folder, "2026-11-21.txt")));
        Assert.DoesNotContain("PJR-B.xml", File.ReadAllText(Path.Combine(folder, "2026-11-20.txt")));

        var reopened = DailyLedger.Open(folder, TimeZoneInfo.Utc);
        Assert.True(reopened.Contains("PJR-A.xml"));
        Assert.True(reopened.Contains("PJR-B.xml"));
        Assert.Equal(2, reopened.Count);
    }
}
