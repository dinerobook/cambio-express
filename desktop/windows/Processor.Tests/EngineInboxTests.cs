using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>
/// The engine as the service runs it: sending from the local inbox the
/// collector fills, tidying each inbox copy away once the server has it, and
/// still showing the Passport folder (and its problems) on the status page.
/// </summary>
public class EngineInboxTests
{
    private const string D = "2026-11-17";
    private const string Inbox = @"C:\ProgramData\DineroBook\Processor\state\inbox";
    private static readonly DateTime W0 = new(2026, 11, 17, 8, 0, 0, DateTimeKind.Utc);

    private sealed class Rig : IDisposable
    {
        public readonly TempDir Dir = new();
        public readonly ManualClock Clock = new(new DateTimeOffset(2026, 11, 18, 12, 0, 0, TimeSpan.Zero));
        public readonly FakeFolder Folder = new();
        public readonly FakeServer Server = new();
        public readonly ListLogger Log = new();
        public readonly FixedConfig Config = new(FixedConfig.Running());
        public readonly List<string> Finished = new();
        public readonly List<string> Listed = new();
        public bool KeptCopies;
        /// <summary>The move to the archive fails (a virus scanner holds it).</summary>
        public bool ArchiveFails;
        /// <summary>What the collector says it copied in an earlier run.</summary>
        public Func<string, bool> GoesAgain = _ => false;
        public ProcessorEngine.SourceInfo Source;
        public ProcessorEngine Engine;
        public readonly DataPaths Paths;

        public Rig()
        {
            Paths = new DataPaths(Dir.Path, isCustom: true);
            Engine = New();
        }

        public ProcessorEngine New() => new(Paths, Config, new ListingSpy(Folder, Listed), Server.For, Clock, Log, "0.1.0",
                _ => { }, inbox: Inbox, onFinished: (name, delete) =>
                {
                    KeptCopies = !delete;
                    if (ArchiveFails) throw new IOException("The file is in use.");
                    Finished.Add(name);
                    Folder.Files.Remove(name);
                }, source: () => Source, goesAgain: name => GoesAgain(name));

        /// <summary>The service starts again; the collector has copied
        /// <paramref name="names"/> into the inbox.</summary>
        public void Restart(params string[] names)
        {
            Engine = New();
            Server.Uploads.Clear();
            Finished.Clear();
            foreach (var name in names) Folder.Put(name, Naxml.Sale(D), W0);
        }

        public async Task Until(Func<bool> done)
        {
            var end = Clock.GetUtcNow().AddHours(1);
            while (!done() && Clock.GetUtcNow() < end)
            {
                Clock.Advance(await Engine.RunCycleAsync(CancellationToken.None));
            }
            Assert.True(done(), "condition not reached");
        }

        public void Dispose() => Dir.Dispose();
    }

    /// <summary>Records which folder the engine lists.</summary>
    private sealed class ListingSpy(FakeFolder inner, List<string> listed) : IPassportFolder
    {
        public IReadOnlyList<FileSnapshot> List(string folder)
        {
            listed.Add(folder);
            return inner.List(folder);
        }

        public BusinessDay ReadDay(FileSnapshot file, bool complete) => inner.ReadDay(file, complete);

        public Task<byte[]?> ReadAsync(FileSnapshot file, CancellationToken ct) => inner.ReadAsync(file, ct);
    }

    [Fact]
    public async Task It_sends_from_the_inbox_and_tidies_each_copy_away()
    {
        using var rig = new Rig();
        rig.Folder.Put("PJR001.xml", Naxml.Sale(D), W0);

        await rig.Until(() => rig.Finished.Count == 1);

        Assert.Equal(["PJR001.xml"], rig.Server.Uploads);
        Assert.Equal(["PJR001.xml"], rig.Finished);
        Assert.False(rig.KeptCopies, "the settings say delete by default");
        Assert.All(rig.Listed, f => Assert.Equal(Inbox, f));
        // Every login of this computer can open the status: no address in it.
        Assert.DoesNotContain("XMLGateway", System.Text.Json.JsonSerializer.Serialize(rig.Engine.Status));
    }

    [Fact]
    public async Task Every_file_goes_at_once_as_it_came_whatever_its_business_day()
    {
        using var rig = new Rig();
        // A later business day written first, then an earlier one: no
        // order by day, no wait for a file to settle (owner, 2026-11-20).
        rig.Folder.Put("PJR-later-day.xml", Naxml.Sale("2026-11-18"), W0);
        rig.Folder.Put("PJR-earlier-day.xml", Naxml.Sale(D), W0.AddSeconds(1));

        await rig.Engine.RunCycleAsync(CancellationToken.None); // one pass

        Assert.Equal(["PJR-later-day.xml", "PJR-earlier-day.xml"], rig.Server.Uploads);
        Assert.Equal("", rig.Engine.Status.WaitingOn);
    }

    [Fact]
    public async Task With_sending_off_files_are_only_collected_and_go_once_it_is_on_again()
    {
        using var rig = new Rig();
        var off = FixedConfig.Running();
        off.Settings.SendToDineroBook = false;
        rig.Config.Set(off);
        rig.Folder.Put("PJR-A.xml", Naxml.Sale(D), W0);
        rig.Folder.Put("ItemMaintenance.xml", "<x/>", W0); // any file, BOInBox too

        await rig.Engine.RunCycleAsync(CancellationToken.None);
        rig.Clock.Advance(TimeSpan.FromMinutes(1));
        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Empty(rig.Server.Uploads);
        Assert.Empty(rig.Finished);
        Assert.Equal(ProcessorState.CollectOnly, rig.Engine.Status.State);
        Assert.Equal(2, rig.Engine.Status.Waiting);
        Assert.Contains("2 file(s) collected", rig.Engine.Status.Message);
        Assert.Contains("Sending to DineroBook is off", rig.Log.All);

        rig.Config.Set(FixedConfig.Running());
        await rig.Until(() => rig.Finished.Count == 2);

        Assert.Contains("PJR-A.xml", rig.Server.Uploads);
        Assert.Contains("Sending to DineroBook is on again", rig.Log.All);
    }

    [Fact]
    public async Task With_sending_off_nothing_needs_a_connection()
    {
        using var rig = new Rig();
        rig.Config.Set(new EngineConfig(new ProcessorSettings { SendToDineroBook = false }, null, null,
            ProcessorState.NotSignedIn, "Not connected."));
        rig.Folder.Put("PJR-B.xml", Naxml.Sale(D), W0);

        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Equal(ProcessorState.CollectOnly, rig.Engine.Status.State);
        Assert.Empty(rig.Server.Uploads);
    }

    [Theory]
    [InlineData("{}", true)]
    [InlineData("{\"sendToDineroBook\": false}", false)]
    public void Sending_is_on_unless_the_switch_says_off(string json, bool expected)
    {
        Assert.Equal(expected, ProcessorSettings.Parse(json, out _).SendToDineroBook);
    }

    [Fact]
    public async Task A_file_refused_for_good_leaves_the_inbox_too()
    {
        using var rig = new Rig();
        rig.Server.Answer = _ => FakeServer.Status(422, "{\"detail\":\"File too large.\"}");
        rig.Folder.Put("PJR002.xml", Naxml.Sale(D), W0);

        await rig.Until(() => rig.Finished.Count == 1);

        Assert.Equal(1, rig.Engine.Status.SkippedTotal);
        Assert.True(rig.KeptCopies, "refused: this copy may be the only one left");
    }

    [Fact]
    public async Task A_refused_copy_left_over_from_a_stop_is_kept_too()
    {
        using var rig = new Rig();
        rig.Server.Answer = _ => FakeServer.Status(422, "{\"detail\":\"File too large.\"}");
        rig.Folder.Put("PJR002.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);

        rig.KeptCopies = false;
        rig.Folder.Put("PJR002.xml", Naxml.Sale(D), W0);
        rig.Clock.Advance(TimeSpan.FromMinutes(1));
        await rig.Until(() => rig.Finished.Count == 2);

        Assert.True(rig.KeptCopies);
    }

    [Fact]
    public async Task With_sending_off_a_folder_that_cannot_be_read_still_shows()
    {
        using var rig = new Rig();
        var off = FixedConfig.Running();
        off.Settings.SendToDineroBook = false;
        rig.Config.Set(off);
        rig.Source = new ProcessorEngine.SourceInfo("Cannot read the register: gone [Windows 53]", Missed: 0);

        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Equal(ProcessorState.FolderUnavailable, rig.Engine.Status.State);
        Assert.StartsWith("Cannot read the register", rig.Engine.Status.Message);
        Assert.Contains("Sending to DineroBook is off", rig.Engine.Status.Message);
    }

    [Fact]
    public async Task An_inbox_copy_of_a_file_already_sent_is_tidied_away_unsent()
    {
        using var rig = new Rig();
        rig.Folder.Put("PJR003.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);

        // It could not be deleted then: looked at again in the same run.
        rig.Folder.Put("PJR003.xml", Naxml.Sale(D), W0);
        rig.Clock.Advance(TimeSpan.FromMinutes(1));
        await rig.Until(() => rig.Finished.Count == 2);

        Assert.Single(rig.Server.Uploads);
    }

    // ── When the service starts (README, the same heading) ──

    [Fact]
    public async Task After_a_start_a_file_goes_once_more()
    {
        using var rig = new Rig();
        rig.Folder.Put("PJR005.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);
        for (var start = 0; start < 2; start++)
        {
            rig.Restart("PJR005.xml");
            rig.Server.Answer = _ => FakeServer.Ok("duplicate");
            await rig.Until(() => rig.Finished.Count == 1);

            rig.Folder.Put("PJR005.xml", Naxml.Sale(D), W0);
            rig.Clock.Advance(TimeSpan.FromMinutes(2));
            await rig.Until(() => rig.Finished.Count == 2);
            Assert.Equal(["PJR005.xml"], rig.Server.Uploads); // not a third time in the same run
        }
        Assert.Equal(1, rig.Engine.Status.TodayCount);
        Assert.Equal(1, rig.Engine.Status.SentTotal);
        Assert.Single(File.ReadAllLines(rig.Paths.SentLedger));
        Assert.DoesNotContain("already on the server", rig.Log.All); // thousands of lines a start
    }

    [Fact]
    public async Task Turned_on_again_a_file_goes_once_more()
    {
        using var rig = new Rig();
        rig.Folder.Put("PJR005.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);
        var off = FixedConfig.Running();
        off.Settings.SendToDineroBook = false;
        rig.Config.Set(off);
        await rig.Engine.RunCycleAsync(CancellationToken.None);
        rig.Config.Set(FixedConfig.Running());
        rig.Folder.Put("PJR005.xml", Naxml.Sale(D), W0); // the collector copies it once more
        await rig.Until(() => rig.Finished.Count == 2);
        Assert.Equal(["PJR005.xml", "PJR005.xml"], rig.Server.Uploads);
        Assert.Equal(1, rig.Engine.Status.TodayCount);
    }

    [Fact]
    public async Task A_new_file_goes_before_the_ones_that_go_again()
    {
        using var rig = new Rig();
        var old = Enumerable.Range(1, 40).Select(i => $"OLD{i:00}.xml").ToArray();
        foreach (var name in old) rig.Folder.Put(name, Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == old.Length);

        rig.Restart(old);
        rig.Folder.Put("CAME-WHILE-STOPPED.xml", Naxml.Sale(D), W0.AddDays(1));
        await rig.Until(() => rig.Server.Uploads.Count >= 10);
        Assert.Equal("CAME-WHILE-STOPPED.xml", rig.Server.Uploads[0]);

        rig.Folder.Put("SALE-NOW.xml", Naxml.Sale(D), W0.AddDays(2));
        rig.Engine.Nudge();
        var before = rig.Server.Uploads.Count;
        await rig.Until(() => rig.Server.Uploads.Count > before);
        Assert.Equal("SALE-NOW.xml", rig.Server.Uploads[before]);

        await rig.Until(() => rig.Finished.Count == old.Length + 2);
        Assert.Equal(old, rig.Server.Uploads.Where(n => n.StartsWith("OLD")).Order());
    }

    [Fact]
    public async Task A_refused_file_is_asked_once_more_after_a_start()
    {
        using var rig = new Rig();
        rig.Server.Answer = _ => FakeServer.Status(422, "{\"detail\":\"File too large.\"}");
        rig.Folder.Put("PJR006.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);

        rig.Restart("PJR006.xml");
        await rig.Until(() => rig.Finished.Count == 1);
        Assert.Equal(["PJR006.xml"], rig.Server.Uploads);
        Assert.True(rig.KeptCopies, "it may be the only copy left");
        Assert.Single(File.ReadAllLines(rig.Paths.SkippedLedger));

        rig.Restart("PJR006.xml"); // DineroBook takes it now
        rig.Server.Answer = _ => FakeServer.Ok();
        await rig.Until(() => rig.Finished.Count == 1);
        Assert.Contains("PJR006.xml", File.ReadAllText(rig.Paths.SentLedger));
    }

    /// <summary>The list says "refused before", but the archive never got it:
    /// with the original deleted, this copy is the only one there is.</summary>
    [Theory]
    [InlineData(422)]
    [InlineData(200)]
    public async Task A_copy_the_archive_did_not_get_is_kept_after_a_start(int answer)
    {
        using var rig = new Rig { ArchiveFails = true };
        var keep = FixedConfig.Running();
        keep.Settings.DeleteFromInbox = false;
        rig.Config.Set(keep);
        rig.Server.Answer = _ => answer == 200 ? FakeServer.Ok() : FakeServer.Status(422, "{\"detail\":\"File too large.\"}");
        rig.Folder.Put("PJR007.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.KeptCopies);
        Assert.Contains("PJR007.xml", File.ReadAllText(answer == 200 ? rig.Paths.SentLedger : rig.Paths.SkippedLedger));

        rig.ArchiveFails = false;
        rig.KeptCopies = false;
        rig.Restart(); // the copy still lies in the inbox
        await rig.Until(() => rig.Finished.Count == 1);
        Assert.True(rig.KeptCopies);
    }

    /// <summary>Collected with sending off and taken away by hand: no list
    /// here knows them, only the collector, which hands them over 200 at a time.</summary>
    [Fact]
    public async Task A_new_file_goes_before_what_the_collector_took_before()
    {
        using var rig = new Rig { GoesAgain = name => name.StartsWith("OLD") };
        for (var i = 1; i <= 30; i++) rig.Folder.Put($"OLD{i:00}.xml", Naxml.Sale(D), W0);
        rig.Folder.Put("SALE.xml", Naxml.Sale(D), W0.AddDays(9));
        await rig.Until(() => rig.Finished.Count == 31);
        Assert.Equal("SALE.xml", rig.Server.Uploads[0]);
        Assert.Equal(31, rig.Engine.Status.TodayCount); // they never went
    }

    [Fact]
    public async Task Bad_files_are_not_tried_without_end_while_others_go_again()
    {
        // Thousands go through for hours beside a few the server trips over:
        // each success must not wipe out what is known about those few.
        using var rig = new Rig();
        var old = Enumerable.Range(1, 600).Select(i => $"OLD{i:000}.xml").ToArray();
        foreach (var name in old) rig.Folder.Put(name, Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == old.Length);

        rig.Restart(old);
        var tries = 0;
        rig.Server.Answer = name =>
        {
            if (!name.StartsWith("BAD")) return FakeServer.Ok("duplicate");
            tries++;
            return FakeServer.Status(500, "boom");
        };
        for (var i = 0; i < 6; i++) rig.Folder.Put($"BAD{i}.xml", Naxml.Sale(D), W0.AddDays(1));
        await rig.Until(() => rig.Finished.Count == old.Length);

        // Seven minutes: each climbs the ladder by itself.
        Assert.InRange(tries, 6 * 3, 6 * 10);
        Assert.Contains("Stuck on BAD", rig.Log.All);
    }

    [Fact]
    public async Task A_Passport_folder_problem_shows_while_copied_files_still_go()
    {
        using var rig = new Rig();
        rig.Source = new ProcessorEngine.SourceInfo("Cannot read the register: gone", Missed: 2);
        rig.Folder.Put("PJR004.xml", Naxml.Sale(D), W0);

        await rig.Until(() => rig.Finished.Count == 1);
        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Equal(ProcessorState.FolderUnavailable, rig.Engine.Status.State);
        Assert.StartsWith("Cannot read the register", rig.Engine.Status.Message);
        Assert.Equal(2, rig.Engine.Status.MissedTotal);
        Assert.Equal(["PJR004.xml"], rig.Server.Uploads);
    }
}
