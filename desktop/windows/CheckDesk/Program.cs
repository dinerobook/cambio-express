using System.Diagnostics;
using Velopack;

namespace DineroBook.CheckDesk;

internal static class Program
{
    /// <summary>What a closed window gets to finish. Then the program
    /// ends whatever still runs in it.</summary>
    private static readonly TimeSpan EndWithin = TimeSpan.FromSeconds(4);

    /// <summary>One window per computer: a second start shows the one
    /// that is open.</summary>
    [STAThread]
    private static void Main(string[] args)
    {
        // First, always: the installer starts this program to finish an
        // install, update or uninstall, and that must open no window. A
        // downloaded update is put in place by Updater instead, after
        // the check below: here a second click on the icon would close
        // the window a cashier is using.
        VelopackApp.Build().SetAutoApplyOnStartup(false).Run();

        ApplicationConfiguration.Initialize();
        var folder = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "DineroBook", "CheckDesk");
        Directory.CreateDirectory(folder);
        var log = new AppLog(folder);

        // For the install test: the same look as "Old program layout…",
        // without a window.
        if (Option(args, "--old-program") is { } old && Option(args, "--report") is { } report)
        {
            string text;
            try
            {
                text = OldProgramForm.LookAsync(old, OldProgramForm.WorkFolder(folder), _ => { }, default)
                    .GetAwaiter().GetResult();
            }
            catch (Exception e)
            {
                text = $"FAILED {e}";
            }
            File.WriteAllText(report, text);
            return;
        }

        using var single = new Mutex(false, "DineroBookCheckDesk");
        if (!OtherWindow.MakeWay(() => Take(single), log)) return;

        // A problem nobody expected goes in the log and, when it can,
        // leaves the window open.
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) => log.Write($"problem: {e.Exception}");
        AppDomain.CurrentDomain.UnhandledException += (_, e) => log.Write($"stopped: {e.ExceptionObject}");

        var updater = new Updater(Option(args, "--update-from") ?? Updater.Feed, args, log);
        updater.ApplyWaiting();
        log.Write($"start: version {updater.Version}");

        var settingsFile = Path.Combine(folder, "settings.json");
        var settings = AppSettings.Load(File.Exists(settingsFile) ? File.ReadAllText(settingsFile) : null);

        IScanner scanner = settings.DemoScanner || args.Contains("--demo-scanner")
            ? new DemoScanner()
            : new ExcellaScanner(
                args.Contains("--stuck-scanner") ? new StuckLibrary() : new MagTekLibrary(settings.ScannerLibrary),
                settings.DocFeed, log, UsbDevices.MagTekNames);
        // Looked for now, so the first page that asks has the answer.
        _ = scanner.LookAsync();

        var window = new MainForm(settings, scanner, updater, log, Path.Combine(folder, "WebView2"));
        window.FormClosed += (_, _) => EndSoon();
        Application.Run(window);
        (scanner as IDisposable)?.Dispose();
        log.Write("closed");
        End();
    }

    /// <summary>MagTek's library can wait for a scanner for minutes, and
    /// holds up a program that ends the normal way. The window is
    /// closed: nothing in it is worth waiting for.</summary>
    private static void EndSoon() =>
        new Thread(() =>
        {
            Thread.Sleep(EndWithin);
            End();
        })
        { IsBackground = true, Name = "end" }.Start();

    private static void End() => Process.GetCurrentProcess().Kill();

    private static bool Take(Mutex single)
    {
        try
        {
            return single.WaitOne(0);
        }
        catch (AbandonedMutexException)
        {
            return true; // the other one ended without giving it back
        }
    }

    private static string? Option(string[] args, string name)
    {
        var at = Array.IndexOf(args, name);
        return at >= 0 && at + 1 < args.Length ? args[at + 1] : null;
    }
}
