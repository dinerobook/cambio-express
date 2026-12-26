namespace DineroBook.CheckDesk;

/// <summary>
/// The calls Check Desk makes to MagTek's MTXMLMCR.dll (Excella &amp;
/// Excella STX Windows API, MagTek 99875340, section 3). A status of 0
/// is success; <see cref="ExcellaCodes"/> names the others. Any call
/// can take as long as the scanner does, or never come back, so only
/// <see cref="ExcellaScanner"/>'s own thread makes them.
/// </summary>
public interface IMagTekLibrary
{
    /// <summary>The library file in use, for a person to read.</summary>
    string File { get; }

    /// <summary>The name of connection number <paramref name="index"/>
    /// (from 1) in MagTek's list, micrdev.ini.</summary>
    uint GetDevice(uint index, out string name);

    uint OpenDevice(string name);

    void CloseDevice(string name);

    /// <summary>Open the scanner at a network address, which is then
    /// its name. The Excella on USB is a small network of its own.</summary>
    uint Connect(string address);

    /// <summary>How long the calls below wait for the scanner.</summary>
    void SetTimeout(TimeSpan time);

    /// <summary><paramref name="options"/> with one more key; an index
    /// for the keys that count (ImageSide1, ImageSide2).</summary>
    string With(string options, string section, string key, string value, uint index = 0);

    /// <summary>Wait for a check and take it through.</summary>
    uint ProcessCheck(string device, string options, out string answer);

    /// <summary>What the scanner says about itself
    /// (DeviceCapabilities, DeviceStatus).</summary>
    uint QueryInfo(string device, string section, out string answer);

    /// <summary>One key out of an answer, or "".</summary>
    string Value(string answer, string section, string key, uint index = 0);

    byte[]? Image(string device, string url, uint bytes);
}
