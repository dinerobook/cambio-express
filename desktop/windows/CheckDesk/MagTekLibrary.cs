using System.Runtime.InteropServices;
using System.Text;

namespace DineroBook.CheckDesk;

/// <summary>
/// MagTek's MTXMLMCR.dll, installed with the scanner's USB driver (the
/// same library the store's current check program uses). It is loaded
/// at the first call, on the thread that makes it.
/// </summary>
internal sealed class MagTekLibrary : IMagTekLibrary
{
    private const string Dll = ScannerLibrary.FileName;

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetDevice(uint context, StringBuilder name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICROpenDevice(string name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRCloseDevice(string name);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRDeviceConnect(
        string address, ushort port, uint accessType, string? proxy, string? proxyBypass);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRSetTimeout(uint milliseconds);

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
    private static extern uint MTMICRQueryInfo(
        string name, string section, StringBuilder data, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetValue(
        string docInfo, string section, string key, StringBuilder value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetIndexValue(
        string docInfo, string section, string key, uint index, StringBuilder value, ref uint length);

    [DllImport(Dll, CallingConvention = CallingConvention.StdCall, CharSet = CharSet.Ansi)]
    private static extern uint MTMICRGetImage(string name, string imageId, byte[] buffer, ref uint length);

    private const int NameSize = 128; // DEVICE_NAME_LEN
    private const int OptionsSize = 8192;
    private const int AnswerSize = 65536;
    private const int ValueSize = 1024;

    private const ushort HttpPort = 80;
    private const uint Direct = 1; // INTERNET_OPEN_TYPE_DIRECT

    // Only one is made (Program), so the library is looked up once for
    // the whole program.
    private static string _file = "found by Windows";

    public MagTekLibrary(string? configured)
    {
        NativeLibrary.SetDllImportResolver(typeof(MagTekLibrary).Assembly, (name, _, _) =>
        {
            if (name != Dll) return IntPtr.Zero;
            foreach (var file in ScannerLibrary.Candidates(configured,
            [
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetEnvironmentVariable("ProgramW6432") ?? "",
            ]))
            {
                // A 64-bit copy does not load here; the next one may.
                if (!NativeLibrary.TryLoad(file, out var handle)) continue;
                _file = file;
                return handle;
            }
            return IntPtr.Zero; // Windows' own search
        });
    }

    public string File => _file;

    public uint GetDevice(uint index, out string name)
    {
        var buffer = new StringBuilder(NameSize);
        var status = MTMICRGetDevice(index, buffer);
        name = buffer.ToString();
        return status;
    }

    public uint OpenDevice(string name) => MTMICROpenDevice(name);

    public void CloseDevice(string name) => MTMICRCloseDevice(name);

    public uint Connect(string address) => MTMICRDeviceConnect(address, HttpPort, Direct, null, null);

    public void SetTimeout(TimeSpan time) => MTMICRSetTimeout((uint)time.TotalMilliseconds);

    public string With(string options, string section, string key, string value, uint index = 0)
    {
        var buffer = new StringBuilder(options, OptionsSize);
        uint length = OptionsSize;
        if (index == 0) MTMICRSetValue(buffer, section, key, value, ref length);
        else MTMICRSetIndexValue(buffer, section, key, index, value, ref length);
        return buffer.ToString();
    }

    public uint ProcessCheck(string device, string options, out string answer)
    {
        var buffer = new StringBuilder(AnswerSize);
        uint length = AnswerSize;
        var status = MTMICRProcessCheck(device, options, buffer, ref length);
        answer = buffer.ToString();
        return status;
    }

    public uint QueryInfo(string device, string section, out string answer)
    {
        var buffer = new StringBuilder(AnswerSize);
        uint length = AnswerSize;
        var status = MTMICRQueryInfo(device, section, buffer, ref length);
        answer = buffer.ToString();
        return status;
    }

    public string Value(string answer, string section, string key, uint index = 0)
    {
        var buffer = new StringBuilder(ValueSize);
        uint length = ValueSize;
        var status = index == 0
            ? MTMICRGetValue(answer, section, key, buffer, ref length)
            : MTMICRGetIndexValue(answer, section, key, index, buffer, ref length);
        return status == ExcellaCodes.Ok ? buffer.ToString() : "";
    }

    public byte[]? Image(string device, string url, uint bytes)
    {
        var buffer = new byte[bytes];
        var length = bytes;
        if (MTMICRGetImage(device, url, buffer, ref length) != ExcellaCodes.Ok) return null;
        return length == bytes ? buffer : buffer[..(int)Math.Min(length, bytes)];
    }
}
