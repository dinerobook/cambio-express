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
    private readonly AppBridge _app;
    private readonly Updater _updater;
    private readonly AppLog _log;
    private readonly string _dataFolder;
    private readonly CancellationTokenSource _closing = new();
    private readonly WebView2 _web = new() { Dock = DockStyle.Fill };
    private int _pages;

    public MainForm(
        AppSettings settings, IScanner scanner, Updater updater, AppLog log, string dataFolder)
    {
        _settings = settings;
        _scanner = scanner;
        _updater = updater;
        _log = log;
        _bridge = new ScannerBridge(scanner);
        _app = new AppBridge(updater);
        // After the page has its answer.
        updater.CloseWindow = () => BeginInvoke(Close);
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
        Resize += (_, _) => FitPage();
        DpiChanged += (_, _) => FitPage();
        Load += async (_, _) =>
        {
            FitPage();
            await StartAsync();
            await _updater.RunAsync(_closing.Token);
        };
        FormClosed += (_, _) => _closing.Cancel();
    }

    /// <summary>On a small screen the page is drawn smaller, so check
    /// cashing never says the window is too narrow.</summary>
    private void FitPage()
    {
        if (WindowState == FormWindowState.Minimized) return;
        var zoom = PageZoom.For(ClientSize.Width, DeviceDpi / 96.0);
        // A cashier's own zoom (Ctrl and the wheel) stays while it fits.
        if (zoom < 1 || _fitted < 1) _web.ZoomFactor = zoom;
        _fitted = zoom;
    }

    private double _fitted = 1;

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        WindowMenu.Add(Handle);
    }

    protected override void WndProc(ref Message m)
    {
        if (WindowMenu.Is(m, WindowMenu.ScannerCheck))
        {
            _ = ShowScannerCheckAsync();
            return;
        }
        if (WindowMenu.Is(m, WindowMenu.OldProgram))
        {
            using var form = new OldProgramForm(_log, Path.GetDirectoryName(_dataFolder)!);
            form.ShowDialog(this);
            return;
        }
        base.WndProc(ref m);
    }

    /// <summary>What a person setting the PC up needs to see or send us:
    /// the version, and how far the scanner gets.</summary>
    private async Task ShowScannerCheckAsync()
    {
        var scanner = (await _scanner.LookAsync()).Detail;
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
        catch (Exception e) when (!IsDisposed)
        {
            // Its browser data in use by a Check Desk that is just
            // ending, or damaged.
            _log.Write($"page: no browser: {e.Message}");
            MessageBox.Show(
                $"Check Desk could not open its page. Close it and open it again.\n\n{e.Message}",
                "DineroBook Check Desk", MessageBoxButtons.OK, MessageBoxIcon.Error);
            Close();
            return;
        }
        if (IsDisposed) return;

        var core = _web.CoreWebView2;
        core.Settings.AreDevToolsEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.NavigationStarting += OnNavigationStarting;
        core.NewWindowRequested += OnNewWindowRequested;
        core.PermissionRequested += OnPermissionRequested;
        core.WebMessageReceived += OnWebMessageReceived;
        core.ProcessFailed += OnProcessFailed;
        core.DocumentTitleChanged += (_, _) => Text = $"{core.DocumentTitle} · DineroBook Check Desk";
        core.NavigationCompleted += OnNavigationCompleted;
        core.Navigate(_settings.Home);
    }

    /// <summary>Without internet the page is Edge's "can't reach this
    /// page". It is tried again by itself, so the counter is back the
    /// moment the internet is.</summary>
    private async void OnNavigationCompleted(object? sender, CoreWebView2NavigationCompletedEventArgs e)
    {
        _log.Write(e.IsSuccess ? "page: opened" : $"page: did not open ({e.WebErrorStatus})");
        var mine = ++_pages;
        if (e.IsSuccess || e.WebErrorStatus is not (
            CoreWebView2WebErrorStatus.CannotConnect or CoreWebView2WebErrorStatus.HostNameNotResolved
            or CoreWebView2WebErrorStatus.ServerUnreachable or CoreWebView2WebErrorStatus.Disconnected
            or CoreWebView2WebErrorStatus.Timeout or CoreWebView2WebErrorStatus.ConnectionReset))
        {
            return;
        }
        try
        {
            await Task.Delay(TimeSpan.FromSeconds(10), _closing.Token);
        }
        catch (OperationCanceledException)
        {
            return;
        }
        // Never over a page that opened meanwhile.
        if (!IsDisposed && mine == _pages) _web.CoreWebView2?.Reload();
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

    /// <summary>The page crashed. The part that draws it comes back with
    /// a reload; without the browser itself only a new start helps.</summary>
    private void OnProcessFailed(object? sender, CoreWebView2ProcessFailedEventArgs e)
    {
        _log.Write($"page: {e.ProcessFailedKind} ({e.Reason})");
        switch (e.ProcessFailedKind)
        {
            case CoreWebView2ProcessFailedKind.RenderProcessExited:
                _web.CoreWebView2.Reload();
                break;
            case CoreWebView2ProcessFailedKind.BrowserProcessExited:
                BeginInvoke(() =>
                {
                    MessageBox.Show(
                        "Check Desk's page stopped. Open Check Desk again; saved checks are safe.",
                        "DineroBook Check Desk", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    Close();
                });
                break;
        }
    }

    private async void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!NavigationPolicy.IsOwnPage(e.Source, _settings.HomeUri)) return;
        var message = e.WebMessageAsJson;
        var reply = _app.Handle(message)
            ?? await _bridge.HandleAsync(message) ?? await _device.HandleAsync(message);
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
