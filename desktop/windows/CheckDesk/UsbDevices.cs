using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace DineroBook.CheckDesk;

/// <summary>What MagTek has plugged in to this computer, whether or not
/// its driver works: it tells "no cable" from "does not answer".</summary>
internal static class UsbDevices
{
    private const string MagTek = @"USB\VID_0801";
    private const uint OnlyUsb = 0x1; // CM_GETIDLIST_FILTER_ENUMERATOR
    private const uint OnlyPresent = 0x100; // CM_GETIDLIST_FILTER_PRESENT

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
    private static extern uint CM_Get_Device_ID_List_SizeW(out uint length, string filter, uint flags);

    [DllImport("cfgmgr32.dll", CharSet = CharSet.Unicode)]
    private static extern uint CM_Get_Device_ID_ListW(string filter, [Out] char[] list, uint length, uint flags);

    public static IReadOnlyList<string> MagTekNames()
    {
        try
        {
            if (CM_Get_Device_ID_List_SizeW(out var length, "USB", OnlyUsb | OnlyPresent) != 0) return [];
            var list = new char[length];
            if (CM_Get_Device_ID_ListW("USB", list, length, OnlyUsb | OnlyPresent) != 0) return [];
            return new string(list)
                .Split('\0', StringSplitOptions.RemoveEmptyEntries)
                .Where(id => id.StartsWith(MagTek, StringComparison.OrdinalIgnoreCase))
                .Select(NameOf)
                .Distinct()
                .ToList();
        }
        catch (Exception e) when (e is DllNotFoundException or EntryPointNotFoundException)
        {
            return [];
        }
    }

    /// <summary>The name Device Manager shows, else the plain id.</summary>
    private static string NameOf(string id)
    {
        try
        {
            using var key = Registry.LocalMachine.OpenSubKey($@"SYSTEM\CurrentControlSet\Enum\{id}");
            // "@oem12.inf,%name%;MagTek Excella": the words are last.
            var text = (key?.GetValue("FriendlyName") ?? key?.GetValue("DeviceDesc")) as string;
            var name = text?[(text.LastIndexOf(';') + 1)..].Trim();
            if (!string.IsNullOrEmpty(name)) return name;
        }
        catch (Exception e) when (e is System.Security.SecurityException or UnauthorizedAccessException or IOException)
        {
            // Not readable here: the id says enough.
        }
        var parts = id.Split('\\');
        return parts.Length > 1 ? parts[1] : id;
    }
}
