using System.Collections.Concurrent;
using System.Diagnostics;
using DineroBook.CheckDesk;
using Xunit;

namespace CheckDesk.Tests;

// The scanner logic against a pretend MagTek library.
public sealed class ExcellaScannerTests : IDisposable
{
    private const uint NotFound = 6;
    private const uint NotAnswering = 8;
    private const uint TimedOut = 23;

    private sealed class FakeLibrary : IMagTekLibrary
    {
        /// <summary>MagTek's list, and what answers right now.</summary>
        public List<string> Listed { get; } = [];
        public ConcurrentDictionary<string, bool> Answering { get; } = new();
        public Dictionary<string, string> Says { get; } = new()
        {
            ["MachineType"] = "EXCELLASTX", ["UnitSerialNumber"] = "B12345", ["Firmware"] = "1.12",
        };
        public Func<uint> Look { get; set; } = () => 0;
        public Func<(uint Status, string Answer)> Process { get; set; } = () => (TimedOut, "");
        public Dictionary<string, string> Check { get; } = [];
        public ConcurrentQueue<string> Calls { get; } = new();
        public ConcurrentDictionary<int, bool> Threads { get; } = new();

        public string File => "fake.dll";

        private void Called(string call)
        {
            Calls.Enqueue(call);
            Threads[Environment.CurrentManagedThreadId] = true;
        }

        public uint GetDevice(uint index, out string name)
        {
            Called($"get {index}");
            var status = Look();
            name = index <= Listed.Count ? Listed[(int)index - 1] : "";
            return status != 0 ? status : name == "" ? NotFound : 0;
        }

        public uint OpenDevice(string name)
        {
            Called($"open {name}");
            return 0; // opening says nothing about a scanner being there
        }

        public void CloseDevice(string name) => Called($"close {name}");

        public uint Connect(string address)
        {
            Called($"connect {address}");
            return Answering.ContainsKey(address) ? 0 : 25u;
        }

        public void SetTimeout(TimeSpan time) => Called($"timeout {time.TotalSeconds}");

        public string With(string options, string section, string key, string value, uint index = 0) =>
            $"{options}{section}.{key}{(index == 0 ? "" : index)}={value};";

        public uint ProcessCheck(string device, string options, out string answer)
        {
            Called($"process {device} {options}");
            (var status, answer) = Process();
            return status;
        }

        public uint QueryInfo(string device, string section, out string answer)
        {
            Called($"query {device}");
            var there = Answering.ContainsKey(device);
            answer = there ? section : "";
            return there ? 0 : NotAnswering;
        }

        public string Value(string answer, string section, string key, uint index = 0)
        {
            Called("value");
            if (section == "DeviceCapabilities") return Says.GetValueOrDefault(key, "");
            return Check.GetValueOrDefault(index == 0 ? key : $"{key}{index}", "");
        }

        public byte[]? Image(string device, string url, uint bytes)
        {
            Called($"image {url} {bytes}");
            return new byte[bytes];
        }
    }

    private readonly string _folder = Directory.CreateTempSubdirectory("checkdesk").FullName;
    private readonly FakeLibrary _library = new();
    private IReadOnlyList<string> _pluggedIn = [];

    private readonly ExcellaTimes _quick = new()
    {
        Answer = TimeSpan.FromMilliseconds(200),
        Patience = TimeSpan.FromMilliseconds(300),
    };

    private ExcellaScanner Scanner(ExcellaTimes? times = null) =>
        new(_library, "MSR", new AppLog(_folder), () => _pluggedIn,
            times ?? new ExcellaTimes { Patience = TimeSpan.FromMilliseconds(300) });

    private string Log() => File.ReadAllText(Path.Combine(_folder, "app.log"));

    public void Dispose() => Directory.Delete(_folder, true);

    private void PutIn(string name)
    {
        _library.Listed.Add(name);
        _library.Answering[name] = true;
    }

    private void ACheck()
    {
        foreach (var (key, value) in new Dictionary<string, string>
        {
            ["ReturnCode"] = "0", ["MICRRaw"] = "T111000025T 4400123456U 0232",
            ["MICRTransit"] = "111000025", ["MICRAcct"] = "4400-123456", ["MICRSerNum"] = "0232",
            ["ImageURL1"] = "/front.jpg", ["ImageSize1"] = "3", ["ImageURL2"] = "/back.jpg", ["ImageSize2"] = "4",
        })
        {
            _library.Check[key] = value;
        }
        _library.Process = () => (0, "a check");
    }

    // ── Looking ─────────────────────────────────────────────────

    [Fact]
    public async Task It_says_which_scanner_it_found()
    {
        PutIn("EXCELLA_USB");
        var info = await Scanner().LookAsync();
        Assert.True(info.Ready);
        Assert.Equal("MagTek Excella STX", info.Model);
        Assert.Equal("B12345", info.Serial);
        Assert.Equal("1.12", info.Firmware);
        Assert.Contains("EXCELLA_USB", info.Detail);
    }

    [Theory]
    [InlineData("EXCELLA", "MagTek Excella")]
    [InlineData("ImageSafe", "MagTek ImageSafe")]
    [InlineData("", "MagTek scanner")]
    public async Task Other_models_have_their_own_name(string says, string model)
    {
        PutIn("EXCELLA_USB");
        _library.Says["MachineType"] = says;
        Assert.Equal(model, (await Scanner().LookAsync()).Model);
    }

    // The owner's first try: only the first name was asked, and it was
    // not the scanner on the desk.
    [Fact]
    public async Task Every_connection_in_the_list_is_tried_usb_first()
    {
        _library.Listed.AddRange(["EXCELLA_ETHERNET", "MICRIMAGE", "EXCELLA_USB"]);
        _library.Answering["MICRIMAGE"] = true;
        Assert.True((await Scanner().LookAsync()).Ready);
        Assert.Equal(["open EXCELLA_USB", "close EXCELLA_USB", "open EXCELLA_ETHERNET", "close EXCELLA_ETHERNET",
            "open MICRIMAGE"], _library.Calls.Where(c => c.StartsWith("open") || c.StartsWith("close")));
    }

    [Fact]
    public async Task The_usual_usb_address_is_tried_when_the_list_has_nothing()
    {
        _library.Answering[ExcellaScanner.UsbAddress] = true;
        Assert.True((await Scanner().LookAsync()).Ready);
        Assert.Contains("connect 192.168.10.100", _library.Calls);
    }

    [Fact]
    public async Task Nothing_plugged_in_is_not_found()
    {
        _library.Listed.Add("EXCELLA_USB");
        var info = await Scanner().LookAsync();
        Assert.False(info.Ready);
        Assert.Equal(ScannerProblems.NotFound, info.Problem);
        Assert.Contains("EXCELLA_USB (8, device not responding)", info.Detail);
        Assert.Contains("Windows sees no MagTek device on USB.", info.Detail);
    }

    [Fact]
    public async Task Plugged_in_but_silent_is_no_answer()
    {
        _pluggedIn = ["Excella Check Scanner"];
        var info = await Scanner().LookAsync();
        Assert.Equal(ScannerProblems.NoAnswer, info.Problem);
        Assert.Contains("Excella Check Scanner", info.Detail);
    }

    [Fact]
    public async Task Without_the_library_it_says_the_driver_is_missing()
    {
        _library.Look = () => throw new DllNotFoundException();
        Assert.Equal(ScannerProblems.NoDriver, (await Scanner().LookAsync()).Problem);
    }

    [Fact]
    public async Task A_library_that_does_not_load_is_a_bad_driver()
    {
        _library.Look = () => throw new BadImageFormatException("64 bit");
        Assert.Equal(ScannerProblems.BadDriver, (await Scanner().LookAsync()).Problem);
    }

    [Fact]
    public async Task An_unplugged_scanner_is_noticed_and_found_again()
    {
        PutIn("EXCELLA_USB");
        var scanner = Scanner();
        Assert.True((await scanner.LookAsync()).Ready);
        _library.Answering.Clear();
        Assert.False((await scanner.LookAsync()).Ready);
        _library.Answering["EXCELLA_USB"] = true;
        Assert.True((await scanner.LookAsync()).Ready);
    }

    [Fact]
    public async Task The_log_gets_a_line_only_when_something_changes()
    {
        PutIn("EXCELLA_USB");
        var scanner = Scanner();
        await scanner.LookAsync();
        await scanner.LookAsync();
        Assert.Single(Log().Split('\n'), line => line.Contains("ready"));
    }

    // The owner's second problem: a library that never comes back held
    // up everything, also closing the window.
    [Fact]
    public async Task A_library_that_never_answers_holds_up_nothing()
    {
        var scanner = new ExcellaScanner(new StuckLibrary(), "MSR", new AppLog(_folder), times: _quick);
        var watch = Stopwatch.StartNew();
        Assert.Equal(ScannerProblems.Looking, (await scanner.LookAsync()).Problem);
        Assert.Equal(ScannerProblems.Looking, (await scanner.LookAsync()).Problem);
        using var stop = new CancellationTokenSource(100);
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => scanner.ScanAsync(stop.Token));
        scanner.Dispose();
        scanner.Dispose();
        Assert.True(watch.Elapsed < TimeSpan.FromSeconds(5), $"took {watch.Elapsed}");
    }

    [Fact]
    public async Task Every_call_is_made_from_one_thread()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        var scanner = Scanner();
        await Task.WhenAll(Enumerable.Range(0, 5).Select(_ => Task.Run(scanner.LookAsync)));
        await scanner.ScanAsync(default);
        scanner.Dispose();
        Assert.Single(_library.Threads);
        Assert.Contains("close EXCELLA_USB", _library.Calls);
    }

    // ── Scanning ────────────────────────────────────────────────

    [Fact]
    public async Task A_check_gives_its_numbers_and_both_pictures()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        var check = await Scanner().ScanAsync(default);
        Assert.Equal("111000025", check.Routing);
        Assert.Equal("4400123456", check.Account);
        Assert.Equal("232", check.Number);
        Assert.Null(check.AmountCents);
        Assert.Equal(3, check.Front!.Length);
        Assert.Equal(4, check.Back!.Length);
        Assert.DoesNotContain("4400", Log());
        Assert.DoesNotContain("111000025", Log());
    }

    [Fact]
    public async Task It_waits_for_the_check_longer_than_the_library_does_by_itself()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        await Scanner().ScanAsync(default);
        Assert.Contains("timeout 30", _library.Calls);
        var process = Assert.Single(_library.Calls, c => c.StartsWith("process"));
        Assert.Contains("ProcessOptions.DocFeed=MSR;ProcessOptions.DocFeedTimeout=8;", process);
    }

    [Fact]
    public async Task It_asks_again_until_a_check_comes()
    {
        PutIn("EXCELLA_USB");
        var waits = 0;
        ACheck();
        _library.Process = () => ++waits < 3 ? (TimedOut, "") : (0u, "a check");
        Assert.Equal("232", (await Scanner(new ExcellaTimes()).ScanAsync(default)).Number);
        Assert.Equal(3, waits);
    }

    [Fact]
    public async Task No_check_within_the_time_is_no_check()
    {
        PutIn("EXCELLA_USB");
        _library.Process = () =>
        {
            Thread.Sleep(20);
            return (TimedOut, "");
        };
        var error = await Assert.ThrowsAsync<ScannerException>(() => Scanner().ScanAsync(default));
        Assert.Equal(ScanErrors.NoCheck, error.Code);
    }

    [Theory]
    [InlineData("204", ScanErrors.Jam)]
    [InlineData("201", ScanErrors.Failed)]
    public async Task A_document_that_did_not_go_through_ends_the_scan(string code, string error)
    {
        PutIn("EXCELLA_USB");
        ACheck();
        _library.Check["ReturnCode"] = code;
        Assert.Equal(error, (await Assert.ThrowsAsync<ScannerException>(() => Scanner().ScanAsync(default))).Code);
    }

    [Fact]
    public async Task No_line_on_the_check_is_failed()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        _library.Check["MICRRaw"] = "";
        _library.Check["MICRDecode"] = "NONE";
        Assert.Equal(ScanErrors.Failed,
            (await Assert.ThrowsAsync<ScannerException>(() => Scanner().ScanAsync(default))).Code);
    }

    [Fact]
    public async Task Scanning_without_a_scanner_is_not_connected()
    {
        Assert.Equal(ScanErrors.NotConnected,
            (await Assert.ThrowsAsync<ScannerException>(() => Scanner().ScanAsync(default))).Code);
        _library.Look = () => throw new DllNotFoundException();
        Assert.Equal(ScanErrors.NotConnected,
            (await Assert.ThrowsAsync<ScannerException>(() => Scanner().ScanAsync(default))).Code);
    }

    [Fact]
    public async Task A_scanner_lost_while_waiting_is_opened_again_for_the_next_check()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        var good = _library.Process;
        _library.Process = () => (NotAnswering, "");
        var scanner = Scanner();
        Assert.Equal(ScanErrors.NotConnected,
            (await Assert.ThrowsAsync<ScannerException>(() => scanner.ScanAsync(default))).Code);
        _library.Process = good;
        Assert.Equal("232", (await scanner.ScanAsync(default)).Number);
        Assert.Equal(2, _library.Calls.Count(c => c == "open EXCELLA_USB"));
    }

    // Stop, then Enter again at once: the scanner is still in its first
    // wait, and the check it takes belongs to the second scan.
    [Fact]
    public async Task A_check_put_in_right_after_stop_is_not_lost()
    {
        PutIn("EXCELLA_USB");
        ACheck();
        using var feeding = new ManualResetEventSlim();
        using var check = new ManualResetEventSlim();
        _library.Process = () =>
        {
            feeding.Set();
            check.Wait();
            return (0, "a check");
        };
        var scanner = Scanner(new ExcellaTimes());
        using var stop = new CancellationTokenSource();
        var first = scanner.ScanAsync(stop.Token);
        feeding.Wait();
        stop.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => first);
        var second = scanner.ScanAsync(default);
        check.Set();
        Assert.Equal("232", (await second).Number);
        Assert.Single(_library.Calls, c => c.StartsWith("process"));
    }

    [Fact]
    public async Task While_it_waits_for_a_check_it_still_says_ready()
    {
        PutIn("EXCELLA_USB");
        using var feeding = new ManualResetEventSlim();
        using var check = new ManualResetEventSlim();
        _library.Process = () =>
        {
            feeding.Set();
            check.Wait();
            return (TimedOut, "");
        };
        var scanner = Scanner();
        Assert.True((await scanner.LookAsync()).Ready);
        using var stop = new CancellationTokenSource();
        var scan = scanner.ScanAsync(stop.Token);
        feeding.Wait();
        Assert.True((await scanner.LookAsync()).Ready);
        stop.Cancel();
        check.Set();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => scan);
    }
}
