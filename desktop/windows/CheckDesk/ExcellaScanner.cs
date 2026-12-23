using System.Runtime.InteropServices;
using System.Text;

namespace DineroBook.CheckDesk;

/// <summary>
/// The MagTek Excella through MagTek's MTXMLMCR.dll (installed with the
/// scanner's USB driver, the same library the store's current check
/// program uses). Excella &amp; Excella STX Windows API, MagTek
/// 99875340: open the first device, build ProcessOptions and
/// ImageOptions, MTMICRProcessCheck waits for the check, then read the
/// DocInfo MICR keys and fetch the two pictures by their ImageURL.
/// Only one program can hold the scanner: close the old check program
/// first.
/// </summary>
internal sealed class ExcellaScanner : IScanner, IDisposable
{
    private const string Dll = ScannerLibrary.FileName;
    private const uint Ok = ExcellaCodes.Ok;

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetDevice(uint context, StringBuilder name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICROpenDevice(string name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRCloseDevice(string name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRSetValue(
        StringBuilder options, string section, string key, string value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRSetIndexValue(
        StringBuilder options, string section, string key, uint index, string value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRProcessCheck(
        string name, string options, StringBuilder docInfo, ref uint docInfoSize);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetValue(
        string docInfo, string section, string key, StringBuilder value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetIndexValue(
        string docInfo, string section, string key, uint index, StringBuilder value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetImage(string name, string imageId, byte[] buffer, ref uint length);

    private const int OptionsSize = 8192;
    private const int DocInfoSize = 65536;

    private readonly string _docFeed;
    private readonly object _lock = new();
    private readonly AppLog _log;
    private string? _device;
    private string _said = "";

    // Only one ExcellaScanner is made (Program), so the library is
    // looked up once for the whole program.
    private static string _library = "found by Windows";

    public ExcellaScanner(string docFeed, string? library, AppLog log)
    {
        _docFeed = docFeed;
        _log = log;
        NativeLibrary.SetDllImportResolver(typeof(ExcellaScanner).Assembly, (name, _, _) =>
        {
            if (name != Dll) return IntPtr.Zero;
            foreach (var file in ScannerLibrary.Candidates(library,
            [
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetEnvironmentVariable("ProgramW6432") ?? "",
            ]))
            {
                // A 64-bit copy does not load here; the next one may.
                if (!NativeLibrary.TryLoad(file, out var handle)) continue;
                _library = file;
                return handle;
            }
            return IntPtr.Zero; // Windows' own search
        });
    }

    public Task<bool> IsReadyAsync() => Task.Run(() =>
    {
        lock (_lock)
        {
            var (ready, text) = Look();
            // The page asks often; only a change is worth a line.
            if (text != _said) _log.Write($"scanner: {text}");
            _said = text;
            return ready;
        }
    });

    public Task<string> DescribeAsync() => Task.Run(() =>
    {
        // A scan waiting for a check holds the scanner.
        if (!Monitor.TryEnter(_lock, TimeSpan.FromSeconds(3)))
        {
            return "The scanner is waiting for a check. Stop the scan and look again.";
        }
        try
        {
            return Look().Text;
        }
        finally
        {
            Monitor.Exit(_lock);
        }
    });

    private (bool Ready, string Text) Look()
    {
        try
        {
            return Open() is { } device
                ? (true, $"Scanner ready: {device}. MagTek library: {_library}.")
                : (false, $"MagTek library: {_library}. No scanner answered (status {_status}). "
                    + "Check the USB cable and power, and close any other check program.");
        }
        catch (DllNotFoundException)
        {
            return (false, $"MagTek's library ({Dll}) is not on this computer. "
                + "Install MagTek's Excella driver and API.");
        }
        catch (Exception e) when (e is EntryPointNotFoundException or BadImageFormatException)
        {
            return (false, $"MagTek's library ({_library}) cannot be used: {e.Message}");
        }
    }

    public Task<ScanResult> ScanAsync(CancellationToken cancel) => Task.Run(() =>
    {
        lock (_lock)
        {
            string device;
            try
            {
                device = Open() ?? throw new ScannerException(ScanErrors.NotConnected);
            }
            catch (Exception e) when (e is DllNotFoundException or EntryPointNotFoundException or BadImageFormatException)
            {
                throw new ScannerException(ScanErrors.NotConnected, e.Message);
            }
            cancel.ThrowIfCancellationRequested();

            var options = new StringBuilder(OptionsSize);
            Set(options, "ProcessOptions", "DocFeed", _docFeed);
            Set(options, "ProcessOptions", "ReadMICR", "E13B");
            Set(options, "ImageOptions", "Number", "2");
            for (uint side = 1; side <= 2; side++)
            {
                SetIndex(options, "ImageOptions", "ImageColor", side, "GRAY8");
                SetIndex(options, "ImageOptions", "Resolution", side, "200X200");
                SetIndex(options, "ImageOptions", "Compression", side, "JPEG");
                SetIndex(options, "ImageOptions", "FileType", side, "JPG");
                SetIndex(options, "ImageOptions", "ImageSide", side, side == 1 ? "FRONT" : "BACK");
            }

            var doc = new StringBuilder(DocInfoSize);
            uint docSize = DocInfoSize;
            var status = MTMICRProcessCheck(device, options.ToString(), doc, ref docSize);
            if (status != Ok)
            {
                // A lost connection needs the device opened again.
                Close();
                _log.Write($"scan: MTMICRProcessCheck returned {status}");
                throw new ScannerException(ExcellaCodes.FromCall(status), $"MTMICRProcessCheck returned {status}");
            }
            var info = doc.ToString();

            // The call can succeed while the document did not.
            var code = Get(info, "CommandStatus", "ReturnCode");
            if (ExcellaCodes.FromDocument(code) is { } problem)
            {
                _log.Write($"scan: scanner code {code} {Get(info, "CommandStatus", "ReturnMsg")}");
                throw new ScannerException(problem, $"Scanner code {code}");
            }

            var raw = Get(info, "DocInfo", "MICRRaw");
            var decode = Get(info, "DocInfo", "MICRDecode");
            if (raw.Trim() == "" && decode.Equals("NONE", StringComparison.OrdinalIgnoreCase))
            {
                _log.Write("scan: no MICR line read");
                throw new ScannerException(ScanErrors.Failed, "No MICR line on the check (upside down?)");
            }
            var amount = Digits(Get(info, "DocInfo", "MICRAmt"));
            var result = new ScanResult(
                raw.Trim(),
                Digits(Get(info, "DocInfo", "MICRTransit")),
                Digits(Get(info, "DocInfo", "MICRAcct")),
                Digits(Get(info, "DocInfo", "MICRSerNum")).TrimStart('0'),
                amount == "" ? null : long.Parse(amount),
                Image(device, info, 1),
                Image(device, info, 2));
            _log.Write("scan: read"
                + $", routing {Got(result.Routing)}, account {Got(result.Account)}, number {Got(result.Number)}"
                + $", front {result.Front?.Length ?? 0} bytes, back {result.Back?.Length ?? 0} bytes");
            return result;
        }
    });

    private static string Got(string value) => value == "" ? "no" : "yes";

    private uint _status;

    private string? Open()
    {
        if (_device is not null) return _device;
        var name = new StringBuilder(128);
        _status = MTMICRGetDevice(1, name);
        if (_status != Ok || name.Length == 0) return null;
        _status = MTMICROpenDevice(name.ToString());
        if (_status != Ok) return null;
        _device = name.ToString();
        return _device;
    }

    private void Close()
    {
        if (_device is null) return;
        try
        {
            MTMICRCloseDevice(_device);
        }
        catch (Exception)
        {
            // Closing a device that is already gone changes nothing.
        }
        _device = null;
    }

    private static void Set(StringBuilder options, string section, string key, string value)
    {
        uint length = OptionsSize;
        MTMICRSetValue(options, section, key, value, ref length);
    }

    private static void SetIndex(StringBuilder options, string section, string key, uint index, string value)
    {
        uint length = OptionsSize;
        MTMICRSetIndexValue(options, section, key, index, value, ref length);
    }

    private static string Get(string info, string section, string key)
    {
        var value = new StringBuilder(1024);
        uint length = 1024;
        return MTMICRGetValue(info, section, key, value, ref length) == Ok ? value.ToString() : "";
    }

    private static byte[]? Image(string device, string info, uint index)
    {
        var url = new StringBuilder(1024);
        uint urlLength = 1024;
        if (MTMICRGetIndexValue(info, "ImageInfo", "ImageURL", index, url, ref urlLength) != Ok) return null;
        var size = new StringBuilder(32);
        uint sizeLength = 32;
        if (MTMICRGetIndexValue(info, "ImageInfo", "ImageSize", index, size, ref sizeLength) != Ok) return null;
        if (!uint.TryParse(size.ToString(), out var bytes) || bytes == 0 || bytes > 20_000_000) return null;
        var buffer = new byte[bytes];
        var length = bytes;
        if (MTMICRGetImage(device, url.ToString(), buffer, ref length) != Ok) return null;
        return length == bytes ? buffer : buffer[..(int)Math.Min(length, bytes)];
    }

    private static string Digits(string text) => new(text.Where(char.IsAsciiDigit).ToArray());

    public void Dispose()
    {
        lock (_lock) Close();
    }
}
