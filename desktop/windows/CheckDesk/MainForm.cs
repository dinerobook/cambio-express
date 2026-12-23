using System.Diagnostics;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace DineroBook.CheckDesk;

/// <summary>
/// The whole window is DineroBook's check cashing app (it opens on Cash
/// a check). The page reaches the scanner through WebView2 messages
/// (ScannerBridge); only DineroBook pages may send them, and any other
/// site opens in the computer's normal browser. Sign-in and the
/// computer's activation live in this window's own browser data, so
/// they stay after a restart.
/// </summary>
internal sealed class MainForm : Form
{
    private readonly AppSettings _settings;
    private readonly IScanner _scanner;
    private readonly ScannerBridge _bridge;
    private readonly DeviceBridge _device;
    private readonly Updater _updater;
    private readonly AppLog _log;
    private readonly string _dataFolder;
    private readonly CancellationTokenSource _closing = new();
    private readonly WebView2 _web = new() { Dock = DockStyle.Fill };

    public MainForm(
        AppSettings settings, IScanner scanner, Updater updater, AppLog log, string dataFolder)
    {
        _settings = settings;
        _scanner = scanner;
        _updater = updater;
        _log = log;
        _bridge = new ScannerBridge(scanner);
        var key = new Lazy<IMachineKey>(
            () => MachineKey.OpenOrCreate(log), LazyThreadSafetyMode.ExecutionAndPublication);
        _device = new DeviceBridge(() => key.Value);
        // Made or opened now, so the first sign-in does not wait for it.
        _ = Task.Run(() =>
        {
            try
            {
                _ = key.Value;
            }
            catch (Exception e)
            {
                log.Write($"key: none ({e.Message})");
            }
        });
        _dataFolder = dataFolder;
        Text = "DineroBook Check Desk";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        MinimumSize = new Size(1024, 700);
        WindowState = FormWindowState.Maximized;
        Controls.Add(_web);
        Load += async (_, _) =>
        {
            await StartAsync();
            await _updater.RunAsync(_closing.Token);
        };
        FormClosed += (_, _) => _closing.Cancel();
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        WindowMenu.Add(Handle);
    }

    protected override void WndProc(ref Message m)
    {
        if (WindowMenu.IsScannerCheck(m))
        {
            _ = ShowScannerCheckAsync();
            return;
        }
        base.WndProc(ref m);
    }

    /// <summary>What a person setting the PC up needs to see or send us:
    /// the version, and how far the scanner gets.</summary>
    private async Task ShowScannerCheckAsync()
    {
        string scanner;
        try
        {
            scanner = await _scanner.DescribeAsync();
        }
        catch (Exception e)
        {
            scanner = $"The scanner check stopped: {e.Message}";
        }
        var text = $"DineroBook Check Desk {_updater.Version}\n\n{scanner}";
        _log.Write($"scanner check: {text}");
        if (IsDisposed) return;
        var copy = new TaskDialogButton("Copy");
        var page = new TaskDialogPage
        {
            Caption = "Scanner check",
            Text = text,
            Buttons = { copy, TaskDialogButton.Close },
            AllowCancel = true,
        };
        if (TaskDialog.ShowDialog(this, page) == copy) Clipboard.SetText(text);
    }

    private async Task StartAsync()
    {
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(null, _dataFolder);
            await _web.EnsureCoreWebView2Async(env);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            MessageBox.Show(
                "This computer needs the Microsoft Edge WebView2 Runtime. "
                + "Install it from https://go.microsoft.com/fwlink/p/?LinkId=2124703 and start Check Desk again.",
                Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
            return;
        }

        var core = _web.CoreWebView2;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.NavigationStarting += OnNavigationStarting;
        core.NewWindowRequested += OnNewWindowRequested;
        core.PermissionRequested += OnPermissionRequested;
        core.WebMessageReceived += OnWebMessageReceived;
        core.DocumentTitleChanged += (_, _) => Text = $"{core.DocumentTitle} · DineroBook Check Desk";
        core.NavigationCompleted += (_, e) => _log.Write(
            e.IsSuccess ? "page: opened" : $"page: did not open ({e.WebErrorStatus})");
        core.Navigate(_settings.Home);
    }

    private void OnNavigationStarting(object? sender, CoreWebView2NavigationStartingEventArgs e)
    {
        if (NavigationPolicy.IsOwnPage(e.Uri, _settings.HomeUri)) return;
        e.Cancel = true;
        _log.Write($"page: another site, not opened here ({SiteOf(e.Uri)})");
        OpenOutside(e.Uri);
    }

    private void OnNewWindowRequested(object? sender, CoreWebView2NewWindowRequestedEventArgs e)
    {
        e.Handled = true;
        if (NavigationPolicy.IsOwnPage(e.Uri, _settings.HomeUri)) _web.CoreWebView2.Navigate(e.Uri);
        else OpenOutside(e.Uri);
    }

    /// <summary>The webcam (pictures) for DineroBook pages; nothing else
    /// is granted here.</summary>
    private void OnPermissionRequested(object? sender, CoreWebView2PermissionRequestedEventArgs e)
    {
        if (e.PermissionKind == CoreWebView2PermissionKind.Camera
            && NavigationPolicy.IsOwnPage(e.Uri, _settings.HomeUri))
        {
            e.State = CoreWebView2PermissionState.Allow;
        }
    }

    private async void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!NavigationPolicy.IsOwnPage(e.Source, _settings.HomeUri)) return;
        var message = e.WebMessageAsJson;
        var reply = await _bridge.HandleAsync(message) ?? await _device.HandleAsync(message);
        if (reply is not null && !IsDisposed) _web.CoreWebView2?.PostWebMessageAsJson(reply);
    }

    /// <summary>Only the site goes in the log, never the whole address.</summary>
    private static string SiteOf(string address) =>
        Uri.TryCreate(address, UriKind.Absolute, out var uri) ? $"{uri.Scheme}://{uri.Host}" : "unreadable";

    private static void OpenOutside(string address)
    {
        if (!NavigationPolicy.MayOpenOutside(address)) return;
        try
        {
            Process.Start(new ProcessStartInfo(address) { UseShellExecute = true });
        }
        catch (Exception)
        {
            // No default browser: nothing to open it with.
        }
    }
}
