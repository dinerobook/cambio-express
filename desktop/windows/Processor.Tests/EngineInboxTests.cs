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
        public ProcessorEngine.SourceInfo Source;
        public readonly ProcessorEngine Engine;

        public Rig()
        {
            var paths = new DataPaths(Dir.Path, isCustom: true);
            Engine = new ProcessorEngine(paths, Config, new ListingSpy(Folder, Listed), Server.For, Clock, Log, "0.1.0",
                _ => { }, inbox: Inbox, onFinished: (name, delete) =>
                {
                    Finished.Add(name);
                    KeptCopies = !delete;
                    Folder.Files.Remove(name);
                }, source: () => Source);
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
        // The status page still names Passport's folder, not the inbox.
        Assert.Equal(@"\\10.5.48.2\XMLGateway\BOOutBox", rig.Engine.Status.WatchFolder);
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
        rig.Source = new ProcessorEngine.SourceInfo("Cannot open the Passport folder X: gone [Windows 53]", Missed: 0);

        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Equal(ProcessorState.FolderUnavailable, rig.Engine.Status.State);
        Assert.StartsWith("Cannot open the Passport folder X", rig.Engine.Status.Message);
        Assert.Contains("Sending to DineroBook is off", rig.Engine.Status.Message);
    }

    [Fact]
    public async Task An_inbox_copy_of_a_file_already_sent_is_tidied_away_unsent()
    {
        using var rig = new Rig();
        rig.Folder.Put("PJR003.xml", Naxml.Sale(D), W0);
        await rig.Until(() => rig.Finished.Count == 1);

        // The service stopped between the answer and the delete.
        rig.Folder.Put("PJR003.xml", Naxml.Sale(D), W0);
        rig.Clock.Advance(TimeSpan.FromMinutes(1));
        await rig.Until(() => rig.Finished.Count == 2);

        Assert.Single(rig.Server.Uploads);
    }

    [Fact]
    public async Task A_Passport_folder_problem_shows_while_copied_files_still_go()
    {
        using var rig = new Rig();
        rig.Source = new ProcessorEngine.SourceInfo("Cannot open the Passport folder X: gone", Missed: 2);
        rig.Folder.Put("PJR004.xml", Naxml.Sale(D), W0);

        await rig.Until(() => rig.Finished.Count == 1);
        await rig.Engine.RunCycleAsync(CancellationToken.None);

        Assert.Equal(ProcessorState.FolderUnavailable, rig.Engine.Status.State);
        Assert.StartsWith("Cannot open the Passport folder X", rig.Engine.Status.Message);
        Assert.Equal(2, rig.Engine.Status.MissedTotal);
        Assert.Equal(["PJR004.xml"], rig.Server.Uploads);
    }
}
