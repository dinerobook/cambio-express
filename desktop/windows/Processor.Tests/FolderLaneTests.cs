using System.Collections.Concurrent;
using System.Diagnostics;
using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>
/// The service's two folders, BOOutBox and BOInBox, as it runs them: two
/// <see cref="FolderLane"/>s at once, on real folders and the real clock.
/// The owner's rule (2026-12-25): neither ever holds up or upsets the other.
/// </summary>
public class FolderLaneTests
{
    private const string OutBox = "BOOutBox";
    private const string InBox = "BOInBox";
    /// <summary>Far less than any time limit in the service (the shortest is
    /// 15 s): a folder that had to wait for the other one would miss it.</summary>
    private static readonly TimeSpan Soon = TimeSpan.FromSeconds(12);

    /// <summary>The settings, read by every loop, changed by the test.</summary>
    private sealed class LiveConfig(Func<EngineConfig> now) : IConfigSource
    {
        private EngineConfig? _last;

        public EngineConfig Current(out bool changed)
        {
            var cfg = now();
            changed = !ReferenceEquals(cfg, _last);
            return _last = cfg;
        }
    }

    /// <summary>A share that went away: every listing hangs until the test
    /// lets go.</summary>
    private sealed class DeadFolder(ManualResetEventSlim letGo) : IPassportFolder
    {
        public IReadOnlyList<FileSnapshot> List(string folder)
        {
            letGo.Wait();
            throw new FolderTimeoutException(folder + " did not answer.");
        }

        public BusinessDay ReadDay(FileSnapshot file, bool complete) => throw new NotSupportedException();

        public Task<byte[]?> ReadAsync(FileSnapshot file, CancellationToken ct) => throw new NotSupportedException();
    }

    private sealed class Server(string name, Rig rig) : IAgentUploader
    {
        public async Task<UploadResult> UploadAsync(string fileName, byte[] content, CancellationToken ct)
        {
            rig.Asked.Enqueue((name, fileName));
            var result = await rig.Answer(name, fileName, ct);
            if (result.Verdict == UploadVerdict.Accepted) rig.Sent.Enqueue((name, fileName));
            return result;
        }
    }

    private sealed class Rig : IDisposable
    {
        private readonly TempDir _data = new();
        private readonly TempDir _out = new();
        private readonly TempDir _in = new();
        private CancellationTokenSource _stop = new();
        private readonly ManualResetEventSlim _letGo = new();
        private readonly List<FolderLane> _lanes = new();
        private Task _running = Task.CompletedTask;
        private volatile EngineConfig _config;

        public readonly DataPaths Paths;
        public readonly ConcurrentQueue<(string Folder, string File)> Asked = new();
        public readonly ConcurrentQueue<(string Folder, string File)> Sent = new();
        public Func<string, string, CancellationToken, Task<UploadResult>> Answer = (_, _, _) => Task.FromResult(FakeServer.Ok());

        public Rig()
        {
            Paths = new DataPaths(_data.Path, isCustom: true);
            _config = Make(read: true, delete: false, null);
        }

        /// <summary>The sender sees nothing in the inbox while this is down.</summary>
        public readonly ManualResetEventSlim SenderLooks = new(initialState: true);

        private sealed class HeldFolder(ManualResetEventSlim open) : IPassportFolder
        {
            private readonly PassportFolder _folder = new();
            public IReadOnlyList<FileSnapshot> List(string folder) => open.IsSet ? _folder.List(folder) : [];
            public BusinessDay ReadDay(FileSnapshot file, bool complete) => _folder.ReadDay(file, complete);
            public Task<byte[]?> ReadAsync(FileSnapshot file, CancellationToken ct) => _folder.ReadAsync(file, ct);
        }

        private EngineConfig Make(bool read, bool delete, string? boInBox, bool send = true) => new(new ProcessorSettings
        {
            WatchFolder = _out.Path, BoInBoxFolder = boInBox ?? _in.Path, ReadBoInBox = read,
            DeleteFromOutbox = delete, SendToDineroBook = send, PollSeconds = 2, StoreName = "Main St",
        }, new Uri("https://dinerobook.com"), EngineTests.Key, "", "");

        public void Set(bool read = true, bool delete = false, bool sameFolder = false, bool send = true) =>
            _config = Make(read, delete, sameFolder ? _out.Path + @"\" : null, send);

        public string PathOf(string folder, string name) => Path.Combine(folder == OutBox ? _out.Path : _in.Path, name);

        public void Put(string folder, params string[] names)
        {
            foreach (var n in names) File.WriteAllText(PathOf(folder, n), "<x>" + folder + "</x>");
        }

        /// <summary>Starts both folders, the way the service's Worker does.</summary>
        public void Start(string? dead = null)
        {
            Add(OutBox, Paths, () => new LiveConfig(() => _config));
            Add(InBox, Paths.ForBoInBox(), () => new BoInBoxConfigSource(new LiveConfig(() => _config)));
            _running = Task.WhenAll(_lanes.Select(l => l.RunAsync(_stop.Token)));

            void Add(string name, DataPaths files, Func<IConfigSource> config)
            {
                // First the collector's view of the share, then the sender's
                // of this computer's own inbox: only the share dies.
                var made = 0;
                _lanes.Add(new FolderLane(name, files, config,
                    () => made++ != 0 ? new HeldFolder(SenderLooks) : name == dead ? new DeadFolder(_letGo) : new PassportFolder(),
                    (_, _) => new Server(name, this), TimeProvider.System, new QuietLogger(), "0.1.0",
                    othersMayWrite: name == InBox));
            }
        }

        public async Task Stop()
        {
            _stop.Cancel();
            await _running.WaitAsync(Soon);
        }

        /// <summary>Stops, and starts again the way Windows does.</summary>
        public async Task Restart()
        {
            await Stop();
            _lanes.ForEach(l => l.Dispose());
            _lanes.Clear();
            _stop = new CancellationTokenSource();
            Sent.Clear();
            Asked.Clear();
            Start();
        }

        public int SentFrom(string folder) => Sent.Count(x => x.Folder == folder);

        public async Task Until(Func<bool> done, string what)
        {
            var clock = Stopwatch.StartNew();
            while (!done() && clock.Elapsed < Soon) await Task.Delay(20);
            Assert.True(done(), what);
        }

        public void Dispose()
        {
            _letGo.Set();
            _stop.Cancel();
            try { _running.Wait(TimeSpan.FromSeconds(15)); } catch (AggregateException) { }
            _lanes.ForEach(l => l.Dispose());
            _data.Dispose();
            _out.Dispose();
            _in.Dispose();
        }
    }

    private static string Other(string folder) => folder == OutBox ? InBox : OutBox;

    private static string[] Names(int count) => Enumerable.Range(1, count).Select(i => $"FILE{i:000}.XML").ToArray();

    [Theory]
    [InlineData(OutBox)]
    [InlineData(InBox)]
    public async Task A_folder_that_stops_answering_never_holds_up_the_other(string dead)
    {
        using var rig = new Rig();
        rig.Put(Other(dead), Names(8));
        rig.Start(dead);

        await rig.Until(() => rig.SentFrom(Other(dead)) == 8, "the other folder's files all go");
        // And one that comes later goes at once too.
        rig.Put(Other(dead), "LATER.XML");
        await rig.Until(() => rig.SentFrom(Other(dead)) == 9, "a later file goes");
        Assert.Equal(0, rig.SentFrom(dead));
    }

    [Theory]
    [InlineData(OutBox)]
    [InlineData(InBox)]
    public async Task Uploads_that_never_finish_never_hold_up_the_other_folder(string slow)
    {
        using var rig = new Rig();
        rig.Answer = async (folder, _, ct) =>
        {
            if (folder == slow) await Task.Delay(Timeout.Infinite, ct);
            return FakeServer.Ok();
        };
        rig.Put(slow, Names(8));
        rig.Put(Other(slow), Names(8));
        rig.Start();

        await rig.Until(() => rig.SentFrom(Other(slow)) == 8, "the other folder's files all go");
        await rig.Until(() => rig.Asked.Any(x => x.Folder == slow), "the slow folder's uploads had started");
        Assert.Equal(0, rig.SentFrom(slow));
    }

    [Fact]
    public async Task Files_of_both_folders_are_on_their_way_at_the_same_time()
    {
        using var rig = new Rig();
        // Each folder's upload finishes only once the other folder's has
        // started: one after the other would never finish.
        var started = new Dictionary<string, TaskCompletionSource>
        {
            [OutBox] = new(TaskCreationOptions.RunContinuationsAsynchronously),
            [InBox] = new(TaskCreationOptions.RunContinuationsAsynchronously),
        };
        rig.Answer = async (folder, _, ct) =>
        {
            started[folder].TrySetResult();
            await started[Other(folder)].Task.WaitAsync(ct);
            return FakeServer.Ok();
        };
        rig.Put(OutBox, "PJR001.XML");
        rig.Put(InBox, "ITT001.XML");
        rig.Start();

        await rig.Until(() => rig.Sent.Count == 2, "both uploads finish");
    }

    [Fact]
    public async Task A_folder_told_to_slow_down_does_not_slow_the_other()
    {
        using var rig = new Rig();
        rig.Answer = (folder, _, _) => Task.FromResult(folder == InBox
            ? FakeServer.Status(429, "{\"error\":\"Rate limit exceeded\"}")
            : FakeServer.Ok());
        rig.Put(InBox, "ITT001.XML");
        rig.Start();
        await rig.Until(() => rig.Asked.Any(x => x.Folder == InBox), "BOInBox is told to slow down");

        rig.Put(OutBox, Names(8));

        await rig.Until(() => rig.SentFrom(OutBox) == 8, "BOOutBox carries on");
        Assert.Equal(0, rig.SentFrom(InBox));
    }

    [Fact]
    public async Task A_restart_sends_every_file_of_both_folders_once_more()
    {
        using var rig = new Rig();
        foreach (var folder in new[] { OutBox, InBox }) rig.Put(folder, Names(5));
        rig.Start();
        await rig.Until(() => rig.SentFrom(OutBox) == 5 && rig.SentFrom(InBox) == 5, "the first run");

        await rig.Restart();
        await rig.Until(() => rig.SentFrom(OutBox) == 5 && rig.SentFrom(InBox) == 5, "once more after the start");
        await Task.Delay(TimeSpan.FromSeconds(5)); // two more listings of the same run
        Assert.Equal(5, rig.SentFrom(OutBox));
        Assert.Equal(5, rig.SentFrom(InBox));
    }

    /// <summary>The sender takes the collector's word for which files go again:
    /// these were only collected, so no list of the sender's knows them.</summary>
    [Fact]
    public async Task A_new_file_goes_before_the_ones_collected_with_sending_off()
    {
        using var rig = new Rig();
        rig.Set(read: false, send: false);
        rig.Put(OutBox, Names(20));
        rig.Start();
        await rig.Until(() => Directory.Exists(rig.Paths.Inbox) && Directory.GetFiles(rig.Paths.Inbox).Length == 20, "collected");
        await rig.Stop();
        foreach (var copy in Directory.GetFiles(rig.Paths.Inbox)) File.Delete(copy); // taken away by hand

        rig.Set(read: false);
        rig.Put(OutBox, "SALE.xml");
        File.SetLastWriteTimeUtc(rig.PathOf(OutBox, "SALE.xml"), DateTime.UtcNow.AddMinutes(1)); // the newest of all
        rig.SenderLooks.Reset();
        await rig.Restart();
        await rig.Until(() => Directory.GetFiles(rig.Paths.Inbox).Length == 21, "all taken once more");
        rig.SenderLooks.Set();
        await rig.Until(() => rig.Asked.Count >= 8, "the first ones, which go together");
        Assert.Contains((OutBox, "SALE.xml"), rig.Asked.Take(8));
    }

    [Fact]
    public async Task The_same_name_in_both_folders_is_two_files()
    {
        using var rig = new Rig();
        rig.Put(OutBox, "SAME.XML");
        rig.Start();
        await rig.Until(() => rig.SentFrom(OutBox) == 1, "BOOutBox's goes");

        rig.Put(InBox, "SAME.XML");

        await rig.Until(() => rig.SentFrom(InBox) == 1, "BOInBox's goes too");
        Assert.Equal(1, rig.SentFrom(OutBox));
        // The list is written just after the server's answer.
        await rig.Until(() => File.Exists(rig.Paths.SentLedger) && File.Exists(rig.Paths.ForBoInBox().SentLedger), "each in its own list");
    }

    [Fact]
    public async Task Off_leaves_BOInBox_alone_until_it_is_turned_on_and_off_again()
    {
        using var rig = new Rig();
        rig.Set(read: false);
        rig.Put(InBox, "ITT001.XML");
        rig.Put(OutBox, "PJR001.XML");
        rig.Start();
        await rig.Until(() => rig.SentFrom(OutBox) == 1, "BOOutBox goes");
        var status = rig.Paths.ForBoInBox().Status;
        await rig.Until(() => ProcessorStatus.TryRead(status)?.State == ProcessorState.Off, "BOInBox says it is off");
        Assert.Equal(0, rig.SentFrom(InBox));
        Assert.False(Directory.Exists(rig.Paths.ForBoInBox().Inbox));

        rig.Set(read: true); // no restart
        await rig.Until(() => rig.SentFrom(InBox) == 1, "turned on, what is there goes");

        rig.Set(read: false);
        await rig.Until(() => ProcessorStatus.TryRead(status)?.State == ProcessorState.Off, "off again");
        rig.Put(InBox, "ITT002.XML");
        await Task.Delay(2500); // longer than a poll
        Assert.Equal(1, rig.SentFrom(InBox));
    }

    [Fact]
    public async Task Delete_files_from_the_register_never_deletes_in_BOInBox()
    {
        using var rig = new Rig();
        rig.Set(delete: true);
        rig.Put(OutBox, "PJR001.XML");
        rig.Put(InBox, "ITT001.XML");
        rig.Start();

        await rig.Until(() => rig.Sent.Count == 2, "both go");
        await rig.Until(() => !File.Exists(rig.PathOf(OutBox, "PJR001.XML")), "the BOOutBox original is deleted");
        Assert.True(File.Exists(rig.PathOf(InBox, "ITT001.XML")), "Passport still has to read it");
    }

    /// <summary>Windows ends a service that takes too long to stop, and the
    /// next start would call that a crash.</summary>
    [Fact]
    public async Task A_normal_stop_does_not_wait_for_a_dead_share()
    {
        using var rig = new Rig();
        rig.Start(dead: OutBox);
        rig.Put(InBox, "ITT001.XML");
        await rig.Until(() => rig.SentFrom(InBox) == 1, "running");
        await rig.Until(() => ProcessorStatus.TryRead(rig.Paths.Status)?.Message == "Opening the register…", "not \"Up to date\" before the folder answered");

        var clock = Stopwatch.StartNew();
        await rig.Stop();

        Assert.True(clock.Elapsed < TimeSpan.FromSeconds(8), $"took {clock.Elapsed}");
    }

    [Fact]
    public async Task One_folder_given_for_both_is_read_once()
    {
        using var rig = new Rig();
        rig.Set(sameFolder: true);
        rig.Put(OutBox, "PJR001.XML");
        rig.Start();

        await rig.Until(() => rig.SentFrom(OutBox) == 1, "it goes as a BOOutBox file");
        var status = rig.Paths.ForBoInBox().Status;
        await rig.Until(() => ProcessorStatus.TryRead(status)?.Message.Contains("same address") == true, "and BOInBox says why");
        Assert.Equal(0, rig.SentFrom(InBox));
    }
}

/// <summary>What the BOInBox lane is given to work with.</summary>
public class BoInBoxSettingsTests
{
    [Fact]
    public void It_is_off_until_someone_turns_it_on_and_knows_its_folder()
    {
        // settings.json of a store that updates has neither key.
        var settings = ProcessorSettings.Parse("""{"watchFolder":"C:\\x","deleteFromOutbox":true}""", out _);

        Assert.False(settings.ReadBoInBox);
        Assert.Equal(@"\\10.5.48.2\XMLGateway\BOInBox", settings.BoInBoxFolder);
    }

    [Fact]
    public void Off_collects_nothing_even_when_files_are_only_collected()
    {
        var settings = new ProcessorSettings { SendToDineroBook = false, ReadBoInBox = false };
        var source = new BoInBoxConfigSource(new FixedConfig(new EngineConfig(settings, null, null, ProcessorState.NotSignedIn, "")));

        Assert.False(source.Current(out var changed).CanCollect);
        Assert.True(changed);

        settings.ReadBoInBox = true;
        source = new BoInBoxConfigSource(new FixedConfig(new EngineConfig(settings, null, null, ProcessorState.NotSignedIn, "")));
        Assert.True(source.Current(out _).CanCollect, "Send off, BOInBox on: collected for someone to take away");
    }

    [Fact]
    public void Its_files_are_apart_and_its_settings_key_and_log_are_the_same()
    {
        var paths = new DataPaths(@"C:\data", isCustom: true);
        var lane = paths.ForBoInBox();

        Assert.Equal(paths.Settings, lane.Settings);
        Assert.Equal(paths.AgentKey, lane.AgentKey);
        Assert.Equal(paths.Logs, lane.Logs);
        Assert.Equal(@"C:\data\state\inbox", paths.Inbox);
        Assert.Equal(@"C:\data\state\boinbox\inbox", lane.Inbox);
        Assert.Equal(@"C:\data\state\boinbox\sent.txt", lane.SentLedger);
        Assert.Equal(@"C:\data\state\boinbox\status.json", lane.Status);
    }

    [Theory]
    [InlineData(@"\\10.5.48.2\XMLGateway\BOInBox", @"\\10.5.48.2\xmlgateway\boinbox\ ", true)]
    [InlineData(@"\\10.5.48.2\XMLGateway\BOInBox", @"\\10.5.48.2\XMLGateway\BOOutBox", false)]
    public void One_folder_written_two_ways_is_one_folder(string a, string b, bool same) =>
        Assert.Equal(same, ProcessorSettings.SameFolder(a, b));

    [Fact]
    public void Clear_cache_empties_both_folders_lists_and_leaves_files_still_to_send()
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        var lane = paths.ForBoInBox();
        Directory.CreateDirectory(lane.Inbox);
        Directory.CreateDirectory(lane.CollectedLedgers);
        File.WriteAllText(paths.SentLedger, "a\n");
        File.WriteAllText(lane.SentLedger, "b\n");
        File.WriteAllText(Path.Combine(lane.CollectedLedgers, "2026-12-25.txt"), "c\n");
        File.WriteAllText(Path.Combine(lane.Inbox, "ITT001.XML"), "<x/>");

        Assert.Equal(3, StateCache.Clear(paths).Files);

        Assert.False(File.Exists(lane.SentLedger));
        Assert.True(File.Exists(Path.Combine(lane.Inbox, "ITT001.XML")));
    }

    [Fact]
    public async Task Its_files_go_to_the_BOInBox_address()
    {
        var handler = new FakeHandler((_, _) => FakeHandler.Json(200, """{"ok":true,"staged":true,"duplicate":false,"business_date":null,"parse_error":""}"""));
        using var http = Http.Create("t/1", TimeSpan.FromSeconds(5), handler);

        var r = await new AgentUploader(http, new Uri("https://dinerobook.com"), "pak_TESTKEY_0123456789abcdef",
            ServerContract.BoInBoxUploadPath).UploadAsync("ITT001.XML", [1], CancellationToken.None);

        Assert.Equal(UploadVerdict.Accepted, r.Verdict);
        Assert.Equal("/api/v2/posimport/agent/upload-boinbox", handler.Requests.Single().Request.RequestUri!.AbsolutePath);
    }
}
