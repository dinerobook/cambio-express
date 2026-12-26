using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.ServiceProcess;
using DineroBook.Processor;
using DineroBook.Processor.Connect;

namespace DineroBook.Manager;

/// <summary>
/// DineroBook Manager's window: Status (what the service is doing), Setup
/// (connect, Passport folder, the service) and Log. Status and Log work for
/// anyone; Setup asks Windows for administrator rights.
/// </summary>
internal sealed class MainForm : Form
{
    private readonly DataPaths _paths;
    private readonly IReadOnlyList<string> _args;
    private readonly MachineSetup _setup;
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = 3000 };

    // Frame
    private static readonly string[] PageNames = ["Status", "Setup", "Log"];
    private readonly PageTab[] _tabs = PageNames.Select(n => new PageTab(n)).ToArray();
    private Control[] _pages = [];
    private readonly AppButton _elevate = new("Restart as administrator");
    private readonly StatusPage _status = new();

    // Setup
    private readonly StatePill _accountState = new();
    private readonly Label _account = Theme.Wrapping();
    private readonly AppButton _connect = new("Connect…");
    private readonly AppButton _test = new("Test connection");
    private readonly Label _testResult = Result();
    private readonly TextBox _folder = new()
    {
        AccessibleName = "BOOutBox folder",
        PlaceholderText = ProcessorSettings.DefaultWatchFolder,
    };
    private readonly AppButton _browse = new("Browse…") { AccessibleName = "Browse for the BOOutBox folder" };
    private readonly AppButton _check = new("Check") { AccessibleName = "Check the BOOutBox folder" };
    private readonly Label _folderResult = Result();
    private readonly TextBox _boInBoxFolder = new()
    {
        AccessibleName = "BOInBox folder",
        PlaceholderText = ProcessorSettings.DefaultBoInBoxFolder,
    };
    private readonly AppButton _browseBoInBox = new("Browse…") { AccessibleName = "Browse for the BOInBox folder" };
    private readonly AppButton _checkBoInBox = new("Check") { AccessibleName = "Check the BOInBox folder" };
    private readonly Label _boInBoxResult = Result();
    /// <summary>The second folder (owner, 2026-12-25). Off by default.</summary>
    private readonly ToggleSwitch _readBoInBox = new();
    private readonly TextBox _api = new() { AccessibleName = "DineroBook address" };
    /// <summary>"Send to DineroBook": off, files are only collected in the
    /// temp folder (owner, 2026-11-20).</summary>
    private readonly ToggleSwitch _send = new();
    private readonly AppButton _openTemp = new("Open temp folder");
    private readonly ToggleSwitch _deleteFromOutbox = new();
    private readonly ToggleSwitch _deleteFromInbox = new();
    private readonly AppButton _save = new("Save settings");
    private readonly Label _unsaved = Theme.Wrapping(font: Theme.Small, color: Theme.Muted, margin: Theme.Pad(0, 0, 16, 0));
    private readonly StatePill _servicePill = new();
    private readonly Label _serviceState = Theme.Wrapping();
    private readonly AppButton _install = new("Install / Update");
    private readonly AppButton _start = new("Start");
    private readonly AppButton _stop = new("Stop");
    private readonly AppButton _restart = new("Restart");
    private readonly AppButton _uninstall = new("Uninstall");
    private readonly Label _serviceResult = Result();
    private readonly AppButton _clearCache = new("Clear cache");
    private readonly Label _cacheSize = Theme.Wrapping(font: Theme.Small, color: Theme.Muted);
    private readonly Label _cacheResult = Result();
    private readonly ToolTip _tips = new() { AutoPopDelay = 20000 };

    // Log
    private readonly ComboBox _logFiles = new() { DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "Log file" };
    private readonly ToggleSwitch _onlyProblems = new();
    private readonly TextBox _logText = new()
    {
        Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false, Dock = DockStyle.Fill,
        Font = new Font("Consolas", 10.5f), BackColor = Theme.Surface, ForeColor = Theme.Text, BorderStyle = BorderStyle.FixedSingle,
        AccessibleName = "Log",
    };

    private bool _busy;

    public MainForm(DataPaths paths, IReadOnlyList<string> args)
    {
        _paths = paths;
        _args = args;
        _setup = new MachineSetup(paths);

        Text = "DineroBook Manager" + (paths.IsCustom ? $" — test folder {paths.Root}" : "");
        Theme.Prepare(this);
        // Room for both folders side by side, but never more than the screen.
        var screen = Screen.PrimaryScreen?.WorkingArea.Size ?? new Size(1024, 700);
        MinimumSize = new Size(Math.Min(Theme.Px(560), screen.Width), Math.Min(Theme.Px(480), screen.Height));
        Size = new Size(Math.Min(Theme.Px(980), screen.Width), Math.Min(Theme.Px(740), screen.Height));
        StartPosition = FormStartPosition.CenterScreen;

        _pages = [_status, BuildSetup(), BuildLog()];
        var body = new Panel { Dock = DockStyle.Fill, TabIndex = 2 };
        foreach (var page in _pages)
        {
            page.Dock = DockStyle.Fill;
            page.Visible = false;
            body.Controls.Add(page);
        }
        Controls.Add(body);
        if (!Elevation.IsElevated) Controls.Add(BuildBanner());
        Controls.Add(BuildBar());
        _status.SetupWanted += (_, _) => Open(1);

        _timer.Tick += (_, _) => RefreshStatus();
        Load += (_, _) =>
        {
            LoadSettingsIntoForm();
            RefreshStatus();
            Open(0);
            _timer.Start();
        };
    }

    /// <summary>Another DineroBook Manager was opened: this is the window.
    /// Called from any thread.</summary>
    public void ComeForward()
    {
        if (!IsHandleCreated || IsDisposed) return;
        try
        {
            BeginInvoke(() =>
            {
                if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
                Activate();
            });
        }
        catch (InvalidOperationException)
        {
            // It is just closing.
        }
    }

    /// <summary>Closed halfway, an install could leave the service stopped.</summary>
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (_busy && e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;
            MessageBox.Show(this, "Please wait, almost done. You can close this window when it has finished.", Text,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
        }
        base.OnFormClosing(e);
    }

    // ── Layout ──

    /// <summary>The pages' names on the black bar.</summary>
    private Control BuildBar()
    {
        var bar = new FlowLayoutPanel
        {
            Dock = DockStyle.Top, AutoSize = true, BackColor = Theme.Bar, WrapContents = false,
            Padding = Theme.Pad(6, 0, 6, 0), TabIndex = 0, AccessibleName = "Pages",
        };
        for (var i = 0; i < _tabs.Length; i++)
        {
            var page = i;
            _tabs[i].CheckedChanged += (_, _) =>
            {
                if (_tabs[page].Checked) Open(page);
            };
            bar.Controls.Add(_tabs[i]);
        }
        return bar;
    }

    private void Open(int page)
    {
        if (!_tabs[page].Checked)
        {
            _tabs[page].Checked = true; // comes back here
            return;
        }
        for (var i = 0; i < _pages.Length; i++) _pages[i].Visible = i == page;
        if (page == 1) ShowCacheSize();
        if (page == 2) LoadLogList();
    }

    /// <summary>Ctrl+Tab and Ctrl+Shift+Tab turn the pages.</summary>
    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if ((keyData & ~Keys.Shift) != (Keys.Control | Keys.Tab)) return base.ProcessCmdKey(ref msg, keyData);
        var step = keyData.HasFlag(Keys.Shift) ? _tabs.Length - 1 : 1;
        Open((Array.FindIndex(_tabs, t => t.Checked) + step) % _tabs.Length);
        return true;
    }

    private Control BuildBanner()
    {
        // Says the next step: the one prompt before Install, or the
        // no-prompt shortcut Install made.
        var text = Theme.Wrapping(_paths.IsCustom
                ? "Test folder: the key and settings are saved there. The service needs administrator rights."
                : File.Exists(NoPromptLaunch.DesktopShortcut)
                    ? "You can look, but not change anything. To change settings, open the DineroBook Manager shortcut on the desktop."
                    : "You can look, but not change anything. To set this computer up, restart as administrator.",
            color: Theme.Warn.Ink, margin: Theme.Pad(0, 0, 16, 0));
        text.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        text.Dock = DockStyle.None;
        _tips.SetToolTip(text,
            "Install / Update puts a DineroBook Manager shortcut on the desktop.\n"
            + "That shortcut opens this window with administrator rights, without the Windows prompt.");
        _elevate.Click += async (_, _) =>
        {
            await Task.Yield(); // Windows' prompt waits for an answer
            // Installed with the no-prompt task: no prompt at all.
            if (!_paths.IsCustom && Program.IsInstalledCopy && NoPromptLaunch.TryStart())
            {
                Close();
                return;
            }
            if (Elevation.RestartElevated(_args)) Close();
        };
        var banner = Theme.Fill(text, _elevate);
        banner.Dock = DockStyle.Top;
        banner.BackColor = Theme.Warn.Fill;
        banner.Padding = Theme.Pad(18, 6, 10, 6);
        banner.TabIndex = 1;
        return banner;
    }

    /// <summary>What a button did. Takes no room until it has something to
    /// say, green or red by its mark.</summary>
    private static Label Result()
    {
        var label = Theme.Wrapping(margin: Theme.Pad(0, 6, 0, 4));
        label.Show(false);
        label.TextChanged += (_, _) =>
        {
            label.Show(label.Text.Length > 0);
            label.ForeColor = label.Text.Contains('✖') ? Theme.Bad.Ink : label.Text.Contains('✔') ? Theme.Good.Ink : Theme.Text;
        };
        return label;
    }

    private static Card SetupCard(string title, StatePill? state, params Control[] content)
    {
        var card = new Card();
        var heading = Theme.Wrapping(title, Theme.Title, margin: Theme.Pad(0, 0, 0, 8));
        card.Controls.Add(state is null ? heading : Theme.Fill(heading, state));
        foreach (var c in content) card.Controls.Add(c);
        return card;
    }

    private Control BuildSetup()
    {
        // In the order a new computer needs them; what is rarely changed is
        // last. One short line for each setting; the details are in its
        // tooltip (owner, 2026-11-20: no walls of text, no empty space).
        var connect = SetupCard("1. Connect to DineroBook", _accountState,
            _account, Theme.Buttons(_connect, _test), _testResult);

        var boInBox = Theme.Stack(
            Theme.Field("BOInBox folder", @"Normally " + ProcessorSettings.DefaultBoInBoxFolder, _boInBoxFolder, _browseBoInBox, _checkBoInBox),
            _boInBoxResult);
        boInBox.Margin = Theme.Pad(0, 10, 0, 0);
        boInBox.Show(false);
        _readBoInBox.CheckedChanged += (_, _) => boInBox.Show(_readBoInBox.Checked);
        var folders = SetupCard("2. Passport folders", null,
            Theme.Field("BOOutBox folder", "What the register writes. Normally " + ProcessorSettings.DefaultWatchFolder, _folder, _browse, _check),
            _folderResult,
            Theme.Rule(),
            Theme.Setting("Read BOInBox too", "What a back office writes for the register. Only read, never changed.", _readBoInBox),
            boInBox);

        var service = SetupCard("3. Windows service", _servicePill,
            _serviceState, Theme.Buttons(_install, _start, _stop, _restart, _uninstall), _serviceResult);

        var more = SetupCard("4. More settings", null,
            Theme.Setting("Send to DineroBook", "Off: files are only collected in the temp folder.", _send),
            Theme.Rule(),
            Theme.Setting("Delete files from XMLGateway", "BOOutBox only, once copied. Keep off while Modisoft reads the same folder.", _deleteFromOutbox),
            Theme.Rule(),
            Theme.Setting("Delete files from the temp folder", "Once sent. Off: sent files are kept in the archive folder.", _deleteFromInbox),
            Theme.Rule(),
            Theme.Field("DineroBook address", "Change it only when DineroBook support asks you to.", _api),
            Theme.Rule(),
            Theme.Buttons(_openTemp, _clearCache), _cacheSize, _cacheResult);

        var cards = Theme.Stack(connect, folders, service, more);
        cards.Dock = DockStyle.Top;
        var scroll = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = Theme.Pad(18, 18, 18, 4), TabIndex = 0 };
        scroll.Controls.Add(cards);

        // Save stays in view: every switch and box above waits for it.
        _unsaved.Dock = DockStyle.None;
        _unsaved.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        var footer = Theme.Fill(_unsaved, _save);
        footer.Dock = DockStyle.Bottom;
        footer.BackColor = Theme.Surface;
        footer.Padding = Theme.Pad(18, 6, 10, 6);
        footer.TabIndex = 1;
        var page = new Panel();
        page.Controls.Add(scroll);
        page.Controls.Add(footer);
        foreach (var box in new[] { _folder, _boInBoxFolder, _api }) box.TextChanged += (_, _) => ShowUnsaved();
        foreach (var on in new[] { _readBoInBox, _send, _deleteFromOutbox, _deleteFromInbox }) on.CheckedChanged += (_, _) => ShowUnsaved();

        _tips.SetToolTip(_folder, "A mapped drive letter is saved as its network path: the service does not see drive letters.");
        _tips.SetToolTip(_boInBoxFolder, "A mapped drive letter is saved as its network path: the service does not see drive letters.");
        _tips.SetToolTip(_readBoInBox,
            "On: item changes, fuel prices and report requests are copied and sent to DineroBook too,\n"
            + "at the same time as the BOOutBox files. Neither folder waits for the other.\n"
            + "Off: BOInBox is left alone.");
        _tips.SetToolTip(_send,
            "On: every file is sent to DineroBook.\n"
            + "Off: files are only collected in the temp folder (" + _paths.Inbox + ",\n"
            + "BOInBox files in " + _paths.ForBoInBox().Inbox + ").\n"
            + "Nothing is sent and no connection is needed. Turned on again, the files waiting there are sent.");
        _tips.SetToolTip(_openTemp, _paths.Inbox);
        _openTemp.Click += (_, _) => OpenFolder(_paths.Inbox);
        _tips.SetToolTip(_deleteFromOutbox,
            "Every file is copied to this computer the moment Passport finishes it, and sent from there.\n"
            + "On: the original is deleted from BOOutbox once the copy is safe, the way Modisoft's service works.\n"
            + "Off: BOOutbox is only read. Keep it off while Modisoft or another back office reads the same folder.");
        _tips.SetToolTip(_deleteFromInbox,
            "Temp folder: " + _paths.Inbox + "\n"
            + "On: a copy is deleted as soon as DineroBook has the file.\n"
            + "Off: it is kept in " + _paths.Archive + ", one folder a day.");

        _tips.SetToolTip(_install, "Runs as NetworkService and reads the Passport shares as this computer: no Windows password to type.");
        _tips.SetToolTip(_clearCache,
            "Deletes the lists of files already copied and sent, of both folders (sent.txt, skipped.txt, collected\\*.txt).\n"
            + "The service is stopped meanwhile and started again.\n"
            + "Settings, the key, the logs, files still to send and the archive stay.");

        _connect.Click += async (_, _) => await ConnectAsync();
        _test.Click += async (_, _) => await TestConnectionAsync();
        _browse.Click += async (_, _) =>
        {
            await Task.Yield();
            await BrowseAsync(_folder, _folderResult, ProcessorSettings.DefaultWatchFolder);
        };
        _check.Click += async (_, _) => await CheckOutBoxAsync();
        _browseBoInBox.Click += async (_, _) =>
        {
            await Task.Yield();
            await BrowseAsync(_boInBoxFolder, _boInBoxResult, ProcessorSettings.DefaultBoInBoxFolder);
        };
        _checkBoInBox.Click += async (_, _) => await CheckBoInBoxAsync();
        _save.Click += async (_, _) => await SaveSettingsAsync();
        _install.Click += async (_, _) => await InstallAsync();
        _start.Click += async (_, _) => await ServiceActionAsync("Starting…", ServiceControl.Start, "Started.");
        _stop.Click += async (_, _) => await ServiceActionAsync("Stopping…", ServiceControl.Stop, "Stopped.");
        _restart.Click += async (_, _) => await ServiceActionAsync("Restarting…", ServiceControl.Restart, "Restarted.");
        _uninstall.Click += async (_, _) => await UninstallAsync();
        _clearCache.Click += async (_, _) => await ClearCacheAsync();
        return page;
    }

    private Control BuildLog()
    {
        var refresh = new AppButton("Refresh");
        var open = new AppButton("Open log folder");
        _logFiles.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        _logFiles.Margin = Theme.Pad(0, 4, 8, 4);
        var top = Theme.Stack(
            Theme.Fill(_logFiles, refresh, open),
            Theme.Setting("Only problems", "Show warnings and errors, leave out the rest.", _onlyProblems));
        top.Dock = DockStyle.Top;
        top.Padding = Theme.Pad(0, 0, 0, 12);
        var page = new Panel { Padding = Theme.Pad(18, 14, 18, 18) };
        page.Controls.Add(_logText);
        page.Controls.Add(top);
        _onlyProblems.CheckedChanged += (_, _) => ShowLog();
        refresh.Click += (_, _) => LoadLogList(); // a new day's log too
        _logFiles.SelectedIndexChanged += (_, _) => ShowLog();
        open.Click += (_, _) => OpenFolder(_paths.Logs);
        return page;
    }

    private void OpenFolder(string folder)
    {
        try
        {
            Directory.CreateDirectory(folder);
            // Windows' own, never one from PATH: this may run as administrator.
            var explorer = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe");
            Process.Start(new ProcessStartInfo(explorer) { ArgumentList = { folder }, UseShellExecute = false });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception)
        {
            MessageBox.Show(this, "Cannot open " + folder + ": " + Faults.Describe(ex), Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    // ── Status ──

    private void LoadSettingsIntoForm()
    {
        var settings = _setup.LoadSettings();
        // Gilbarco's BOOutbox share unless the store saved another folder.
        _folder.Text = string.IsNullOrWhiteSpace(settings.WatchFolder)
            ? ProcessorSettings.DefaultWatchFolder
            : settings.WatchFolder;
        _boInBoxFolder.Text = string.IsNullOrWhiteSpace(settings.BoInBoxFolder)
            ? ProcessorSettings.DefaultBoInBoxFolder
            : settings.BoInBoxFolder;
        _readBoInBox.Checked = settings.ReadBoInBox;
        _api.Text = settings.ApiUrl;
        _deleteFromOutbox.Checked = settings.DeleteFromOutbox;
        _deleteFromInbox.Checked = settings.DeleteFromInbox;
        _send.Checked = settings.SendToDineroBook;
        ShowUnsaved();
        UpdateEnabled();
    }

    /// <summary>The boxes and switches differ from what is saved.</summary>
    private void ShowUnsaved()
    {
        var saved = _setup.LoadSettings();
        var changed = !Same(_folder.Text, saved.WatchFolder)
                      || !Same(_api.Text, saved.ApiUrl)
                      || _readBoInBox.Checked != saved.ReadBoInBox
                      || _readBoInBox.Checked && !Same(_boInBoxFolder.Text, saved.BoInBoxFolder)
                      || _send.Checked != saved.SendToDineroBook
                      || _deleteFromOutbox.Checked != saved.DeleteFromOutbox
                      || _deleteFromInbox.Checked != saved.DeleteFromInbox;
        _unsaved.Text = changed ? "You have changes that are not saved yet." : "Everything is saved.";
        _unsaved.ForeColor = changed ? Theme.Warn.Ink : Theme.Muted;
        _save.Main = changed;
        _unsaved.Font = changed ? Theme.Strong : Theme.Small;

        static bool Same(string a, string b) =>
            string.Equals(a.Trim().TrimEnd('/', '\\'), b.Trim().TrimEnd('/', '\\'), StringComparison.OrdinalIgnoreCase);
    }

    private void RefreshStatus()
    {
        var settings = _setup.LoadSettings();
        var service = SafeQuery();
        _status.Show(settings, _setup.SettingsProblem, service, _paths.IsCustom, ProcessorStatus.TryRead(_paths.Status),
            settings.ReadBoInBox ? ProcessorStatus.TryRead(_paths.ForBoInBox().Status) : null);

        var connected = settings.StoreName.Length > 0;
        _accountState.Show(connected ? "Connected" : "Not connected", connected ? Theme.Good : Theme.Bad);
        _account.Text = connected
            ? $"This computer sends {settings.StoreName}'s register files" +
              (settings.KeyLabel.Length > 0 ? $" (key “{settings.KeyLabel}”)." : ".")
            : "On DineroBook, open Account → Devices → Connect a computer. Then choose Connect here and scan the code.";
        _connect.Text = connected ? "Connect again…" : "Connect…";
        _connect.Main = !connected;

        var running = service.Status == ServiceControllerStatus.Running;
        _servicePill.Show(service.Describe(), running ? Theme.Good : service.Status is null or ServiceControllerStatus.Stopped ? Theme.Bad : Theme.Warn);
        _serviceState.Text = !service.Installed
            ? "It reads the folders and sends the files, also when nobody is signed in to Windows."
            : service.NeedsNewAccount
                ? $"Installed by an older DineroBook Manager: choose Install / Update to run it as {ServiceControl.Account}."
                : "It starts by itself with Windows.";
        _tips.SetToolTip(_serviceState, service.Installed ? $"Runs as {service.Account}. Program: {service.ImagePath}" : "");
        _install.Main = connected && (!service.Installed || service.NeedsNewAccount);
        _start.Main = service.Installed && !service.NeedsNewAccount && service.Status == ServiceControllerStatus.Stopped;
        UpdateEnabled(service);
    }

    private void UpdateEnabled(ServiceControl.Info? info = null)
    {
        info ??= SafeQuery();
        var admin = Elevation.IsElevated;
        var canWrite = _setup.CanWrite;
        _connect.Enabled = canWrite && !_busy;
        _save.Enabled = canWrite && !_busy;
        _readBoInBox.Enabled = canWrite && !_busy;
        _deleteFromOutbox.Enabled = canWrite && !_busy;
        _deleteFromInbox.Enabled = canWrite && !_busy;
        _send.Enabled = canWrite && !_busy;
        _test.Enabled = !_busy;
        _elevate.Enabled = !_busy;
        _install.Enabled = admin && !_busy;
        _start.Enabled = admin && !_busy && info.Installed && info.Status != ServiceControllerStatus.Running;
        _stop.Enabled = admin && !_busy && info.Installed && info.Status == ServiceControllerStatus.Running;
        _restart.Enabled = admin && !_busy && info.Installed;
        _uninstall.Enabled = admin && !_busy && info.Installed;
        // The machine's own lists sit beside a running service: only an
        // administrator may stop it to clear them. A test folder needs no service.
        _clearCache.Enabled = (_paths.IsCustom || admin) && !_busy;
    }

    private static ServiceControl.Info SafeQuery()
    {
        try
        {
            return ServiceControl.Query();
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
        {
            return new ServiceControl.Info(false, null, "", "");
        }
    }

    // ── Setup actions ──

    private async Task Busy(Func<Task> work)
    {
        if (_busy) return;
        _busy = true;
        UseWaitCursor = true;
        UpdateEnabled();
        try
        {
            await work();
        }
        finally
        {
            _busy = false;
            UseWaitCursor = false;
            RefreshStatus();
        }
    }

    // Each click that opens a dialog first yields to the message loop: a
    // dialog opened inside the click itself would also run inside a
    // screen reader's UI Automation call, and the window would stop
    // answering it until the dialog closed.

    private async Task ConnectAsync()
    {
        await Task.Yield();
        var settings = _setup.LoadSettings();
        if (_setup.SettingsProblem.Length > 0)
        {
            MessageBox.Show(this, _setup.SettingsProblem + "\n\nLook at every box on this page and choose Save settings first.", Text,
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (!ApiAddress.TryParse(settings.ApiUrl, out var api, out var error))
        {
            MessageBox.Show(this, "Fix the DineroBook address first: " + error, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (!string.Equals(_api.Text.Trim().TrimEnd('/'), settings.ApiUrl.TrimEnd('/'), StringComparison.OrdinalIgnoreCase))
        {
            MessageBox.Show(this, "Save the settings first, so the key is made for the address shown.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        // Sent along so DineroBook revokes the key this computer had.
        string? previous = null;
        try
        {
            previous = _setup.LoadKey();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Security.Cryptography.CryptographicException)
        {
        }
        await Busy(async () =>
        {
            using var dialog = new ConnectForm(api, _setup, previous);
            if (dialog.ShowDialog(this) == DialogResult.OK && dialog.Result is { Ok: true } result)
            {
                var service = SafeQuery();
                var next = service.Installed
                    ? "\n\nThe service picks up the new key within a few seconds."
                    : "\n\nNext: Install / Update the service below.";
                _testResult.Text = "";
                ManagerLog.Did("Connect: " + result.Message);
                var other = _setup.OtherStoreNote;
                if (other.Length > 0) ManagerLog.Did(other);
                MessageBox.Show(this, result.Message + (other.Length > 0 ? "\n\n" + other : "") + next, Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            await Task.CompletedTask;
        });
    }

    private async Task TestConnectionAsync()
    {
        if (!ApiAddress.TryParse(_api.Text, out var api, out var error))
        {
            _testResult.Text = error;
            return;
        }
        await Busy(async () =>
        {
            _testResult.Text = "Testing…";
            using var http = Http.Create(Http.UserAgent("dinerobook-manager"), TimeSpan.FromSeconds(20));
            var lines = new List<string>();
            var reach = await ConnectionCheck.ReachableAsync(http, api, CancellationToken.None);
            lines.Add((reach.Ok ? "✔ " : "✖ ") + reach.Message);
            if (reach.Ok)
            {
                if (!_setup.CanWrite)
                {
                    lines.Add("Restart as administrator to also test this computer's key.");
                }
                else
                {
                    string? key = null;
                    try
                    {
                        key = _setup.LoadKey();
                    }
                    catch (Exception ex)
                    {
                        lines.Add("✖ The saved key cannot be read: " + Faults.Describe(ex) + " Connect again.");
                    }
                    if (key is null && lines.Count == 1)
                    {
                        lines.Add("Not connected yet.");
                    }
                    else if (key is not null)
                    {
                        var check = await ConnectionCheck.KeyAsync(http, api, key, CancellationToken.None);
                        lines.Add((check.Ok ? "✔ " : "✖ ") + check.Message);
                    }
                }
            }
            _testResult.Text = string.Join("\n", lines.Select(l => Advice.Under(l, asked: true)));
            var tested = "Test connection: " + string.Join(" ", lines);
            if (lines.Any(l => l.StartsWith('✖'))) ManagerLog.Failed(tested);
            else ManagerLog.Did(tested);
        });
    }

    private async Task BrowseAsync(TextBox box, Label into, string usual)
    {
        using var dialog = new FolderBrowserDialog
        {
            Description = "Passport's folder, normally " + usual,
            UseDescriptionForTitle = true,
            ShowNewFolderButton = false,
        };
        // A share that does not answer must not freeze the window: it then
        // starts at the top.
        var typed = box.Text;
        var there = Task.Run(() => Directory.Exists(typed));
        if (await Task.WhenAny(there, Task.Delay(TimeSpan.FromSeconds(2))) == there && await there) dialog.InitialDirectory = typed;
        if (dialog.ShowDialog(this) != DialogResult.OK) return;
        var chosen = ServiceFolder.Resolve(dialog.SelectedPath, new WindowsDriveMap(), usual);
        box.Text = chosen.Path;
        into.Text = chosen.Ok ? chosen.Note : "✖ " + chosen.Problem;
    }

    private Task<FolderCheck.Result> CheckOutBoxAsync() =>
        CheckFolderAsync(_folder, _folderResult, ProcessorSettings.DefaultWatchFolder);

    private Task<FolderCheck.Result> CheckBoInBoxAsync() =>
        CheckFolderAsync(_boInBoxFolder, _boInBoxResult, ProcessorSettings.DefaultBoInBoxFolder);

    private static async Task<FolderCheck.Result> CheckFolderAsync(TextBox box, Label into, string usual)
    {
        var chosen = ServiceFolder.Resolve(box.Text, new WindowsDriveMap(), usual);
        if (!chosen.Ok)
        {
            into.Text = "✖ " + chosen.Problem;
            return new FolderCheck.Result(false, chosen.Problem, 0);
        }
        box.Text = chosen.Path;
        into.Text = "Checking…";
        var result = await Task.Run(() => FolderCheck.Check(chosen.Path, usual: usual));
        into.Text = (result.Ok ? "✔ " : "✖ ") + result.Message +
                             (chosen.Note.Length > 0 ? "\n" + chosen.Note : "") +
                             (ServiceFolder.IsShare(chosen.Path)
                                 ? "\nThis checks with your Windows login; the service reads the share as this computer (NetworkService)."
                                 : "");
        return result;
    }

    private async Task SaveSettingsAsync()
    {
        await Task.Yield();
        if (!ApiAddress.TryParse(_api.Text, out var api, out var error))
        {
            MessageBox.Show(this, error, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        await Busy(async () =>
        {
            var drives = new WindowsDriveMap();
            var chosen = ServiceFolder.Resolve(_folder.Text, drives);
            var chosenBoInBox = ServiceFolder.Resolve(_boInBoxFolder.Text, drives, ProcessorSettings.DefaultBoInBoxFolder);
            var problem = !chosen.Ok ? chosen.Problem
                : !_readBoInBox.Checked ? ""
                : !chosenBoInBox.Ok ? chosenBoInBox.Problem
                : ProcessorSettings.SameFolder(chosen.Path, chosenBoInBox.Path)
                    ? "BOOutBox and BOInBox are the same folder. Choose a folder of its own for each, or turn off \"Read BOInBox too\"."
                    : "";
            if (problem.Length == 0 && _deleteFromOutbox.Checked && ProcessorSettings.IsBoInBox(chosen.Path))
            {
                problem = "The BOOutBox folder is set to BOInBox, where the register still has to read its files. "
                          + "Choose the BOOutBox folder, or turn off \"Delete files from XMLGateway\".";
            }
            if (problem.Length > 0)
            {
                MessageBox.Show(this, problem, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            // Both at once: a share that does not answer takes its full time.
            var checks = _readBoInBox.Checked
                ? await Task.WhenAll(CheckOutBoxAsync(), CheckBoInBoxAsync())
                : [await CheckOutBoxAsync()];
            var failed = checks.Where(c => !c.Ok).Select(c => c.Message).ToList();
            if (failed.Count > 0 && MessageBox.Show(this,
                    string.Join("\n\n", failed) + "\n\nSave " + (failed.Count == 1 ? "this folder" : "these folders") + " anyway?", Text,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
            {
                return;
            }
            var settings = _setup.LoadSettings();
            var apiText = api.ToString().TrimEnd('/');
            var apiChanged = !string.Equals(settings.ApiUrl.TrimEnd('/'), apiText, StringComparison.OrdinalIgnoreCase);
            if (_deleteFromOutbox.Checked && !settings.DeleteFromOutbox
                && MessageBox.Show(this,
                    "Each file will be deleted from the Passport folder once it is copied to this computer.\n\n"
                    + "Modisoft or any other back office reading the same folder will stop seeing the files. "
                    + "Only do this when DineroBook is the only program reading them.\n\nDelete files from XMLGateway?",
                    Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            {
                _deleteFromOutbox.Checked = false;
                return;
            }
            settings.WatchFolder = chosen.Path;
            // Off, the folder is kept as typed: nothing reads it.
            settings.BoInBoxFolder = chosenBoInBox.Path.Length > 0 ? chosenBoInBox.Path : ProcessorSettings.DefaultBoInBoxFolder;
            settings.ReadBoInBox = _readBoInBox.Checked;
            settings.ApiUrl = apiText;
            settings.DeleteFromOutbox = _deleteFromOutbox.Checked;
            settings.DeleteFromInbox = _deleteFromInbox.Checked;
            // Turned on again, whatever waits in the temp folder simply goes
            // (owner, 2026-11-21): BOOutbox itself can hold files that are not
            // register files, and DineroBook keeps those aside (Developer tab)
            // without putting anything in its tables.
            settings.SendToDineroBook = _send.Checked;
            try
            {
                _setup.SaveSettings(settings);
                ManagerLog.Did($"Settings saved: BOOutBox {settings.WatchFolder}; BOInBox {settings.BoInBoxFolder}, read {settings.ReadBoInBox}; send {settings.SendToDineroBook} to {settings.ApiUrl}; delete in XMLGateway {settings.DeleteFromOutbox}, in the temp folder {settings.DeleteFromInbox}.");
                _api.Text = apiText;
                _folder.Text = settings.WatchFolder;
                _boInBoxFolder.Text = settings.BoInBoxFolder;
                ShowUnsaved();
                MessageBox.Show(this,
                    "Saved. The service uses the new settings within a few seconds." +
                    (apiChanged && settings.StoreId is not null ? "\n\nThe DineroBook address changed: connect again so the key matches it." : ""),
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidOperationException)
            {
                ManagerLog.Failed("Could not save the settings: " + Faults.Describe(ex));
                MessageBox.Show(this, "Could not save: " + Faults.Describe(ex), Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        });
    }

    private async Task InstallAsync()
    {
        var source = Path.Combine(AppContext.BaseDirectory, ServiceControl.ProcessorExe);
        await Busy(async () =>
        {
            _serviceResult.Text = "Installing…";
            try
            {
                var shortcut = await Task.Run(() =>
                {
                    var note = ServiceControl.InstallOrUpdate(source, _setup.SecureFolder);
                    var made = RegisterNoPrompt();
                    return note.Length > 0 ? "\n" + note : made;
                });
                _serviceResult.Text = $"✔ Installed and started as {ServiceControl.Account}. It starts by itself with Windows. " + shortcut;
                ManagerLog.Did(_serviceResult.Text);
            }
            catch (Exception ex)
            {
                _serviceResult.Text = "✖ " + Explain(ex);
                ManagerLog.Failed(_serviceResult.Text);
            }
        });
    }

    /// <summary>The no-prompt task and its desktop shortcut, for the Manager's
    /// copy in Program Files (the owner's LdPosService way). A failure here
    /// is only reported: the service is installed either way.</summary>
    private static string RegisterNoPrompt()
    {
        var manager = ServiceControl.InstalledManagerExe;
        if (!File.Exists(manager)) return "";
        try
        {
            NoPromptLaunch.Register(manager);
            return "Open this window from the \"DineroBook Manager\" shortcut on the desktop: no Windows prompt.";
        }
        catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or IOException
                                       or UnauthorizedAccessException or System.Runtime.InteropServices.COMException)
        {
            return "(The no-prompt desktop shortcut could not be made: " + Faults.Describe(ex) + ")";
        }
    }

    private async Task ServiceActionAsync(string doing, Action action, string done)
    {
        await Busy(async () =>
        {
            _serviceResult.Text = doing;
            try
            {
                await Task.Run(action);
                _serviceResult.Text = "✔ " + done;
                ManagerLog.Did(done);
            }
            catch (Exception ex)
            {
                _serviceResult.Text = "✖ " + Explain(ex);
                ManagerLog.Failed(_serviceResult.Text);
            }
        });
    }

    private async Task UninstallAsync()
    {
        await Task.Yield();
        if (MessageBox.Show(this, "Remove the DineroBook Processor service from this computer? Register files stop going to DineroBook.",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
        {
            return;
        }
        var forgetKey = File.Exists(_paths.AgentKey) && MessageBox.Show(this,
            "Also delete the saved upload key from this computer?\n\nRevoke it in DineroBook too: Account → Devices → Register computers.",
            Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes;
        await Busy(async () =>
        {
            _serviceResult.Text = "Removing…";
            try
            {
                await Task.Run(() =>
                {
                    ServiceControl.Uninstall();
                    NoPromptLaunch.Remove();
                });
                if (forgetKey) _setup.ForgetKey();
                _serviceResult.Text = "✔ Removed. The data folder (" + _paths.Root + ") was left in place.";
                ManagerLog.Did(_serviceResult.Text);
            }
            catch (Exception ex)
            {
                _serviceResult.Text = "✖ " + Explain(ex);
                ManagerLog.Failed(_serviceResult.Text);
            }
        });
    }

    private void ShowCacheSize()
    {
        try
        {
            _cacheSize.Text = "Sent-file lists: " + StateCache.Measure(_paths).Describe();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _cacheSize.Text = "";
        }
    }

    private async Task ClearCacheAsync()
    {
        await Task.Yield();
        if (MessageBox.Show(this,
                "Clear the cache?\n\n"
                + "The lists of files already copied and sent are deleted"
                + (_paths.IsCustom ? "" : " (the service is stopped meanwhile and started again)") + ". "
                + "A file still in a Passport folder or the temp folder is sent once more; "
                + "DineroBook answers \"duplicate\" for the ones it already has, so nothing is counted twice.",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
        {
            return;
        }
        await Busy(async () =>
        {
            _cacheResult.Text = "Clearing…";
            try
            {
                var cleared = await Task.Run(() =>
                {
                    // A test folder has no service of its own.
                    return _paths.IsCustom ? StateCache.Clear(_paths) : ServiceControl.WhileStopped(() => StateCache.Clear(_paths));
                });
                _cacheResult.Text = cleared.Files == 0
                    ? "The cache was already empty."
                    : $"Cleared {cleared.Describe()}.";
                ManagerLog.Did("Clear cache: " + _cacheResult.Text);
            }
            catch (Exception ex)
            {
                _cacheResult.Text = "✖ " + Explain(ex);
                ManagerLog.Failed("Clear cache: " + _cacheResult.Text);
            }
            ShowCacheSize();
        });
    }

    private static string Explain(Exception ex) => ex switch
    {
        // ERROR_SERVICE_LOGON_FAILED
        InvalidOperationException { InnerException: Win32Exception { NativeErrorCode: 1069 } } =>
            $"Windows could not start the service as {ServiceControl.Account}. [{Faults.Code(ex)}]",
        System.ServiceProcess.TimeoutException =>
            "The service did not answer in time. Look at the Log tab and the Windows Event Log (Application). [timeout]",
        _ => Faults.Describe(ex),
    };

    // ── Log ──

    private void LoadLogList()
    {
        var selected = (_logFiles.SelectedItem as LogFile)?.Name;
        _logFiles.Items.Clear();
        try
        {
            if (Directory.Exists(_paths.Logs))
            {
                // The service's (processor-…) first, then this window's (manager-…).
                foreach (var f in Directory.GetFiles(_paths.Logs, "*.log").Select(f => Path.GetFileName(f)).OrderDescending())
                {
                    _logFiles.Items.Add(new LogFile(f));
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _logText.Text = "Cannot list the logs: " + Faults.Describe(ex);
            return;
        }
        if (_logFiles.Items.Count == 0)
        {
            _logText.Text = "No log yet. The service writes one here once it runs: " + _paths.Logs;
            return;
        }
        _logFiles.SelectedItem = _logFiles.Items.Cast<LogFile>().FirstOrDefault(f => f.Name == selected) ?? _logFiles.Items[0];
    }

    /// <summary>A day's log, in words: "Service, Friday, December 25".</summary>
    private sealed record LogFile(string Name)
    {
        public override string ToString()
        {
            var parts = Path.GetFileNameWithoutExtension(Name).Split('-', 2);
            return parts.Length == 2 && DateTime.TryParseExact(parts[1], "yyyyMMdd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var day)
                ? (parts[0] == "manager" ? "This window" : "Service") + $", {day:D}"
                : Name;
        }
    }

    private void ShowLog()
    {
        if (_logFiles.SelectedItem is not LogFile { Name: var name }) return;
        try
        {
            var text = AtomicFile.TryReadShared(Path.Combine(_paths.Logs, name)) ?? "";
            var lines = text.Split('\n');
            if (_onlyProblems.Checked)
            {
                lines = Problems(lines).ToArray();
                if (lines.Length == 0) lines = ["No problems on this day."];
            }
            var tail = lines.Length > 2000 ? lines[^2000..] : lines;
            _logText.Text = string.Join("\n", tail).Replace("\r", "").Replace("\n", Environment.NewLine);
            _logText.SelectionStart = _logText.TextLength;
            _logText.ScrollToCaret();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _logText.Text = "Cannot read the log: " + Faults.Describe(ex);
        }
    }

    /// <summary>The warnings and errors, each with the lines that belong to it.</summary>
    private static IEnumerable<string> Problems(IEnumerable<string> lines)
    {
        var inside = false;
        foreach (var line in lines)
        {
            // "2026-12-25 21:00:43.725 ERROR …": the level is the third word.
            if (line.Length > 29 && char.IsAsciiDigit(line[0])) inside = line.AsSpan(24, 5).Trim() is not ("INFO" or "DEBUG" or "TRACE");
            if (inside) yield return line;
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) _timer.Dispose();
        base.Dispose(disposing);
    }
}
