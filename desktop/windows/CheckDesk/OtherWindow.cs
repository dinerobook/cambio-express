using System.Diagnostics;
using System.Runtime.InteropServices;

namespace DineroBook.CheckDesk;

/// <summary>
/// A second start while Check Desk runs: it brings the open window to
/// the front. One that was closed but is still there (a scanner that
/// never answered could hold it) is ended, so the icon always opens
/// something.
/// </summary>
internal static class OtherWindow
{
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr window, int how);

    [DllImport("user32.dll")]
    private static extern bool IsIconic(IntPtr window);

    private const int Restore = 9; // SW_RESTORE

    /// <summary>True when this start may go on and open the window.</summary>
    /// <param name="alone">Whether the other one is gone by now.</param>
    public static bool MakeWay(Func<bool> alone, AppLog log)
    {
        var watch = Stopwatch.StartNew();
        while (!alone())
        {
            using var other = Find();
            if (other is null)
            {
                Thread.Sleep(200);
                if (watch.Elapsed > SecondStart.Patience) return false;
                continue;
            }
            var window = other.MainWindowHandle;
            switch (SecondStart.Next(window != IntPtr.Zero, other.Responding, watch.Elapsed))
            {
                case SecondStartStep.Show:
                    if (IsIconic(window)) ShowWindow(window, Restore);
                    SetForegroundWindow(window);
                    return false;
                case SecondStartStep.Wait:
                    Thread.Sleep(200);
                    break;
                case SecondStartStep.Ask:
                    var end = MessageBox.Show(
                        "Check Desk is open but does not answer. Close it and open it again?",
                        "DineroBook Check Desk", MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
                    if (end != DialogResult.Yes) return false;
                    End(other, "did not answer", log);
                    break;
                case SecondStartStep.Replace:
                    End(other, "had no window", log);
                    break;
            }
        }
        return true;
    }

    private static Process? Find()
    {
        using var me = Process.GetCurrentProcess();
        return Process.GetProcessesByName(me.ProcessName)
            .FirstOrDefault(p => p.Id != me.Id && p.SessionId == me.SessionId);
    }

    private static void End(Process other, string why, AppLog log)
    {
        log.Write($"start: ended the Check Desk that {why}");
        try
        {
            other.Kill();
            other.WaitForExit(5000);
        }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            // Gone by itself in the meantime.
        }
    }
}
