using Velopack;

namespace DineroBook.CheckDesk;

internal static class Program
{
    /// <summary>One window per computer: a second start just ends.</summary>
    [STAThread]
    private static void Main(string[] args)
    {
        // First, always: the installer starts this program to finish an
        // install, update or uninstall, and that must open no window. A
        // downloaded update is put in place by Updater instead, after
        // the check below: here a second click on the icon would close
        // the window a cashier is using.
        VelopackApp.Build().SetAutoApplyOnStartup(false).Run();

        using var single = new Mutex(true, "DineroBookCheckDesk", out var first);
        if (!first) return;

        ApplicationConfiguration.Initialize();
        var folder = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "DineroBook", "CheckDesk");
        Directory.CreateDirectory(folder);
        var log = new AppLog(folder);
        var updater = new Updater(Option(args, "--update-from") ?? Updater.Feed, log);
        updater.ApplyWaiting(args);
        log.Write($"start: version {updater.Version}");

        var settingsFile = Path.Combine(folder, "settings.json");
        var settings = AppSettings.Load(File.Exists(settingsFile) ? File.ReadAllText(settingsFile) : null);
        var demo = settings.DemoScanner || args.Contains("--demo-scanner");

        IScanner scanner = demo
            ? new DemoScanner()
            : new ExcellaScanner(settings.DocFeed, settings.ScannerLibrary, log);
        try
        {
            Application.Run(new MainForm(
                settings, scanner, updater, log, Path.Combine(folder, "WebView2")));
        }
        finally
        {
            (scanner as IDisposable)?.Dispose();
        }
    }

    private static string? Option(string[] args, string name)
    {
        var at = Array.IndexOf(args, name);
        return at >= 0 && at + 1 < args.Length ? args[at + 1] : null;
    }
}
