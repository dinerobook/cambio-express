using System.Text;

namespace DineroBook.CheckDesk;

/// <summary>How long the scanner gets. Only the tests change these.</summary>
public sealed record ExcellaTimes
{
    /// <summary>What a page waits for "is it there?".</summary>
    public TimeSpan Answer { get; init; } = TimeSpan.FromSeconds(4);
    /// <summary>What the library waits for a short question.</summary>
    public TimeSpan Question { get; init; } = TimeSpan.FromSeconds(5);
    /// <summary>One wait for a check inside the scanner. Short, so
    /// "Stop" and closing the window are soon done.</summary>
    public TimeSpan Feed { get; init; } = TimeSpan.FromSeconds(8);
    /// <summary>What the library waits for that and for the check to go
    /// through. Its own 5 seconds would give up before the cashier has
    /// the check in the slot; MagTek recommends 30.</summary>
    public TimeSpan Process { get; init; } = TimeSpan.FromSeconds(30);
    /// <summary>What the cashier gets to put the check in.</summary>
    public TimeSpan Patience { get; init; } = TimeSpan.FromSeconds(60);
}

/// <summary>
/// The MagTek Excella and Excella STX. Every connection in MagTek's
/// list is tried (the first is often a network scanner that is not
/// there), then the address a USB Excella has by itself. A scan asks
/// for a check in short waits until one comes, the cashier stops or a
/// minute is over. Only one program can hold the scanner: close the
/// old check program first.
/// </summary>
public sealed class ExcellaScanner : IScanner, IDisposable
{
    /// <summary>Where a USB Excella answers out of the box.</summary>
    public const string UsbAddress = "192.168.10.100";

    private const uint MostDevices = 32;

    private readonly IMagTekLibrary _library;
    private readonly string _docFeed;
    private readonly AppLog _log;
    private readonly ExcellaTimes _times;
    private readonly Func<IReadOnlyList<string>> _pluggedIn;
    private readonly WorkThread _thread = new("scanner");
    private readonly object _lock = new();

    // The one look and the one wait for a check that are going on; a
    // second question joins them instead of queueing up behind.
    private Task<ScannerInfo>? _look;
    private Task<ScanResult>? _feed;
    private int _waiting;
    private DateTime _until;
    private bool _closed;
    private ScannerInfo _last = new(false, ScannerProblems.Looking);

    // Only on the scanner's thread.
    private string? _device;
    private string _about = ""; // what it said about itself
    private string _said = "";

    /// <param name="pluggedIn">The MagTek devices Windows sees on USB,
    /// by name.</param>
    public ExcellaScanner(
        IMagTekLibrary library, string docFeed, AppLog log,
        Func<IReadOnlyList<string>>? pluggedIn = null, ExcellaTimes? times = null)
    {
        _library = library;
        _docFeed = docFeed;
        _log = log;
        _pluggedIn = pluggedIn ?? (() => []);
        _times = times ?? new ExcellaTimes();
    }

    public async Task<ScannerInfo> LookAsync()
    {
        Task<ScannerInfo> look;
        lock (_lock)
        {
            // A scanner waiting for a check is there, and busy.
            if (_feed is { IsCompleted: false } && _last.Ready) return _last;
            if (_look is null or { IsCompleted: true }) _look = _thread.Run(Look);
            look = _look;
        }
        if (await Task.WhenAny(look, Task.Delay(_times.Answer)) == look) return await look;
        return new ScannerInfo(false, ScannerProblems.Looking,
            Detail: $"MagTek library: {_library.File}. The scanner has not answered yet. "
                + "Turn it off and on, close any other check program, and look again.");
    }

    public async Task<ScanResult> ScanAsync(CancellationToken cancel)
    {
        while (true)
        {
            cancel.ThrowIfCancellationRequested();
            Task<ScanResult> feed;
            bool mine;
            lock (_lock)
            {
                _until = DateTime.UtcNow + _times.Patience;
                // After "Stop" the scanner may still wait a few seconds.
                // Scanning again takes that wait over, so a check put in
                // right away is not lost.
                mine = _feed is null or { IsCompleted: true };
                if (mine) _feed = _thread.Run(Feed);
                feed = _feed!;
                _waiting++;
            }
            try
            {
                return await feed.WaitAsync(cancel);
            }
            catch (ScannerException e) when (!mine && e.Code == ScanErrors.NoCheck)
            {
                // It ended just as this scan came: start its own.
            }
            finally
            {
                lock (_lock) _waiting--;
            }
        }
    }

    /// <summary>Let go of the scanner. Never waits for it: a call that
    /// hangs is left behind.</summary>
    public void Dispose()
    {
        lock (_lock)
        {
            if (_closed) return;
            _closed = true;
        }
        _thread.Run(() =>
        {
            Close();
            return true;
        }).Wait(TimeSpan.FromSeconds(1));
    }

    // ── On the scanner's thread ─────────────────────────────────

    private ScannerInfo Look()
    {
        var info = LookNow();
        // The page asks often; only a change is worth a line.
        if (info.Detail != _said) _log.Write($"scanner: {info.Detail}");
        _said = info.Detail;
        lock (_lock) _last = info;
        return info;
    }

    private ScannerInfo LookNow()
    {
        try
        {
            _library.SetTimeout(_times.Question);
            // One that was unplugged or turned off is looked for again.
            if (_device is not null && ExcellaCodes.IsLost(Ask(_device))) Close();
            var tried = new StringBuilder();
            if (Open(tried) is null) return Missing(tried.ToString());
            string Says(string key) => _about == "" ? "" : _library.Value(_about, "DeviceCapabilities", key).Trim();
            var model = Model(Says("MachineType"));
            var serial = Says("UnitSerialNumber");
            var firmware = Says("Firmware");
            return new ScannerInfo(true, "", model, serial, firmware,
                $"{model} ready: {_device}, serial number {Or(serial)}, firmware {Or(firmware)}. "
                + $"MagTek library: {_library.File}.");
        }
        catch (DllNotFoundException)
        {
            return new ScannerInfo(false, ScannerProblems.NoDriver,
                Detail: $"MagTek's library ({ScannerLibrary.FileName}) is not on this computer. "
                    + $"Install MagTek's Excella driver. {PluggedIn()}");
        }
        catch (Exception e) when (e is EntryPointNotFoundException or BadImageFormatException)
        {
            return new ScannerInfo(false, ScannerProblems.BadDriver,
                Detail: $"MagTek's library ({_library.File}) cannot be used: {e.Message}");
        }
    }

    private ScannerInfo Missing(string tried)
    {
        var plugged = _pluggedIn();
        return new ScannerInfo(false,
            plugged.Count == 0 ? ScannerProblems.NotFound : ScannerProblems.NoAnswer,
            Detail: $"No scanner answered. Tried {tried}. {PluggedIn(plugged)} "
                + $"MagTek library: {_library.File}. "
                + "Check the USB cable and power, and close any other check program.");
    }

    private string PluggedIn(IReadOnlyList<string>? devices = null)
    {
        devices ??= _pluggedIn();
        return devices.Count == 0
            ? "Windows sees no MagTek device on USB."
            : $"Windows sees on USB: {string.Join(", ", devices)}.";
    }

    private static string Or(string text) => text == "" ? "unknown" : text;

    private static string Model(string machine) => machine.ToUpperInvariant() switch
    {
        "EXCELLA" => "MagTek Excella",
        "EXCELLASTX" => "MagTek Excella STX",
        "" => "MagTek scanner",
        _ => $"MagTek {machine}",
    };

    private uint Ask(string device) =>
        _library.QueryInfo(device, "DeviceCapabilities", out _about);

    private string? Open(StringBuilder? tried = null)
    {
        if (_device is not null) return _device;
        var names = new List<string>();
        for (uint i = 1; i <= MostDevices; i++)
        {
            if (_library.GetDevice(i, out var name) != ExcellaCodes.Ok || name == "") break;
            names.Add(name);
        }
        // USB first: a network scanner that is not there takes long to
        // say so.
        foreach (var name in names.OrderByDescending(n => n.Contains("USB", StringComparison.OrdinalIgnoreCase)))
        {
            if (Took(name, _library.OpenDevice(name), tried)) return _device;
        }
        if (!names.Contains(UsbAddress) && Took(UsbAddress, _library.Connect(UsbAddress), tried)) return _device;
        return null;
    }

    /// <summary>An opened connection counts only when a scanner answers
    /// on it.</summary>
    private bool Took(string name, uint status, StringBuilder? tried)
    {
        if (status == ExcellaCodes.Ok)
        {
            _device = name;
            status = Ask(name);
            if (!ExcellaCodes.IsLost(status)) return true;
            Close();
        }
        tried?.Append(tried.Length == 0 ? "" : "; ").Append($"{name} ({ExcellaCodes.Describe(status)})");
        return false;
    }

    private void Close()
    {
        if (_device is null) return;
        try
        {
            _library.CloseDevice(_device);
        }
        catch (Exception)
        {
            // Closing a device that is already gone changes nothing.
        }
        _device = null;
    }

    private ScanResult Feed()
    {
        string device;
        try
        {
            _library.SetTimeout(_times.Question);
            device = Open() ?? throw Gone("No scanner answered");
        }
        catch (Exception e) when (e is DllNotFoundException or EntryPointNotFoundException or BadImageFormatException)
        {
            throw Gone(e.Message);
        }
        _library.SetTimeout(_times.Process);
        var options = Options();
        while (true)
        {
            lock (_lock)
            {
                if (_waiting == 0 || _closed || DateTime.UtcNow >= _until)
                {
                    throw new ScannerException(ScanErrors.NoCheck);
                }
            }
            if (Take(device, options) is { } result) return result;
        }
    }

    private ScannerException Gone(string why)
    {
        lock (_lock) _last = new ScannerInfo(false, ScannerProblems.Looking);
        return new ScannerException(ScanErrors.NotConnected, why);
    }

    /// <summary>One wait for a check; null when none came.</summary>
    private ScanResult? Take(string device, string options)
    {
        var status = _library.ProcessCheck(device, options, out var info);
        if (status != ExcellaCodes.Ok)
        {
            var error = ExcellaCodes.FromCall(status);
            if (error == ScanErrors.NoCheck) return null;
            _log.Write($"scan: the library said {ExcellaCodes.Describe(status)}");
            // The device has to be opened again after this.
            Close();
            if (error == ScanErrors.NotConnected) throw Gone($"Library status {status}");
            throw new ScannerException(error, $"Library status {status}");
        }

        // The call can succeed while the document did not.
        var code = _library.Value(info, "CommandStatus", "ReturnCode");
        if (ExcellaCodes.FromDocument(code) is { } problem)
        {
            if (problem == ScanErrors.NoCheck) return null;
            _log.Write($"scan: scanner code {code} {_library.Value(info, "CommandStatus", "ReturnMsg")}");
            throw new ScannerException(problem, $"Scanner code {code}");
        }

        string Doc(string key) => _library.Value(info, "DocInfo", key);
        var raw = Doc("MICRRaw").Trim();
        if (raw == "" && Doc("MICRDecode").Equals("NONE", StringComparison.OrdinalIgnoreCase))
        {
            _log.Write("scan: no MICR line read");
            throw new ScannerException(ScanErrors.Failed, "No MICR line on the check (upside down?)");
        }
        var result = new ScanResult(
            raw,
            Digits(Doc("MICRTransit")),
            Digits(Doc("MICRAcct")),
            Digits(Doc("MICRSerNum")).TrimStart('0'),
            long.TryParse(Digits(Doc("MICRAmt")), out var cents) ? cents : null,
            Picture(device, info, 1),
            Picture(device, info, 2));
        _log.Write("scan: read"
            + $", routing {Got(result.Routing)}, account {Got(result.Account)}, number {Got(result.Number)}"
            + $", front {result.Front?.Length ?? 0} bytes, back {result.Back?.Length ?? 0} bytes");
        return result;
    }

    private string Options()
    {
        var options = "";
        void Set(string section, string key, string value, uint index = 0) =>
            options = _library.With(options, section, key, value, index);

        Set("ProcessOptions", "DocFeed", _docFeed);
        Set("ProcessOptions", "DocFeedTimeout", ((int)Math.Ceiling(_times.Feed.TotalSeconds)).ToString());
        Set("ProcessOptions", "ReadMICR", "E13B");
        Set("ImageOptions", "Number", "2");
        for (uint side = 1; side <= 2; side++)
        {
            Set("ImageOptions", "ImageColor", "GRAY8", side);
            Set("ImageOptions", "Resolution", "200X200", side);
            Set("ImageOptions", "Compression", "JPEG", side);
            Set("ImageOptions", "FileType", "JPG", side);
            Set("ImageOptions", "ImageSide", side == 1 ? "FRONT" : "BACK", side);
        }
        return options;
    }

    private byte[]? Picture(string device, string info, uint index)
    {
        var url = _library.Value(info, "ImageInfo", "ImageURL", index);
        if (url == "" || !uint.TryParse(_library.Value(info, "ImageInfo", "ImageSize", index), out var bytes)) return null;
        return bytes is 0 or > 20_000_000 ? null : _library.Image(device, url, bytes);
    }

    private static string Got(string value) => value == "" ? "no" : "yes";

    private static string Digits(string text) => new(text.Where(char.IsAsciiDigit).ToArray());
}
