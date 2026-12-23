using System.Runtime.InteropServices;

namespace DineroBook.CheckDesk;

/// <summary>One extra line in the menu Windows opens from the icon in
/// the title bar (or Alt+Space), the only place outside the page.</summary>
internal static class WindowMenu
{
    public const int WmSysCommand = 0x0112;
    /// <summary>Ours: below 0xF000, and the low four bits are free as
    /// Windows uses them itself.</summary>
    public const int ScannerCheck = 0x0010;

    private const uint MfString = 0x0;
    private const uint MfSeparator = 0x800;

    [DllImport("user32.dll")]
    private static extern IntPtr GetSystemMenu(IntPtr window, bool revert);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool AppendMenu(IntPtr menu, uint flags, UIntPtr id, string? text);

    public static void Add(IntPtr window)
    {
        var menu = GetSystemMenu(window, false);
        AppendMenu(menu, MfSeparator, UIntPtr.Zero, null);
        AppendMenu(menu, MfString, ScannerCheck, "Scanner check…");
    }

    public static bool IsScannerCheck(Message m) =>
        m.Msg == WmSysCommand && ((int)(m.WParam.ToInt64() & 0xFFF0)) == ScannerCheck;
}
