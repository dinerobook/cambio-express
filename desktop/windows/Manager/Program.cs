using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using DineroBook.Processor;

namespace DineroBook.Manager;

internal static class Program
{
    /// <summary>
    /// DineroBookManager.exe [--data-dir C:\some\test\folder]
    /// <para>--data-dir points the Manager at a test folder instead of
    /// %ProgramData%\DineroBook\Processor (use the same one for
    /// DineroBookProcessor.exe --console).</para>
    /// <para>The copy in Program Files, opened without administrator rights,
    /// starts itself again through the no-prompt task when Install / Update
    /// made one (<see cref="NoPromptLaunch"/>); the task passes
    /// <c>--from-task</c>, so that one never goes round again.</para>
    /// </summary>
    [STAThread]
    private static void Main(string[] args)
    {
        if (args.Length == 0 && !Elevation.IsElevated && IsInstalledCopy && NoPromptLaunch.TryStart())
        {
            return;
        }
        var paths = DataPaths.FromArgs(args);
        // One window for one data folder. The one with administrator rights is
        // its own: "Restart as administrator" opens it while this one closes.
        var id = "DineroBookManager-" + (Elevation.IsElevated ? "admin-" : "")
                 + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(paths.Root.ToUpperInvariant())))[..16];
        using var show = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\" + id, out var first);
        if (!first)
        {
            AllowSetForegroundWindow(-1); // the open window may come to the front
            show.Set();
            return;
        }
        ManagerLog.Open(paths);
        ApplicationConfiguration.Initialize();
        // An error nobody expected is logged and shown, and the window stays.
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) =>
        {
            ManagerLog.Crashed(e.Exception);
            MessageBox.Show("Something went wrong in this window. The service is not affected.\n\n" + Faults.Unexpected(e.Exception),
                "DineroBook Manager", MessageBoxButtons.OK, MessageBoxIcon.Error);
        };
        AppDomain.CurrentDomain.UnhandledException += (_, e) =>
        {
            if (e.ExceptionObject is Exception ex) ManagerLog.Crashed(ex);
        };
        var form = new MainForm(paths, args);
        var waiting = ThreadPool.RegisterWaitForSingleObject(show, (_, _) => form.ComeForward(), null, Timeout.Infinite, executeOnlyOnce: false);
        Application.Run(form);
        waiting.Unregister(null);
    }

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool AllowSetForegroundWindow(int processId);

    /// <summary>This is the Manager's copy in Program Files, the one the
    /// no-prompt task starts.</summary>
    public static bool IsInstalledCopy =>
        string.Equals(Environment.ProcessPath, ServiceControl.InstalledManagerExe, StringComparison.OrdinalIgnoreCase);
}
