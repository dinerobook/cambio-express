using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.ServiceProcess;
using DineroBook.Processor;
using DineroBook.Processor.Connect;

namespace DineroBook.Manager;

/// <summary>
/// DineroBook Manager's window. A store sees one page, Connection: connect to
/// DineroBook, and the Windows service. Everything else (where the register
/// is read, what is sent and deleted, the log) is behind "Advanced settings",
/// which opens with the superadmin's code (owner, 2026-12-27) until the
/// window closes. Changing anything asks Windows for administrator rights.
/// </summary>
internal sealed class MainForm : Form
{
    private readonly DataPaths _paths;
    private readonly IReadOnlyList<string> _args;
    private readonly MachineSetup _setup;
    private readonly System.Windows.Forms.Timer _timer = new() { Interval = 3000 };

    // Frame
    private const int Connection = 0, Advanced = 1, Log = 2;
    private readonly PageTab[] _tabs = [new("Connection"), new("Advanced settings"), new("Log")];
    private Control[] _pages = [];
    private readonly AppButton _elevate = new("Restart as administrator");

    /// <summary>The code was right: Advanced settings and the Log are there.</summary>
    private bool _advancedOpen;
    private readonly Label _advancedHint = Theme.Wrapping(font: Theme.Small, color: Theme.Muted, margin: Padding.Empty);
    private readonly AppButton _advanced = new("Advanced settings…");

    // Connection and Advanced settings
    private readonly StatePill _accountState = new();
    private readonly Label _account = Theme.Wrapping();
    private readonly AppButton _connect = new("Connect…");
    private readonly AppButton _test = new("Test connection");
    private readonly Label _testResult = Theme.Result();
    private readonly PlaceField _register = new(PlaceNames.Register, ProcessorSettings.DefaultWatchFolder);
    private readonly PlaceField _backOffice = new(PlaceNames.BackOffice, ProcessorSettings.DefaultBoInBoxFolder);
    /// <summary>What a back office writes for the register (owner,
    /// 2026-12-25). Off by default.</summary>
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
    private readonly Card _wrong = new(Theme.Warn.Fill, Theme.Warn.Fill, pad: 12) { Margin = Theme.Pad(3, 6, 0, 10) };
    private readonly Label _problem = Theme.Wrapping(font: Theme.Strong, color: Theme.Warn.Ink, margin: Padding.Empty);
    private readonly Label _toDo = Theme.Wrapping(color: Theme.Warn.Ink, margin: Theme.Pad(0, 4, 0, 0));
    /// <summary>Since when the service runs without a word, for the register
    /// (0) and the back office (1).</summary>
    private readonly DateTimeOffset?[] _silentSince = new DateTimeOffset?[2];
    private readonly AppButton _install = new("Install / Update");
    private readonly AppButton _start = new("Start");
    private readonly AppButton _stop = new("Stop");
    private readonly AppButton _restart = new("Restart");
    private readonly AppButton _uninstall = new("Uninstall");
    private readonly Label _serviceResult = Theme.Result();
    private readonly AppButton _clearCache = new("Clear cache");
    private readonly Label _cacheSize = Theme.Wrapping(font: Theme.Small, color: Theme.Muted);
    private readonly Label _cacheResult = Theme.Result();
    private readonly ToolTip _tips = new() { AutoPopDelay = 20000 };

    /// <summary>The person at the store has no code for them.</summary>
    private const string SettingsAgain = "Call DineroBook support: Advanced settings have to be looked at and saved again.";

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
        // Room for the cards, but never more than the screen.
        var screen = Screen.PrimaryScreen?.WorkingArea.Size ?? new Size(1024, 700);
        MinimumSize = new Size(Math.Min(Theme.Px(560), screen.Width), Math.Min(Theme.Px(480), screen.Height));
        Size = new Size(Math.Min(Theme.Px(980), screen.Width), Math.Min(Theme.Px(740), screen.Height));
        StartPosition = FormStartPosition.CenterScreen;

        _pages = [BuildConnection(), BuildAdvanced(), BuildLog()];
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
        ShowAdvanced(false);

        _timer.Tick += (_, _) => RefreshStatus();
        Load += (_, _) =>
        {
            LoadSettingsIntoForm();
            RefreshStatus();
            Open(Connection);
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
        if (page == Advanced) ShowCacheSize();
        if (page == Log) LoadLogList();
    }

    /// <summary>Advanced settings and the Log are on the bar, or not there
    /// at all.</summary>
    private void ShowAdvanced(bool open)
    {
        _advancedOpen = open;
        _tabs[Advanced].Visible = _tabs[Log].Visible = open;
        _advanced.Text = open ? "Close advanced settings" : "Advanced settings…";
        _advancedHint.Text = open
            ? "Advanced settings and the log are open until this window closes."
            : "For DineroBook support. They open with a code.";
    }

    private async Task AdvancedAsync()
    {
        await Task.Yield();
        if (!_advancedOpen)
        {
            using var dialog = new AdvancedCodeForm(ApiAddress.TryParse(_setup.LoadSettings().ApiUrl, out var api, out _) ? api : null);
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            ManagerLog.Did("Advanced settings opened with the code.");
            LoadSettingsIntoForm(); // as they are now, not as they were when the window opened
            ShowAdvanced(true);
            Open(Advanced);
            return;
        }
        if (Unsaved() && MessageBox.Show(this, "You have changes that are not saved yet. Close without saving them?", Text,
                MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
        {
            return;
        }
        ShowAdvanced(false);
        LoadSettingsIntoForm();
    }

    /// <summary>Ctrl+Tab and Ctrl+Shift+Tab turn the pages.</summary>
    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        if (!_advancedOpen || (keyData & ~Keys.Shift) != (Keys.Control | Keys.Tab)) return base.ProcessCmdKey(ref msg, keyData);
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

    private static Card TitledCard(string title, StatePill? state, params Control[] content)
    {
        var card = new Card();
        var heading = Theme.Wrapping(title, Theme.Title, margin: Theme.Pad(0, 0, 0, 8));
        card.Controls.Add(state is null ? heading : Theme.Fill(heading, state));
        foreach (var c in content) card.Controls.Add(c);
        return card;
    }

    /// <summary>All a store needs, in the order a new computer needs it.</summary>
    private Control BuildConnection()
    {
        var connect = TitledCard("1. Connect to DineroBook", _accountState,
            _account, Theme.Buttons(_connect, _test), _testResult);

        _wrong.Controls.Add(_problem);
        _wrong.Controls.Add(_toDo);
        _wrong.Show(false);
        var service = TitledCard("2. Windows service", _servicePill,
            _serviceState, _wrong, Theme.Buttons(_install, _start, _stop, _restart, _uninstall), _serviceResult);

        _advancedHint.Dock = DockStyle.None;
        _advancedHint.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        var advanced = Theme.Fill(_advancedHint, _advanced);

        _tips.SetToolTip(_install, "Runs as NetworkService and reads the register as this computer: no Windows password to type.");
        _connect.Click += async (_, _) => await ConnectAsync();
        _test.Click += async (_, _) => await TestConnectionAsync();
        _install.Click += async (_, _) => await InstallAsync();
        _start.Click += async (_, _) => await ServiceActionAsync("Starting…", ServiceControl.Start, "Started.");
        _stop.Click += async (_, _) => await ServiceActionAsync("Stopping…", ServiceControl.Stop, "Stopped.");
        _restart.Click += async (_, _) => await ServiceActionAsync("Restarting…", ServiceControl.Restart, "Restarted.");
        _uninstall.Click += async (_, _) => await UninstallAsync();
        _advanced.Click += async (_, _) => await AdvancedAsync();
        return Scrolling(connect, service, advanced);
    }

    private static Panel Scrolling(params Control[] cards)
    {
        var stack = Theme.Stack(cards);
        stack.Dock = DockStyle.Top;
        var scroll = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = Theme.Pad(18, 18, 18, 4), TabIndex = 0 };
        scroll.Controls.Add(stack);
        return scroll;
    }

    private Control BuildAdvanced()
    {
        // One short line for each setting; the details are in its tooltip
        // (owner, 2026-11-20: no walls of text, no empty space).
        // Neither says its address (owner, 2026-12-27).
        _backOffice.Margin = Theme.Pad(0, 10, 0, 0);
        _backOffice.Show(false);
        _readBoInBox.CheckedChanged += (_, _) => _backOffice.Show(_readBoInBox.Checked);
        var places = TitledCard("Register", null,
            _register,
            Theme.Rule(),
            Theme.Setting("Send back office changes too", "Item and price changes a back office sends to the register. Only read, never changed.", _readBoInBox),
            _backOffice);

        var files = TitledCard("Sending and files", null,
            Theme.Setting("Send to DineroBook", "Off: files are only collected in the temp folder.", _send),
            Theme.Rule(),
            Theme.Setting("Delete files from the register", "Once copied. Keep off while Modisoft or another back office reads them too.", _deleteFromOutbox),
            Theme.Rule(),
            Theme.Setting("Delete files from the temp folder", "Once sent. Off: sent files are kept in the archive folder.", _deleteFromInbox),
            Theme.Rule(),
            Theme.Field("DineroBook address", "Change it only when DineroBook support asks you to.", _api),
            Theme.Rule(),
            Theme.Buttons(_openTemp, _clearCache), _cacheSize, _cacheResult);

        // Save stays in view: every switch and box above waits for it.
        _unsaved.Dock = DockStyle.None;
        _unsaved.Anchor = AnchorStyles.Left | AnchorStyles.Right;
        var footer = Theme.Fill(_unsaved, _save);
        footer.Dock = DockStyle.Bottom;
        footer.BackColor = Theme.Surface;
        footer.Padding = Theme.Pad(18, 6, 10, 6);
        footer.TabIndex = 1;
        var page = new Panel();
        page.Controls.Add(Scrolling(places, files));
        page.Controls.Add(footer);
        _api.TextChanged += (_, _) => ShowUnsaved();
        foreach (var place in new[] { _register, _backOffice }) place.AddressChanged += (_, _) => ShowUnsaved();
        foreach (var on in new[] { _readBoInBox, _send, _deleteFromOutbox, _deleteFromInbox }) on.CheckedChanged += (_, _) => ShowUnsaved();

        _tips.SetToolTip(_readBoInBox,
            "On: item changes, fuel prices and report requests are copied and sent to DineroBook too,\n"
            + "at the same time as the register's own files. Neither waits for the other.\n"
            + "Off: they are left alone.");
        _tips.SetToolTip(_send,
            "On: every file is sent to DineroBook.\n"
            + "Off: files are only collected in the temp folder.\n"
            + "Nothing is sent and no connection is needed. Turned on again, the files waiting there are sent,\n"
            + "then every file still at the register once more.");
        _tips.SetToolTip(_openTemp, "The files copied from the register and not sent yet.");
        _openTemp.Click += (_, _) => OpenFolder(_paths.Inbox);
        _tips.SetToolTip(_deleteFromOutbox,
            "Every file is copied to this computer the moment the register finishes it, and sent from there.\n"
            + "On: the original is deleted from the register once the copy is safe, the way Modisoft's service works.\n"
            + "The older files still there go too: each is copied once more, then deleted.\n"
            + "Off: the register is only read. Keep it off while Modisoft or another back office reads the same files.");
        _tips.SetToolTip(_deleteFromInbox,
            "On: a copy is deleted as soon as DineroBook has the file.\n"
            + "Off: it is kept in the archive folder, one folder a day.");

        _tips.SetToolTip(_clearCache,
            "Deletes the lists of files already copied and sent (sent.txt, skipped.txt, collected\\*.txt).\n"
            + "The service is stopped meanwhile and started again.\n"
            + "Settings, the key, the logs, files still to send and the archive stay.");

        _save.Click += async (_, _) => await SaveSettingsAsync();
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

    // ── What is shown ──

    private void LoadSettingsIntoForm()
    {
        var settings = _setup.LoadSettings();
        _register.Load(settings.WatchFolder);
        _backOffice.Load(settings.BoInBoxFolder);
        _readBoInBox.Checked = settings.ReadBoInBox;
        _api.Text = settings.ApiUrl;
        _deleteFromOutbox.Checked = settings.DeleteFromOutbox;
        _deleteFromInbox.Checked = settings.DeleteFromInbox;
        _send.Checked = settings.SendToDineroBook;
        ShowUnsaved();
        UpdateEnabled();
    }

    /// <summary>The boxes and switches differ from what is saved.</summary>
    private bool Unsaved()
    {
        var saved = _setup.LoadSettings();
        return !ProcessorSettings.SameFolder(_register.Address, saved.WatchFolder)
                      || !Same(_api.Text, saved.ApiUrl)
                      || _readBoInBox.Checked != saved.ReadBoInBox
                      || _readBoInBox.Checked && !ProcessorSettings.SameFolder(_backOffice.Address, saved.BoInBoxFolder)
                      || _send.Checked != saved.SendToDineroBook
                      || _deleteFromOutbox.Checked != saved.DeleteFromOutbox
                      || _deleteFromInbox.Checked != saved.DeleteFromInbox;

        static bool Same(string a, string b) =>
            string.Equals(a.Trim().TrimEnd('/', '\\'), b.Trim().TrimEnd('/', '\\'), StringComparison.OrdinalIgnoreCase);
    }

    private void ShowUnsaved()
    {
        var changed = Unsaved();
        _unsaved.Text = changed ? "You have changes that are not saved yet." : "Everything is saved.";
        _unsaved.ForeColor = changed ? Theme.Warn.Ink : Theme.Muted;
        _save.Main = changed;
        _unsaved.Font = changed ? Theme.Strong : Theme.Small;
    }

    private void RefreshStatus()
    {
        var settings = _setup.LoadSettings();
        var service = SafeQuery();
        var damaged = _setup.SettingsProblem.Length > 0;
        var connected = settings.StoreName.Length > 0;
        _accountState.Show(connected ? "Connected" : "Not connected", connected ? Theme.Good : Theme.Bad);
        _account.Text = damaged
            ? _setup.SettingsProblem + " " + SettingsAgain
            : connected
            ? $"This computer sends {settings.StoreName}'s register files" +
              (settings.KeyLabel.Length > 0 ? $" (key “{settings.KeyLabel}”)." : ".")
            : "On DineroBook, open Account → Devices → Connect a computer. Then choose Connect here and scan the code.";
        _connect.Text = connected ? "Connect again…" : "Connect…";
        _connect.Main = !connected && !damaged;

        var running = service.Status == ServiceControllerStatus.Running;
        _servicePill.Show(service.Describe(), running ? Theme.Good : service.Status is null or ServiceControllerStatus.Stopped ? Theme.Bad : Theme.Warn);
        _serviceState.Text = !service.Installed
            ? "It reads the register and sends its files, also when nobody is signed in to Windows."
            : service.NeedsNewAccount
                ? $"Installed by an older DineroBook Manager: choose Install / Update to run it as {ServiceControl.Account}."
                : "It starts by itself with Windows."
                  + (settings.SendToDineroBook ? "" : " Sending is turned off in Advanced settings: the register's data is only collected.");
        // A test folder has no service of its own: the program runs in a
        // window, and what it wrote last is what counts.
        var speaks = running || _paths.IsCustom;
        if (!speaks) Array.Clear(_silentSince);
        ShowProblem(speaks && connected && !damaged ? Problem(settings) : null);
        _tips.SetToolTip(_serviceState, service.Installed ? $"Runs as {service.Account}. Program: {service.ImagePath}" : "");
        _install.Main = connected && (!service.Installed || service.NeedsNewAccount);
        _start.Main = service.Installed && !service.NeedsNewAccount && service.Status == ServiceControllerStatus.Stopped;
        UpdateEnabled(service);
    }

    /// <summary>What the running service says is wrong, the register first.</summary>
    private StatusWords.Trouble? Problem(ProcessorSettings settings)
    {
        var now = DateTimeOffset.UtcNow;
        var outBox = ProcessorStatus.TryRead(_paths.Status);
        if (Read(PlaceNames.Register, 0, outBox, tooOld: false) is { } trouble) return trouble;
        if (!settings.ReadBoInBox) return null;
        var inBox = ProcessorStatus.TryRead(_paths.ForBoInBox().Status);
        return Read(PlaceNames.BackOffice, 1, inBox, ProcessorStatus.TooOldForBoInBox(outBox, inBox, now));

        StatusWords.Trouble? Read(string place, int which, ProcessorStatus? status, bool tooOld)
        {
            // Windows says it runs: "stopped" is what the run before wrote last.
            if (!_paths.IsCustom && status?.State == ProcessorState.Stopped) status = null;
            if (status is not null) _silentSince[which] = null;
            else _silentSince[which] ??= now;
            return StatusWords.For(status, now, now - (_silentSince[which] ?? now), tooOld, place);
        }
    }

    private void ShowProblem(StatusWords.Trouble? trouble)
    {
        _problem.Text = trouble?.Problem ?? "";
        _toDo.Text = trouble is { ToDo.Length: > 0 } ? "What to do: " + trouble.ToDo : "";
        _toDo.Show(_toDo.Text.Length > 0);
        _wrong.Show(trouble is not null);
    }

    private void UpdateEnabled(ServiceControl.Info? info = null)
    {
        info ??= SafeQuery();
        var admin = Elevation.IsElevated;
        var canWrite = _setup.CanWrite;
        _connect.Enabled = canWrite && !_busy;
        // Closing puts the saved settings back in the boxes: not while Save reads them.
        _advanced.Enabled = !_busy;
        _save.Enabled = canWrite && !_busy;
        _readBoInBox.Enabled = canWrite && !_busy;
        _register.CanChange = canWrite && !_busy;
        _backOffice.CanChange = canWrite && !_busy;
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

    // ── What the buttons do ──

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
            MessageBox.Show(this, _setup.SettingsProblem + "\n\n" + SettingsAgain, Text,
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (!ApiAddress.TryParse(settings.ApiUrl, out var api, out var error))
        {
            MessageBox.Show(this, "The DineroBook address on this computer is not right: " + error + "\n\n" + SettingsAgain, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        // Closed, the boxes hold nothing of anybody's: only what was saved when they were filled.
        if (!_advancedOpen) LoadSettingsIntoForm();
        if (!string.Equals(_api.Text.Trim().TrimEnd('/'), settings.ApiUrl.TrimEnd('/'), StringComparison.OrdinalIgnoreCase))
        {
            MessageBox.Show(this, "Save Advanced settings first, so the key is made for the address shown there.", Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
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
                    : "\n\nNext: Install / Update the Windows service below.";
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
        if (!_advancedOpen) LoadSettingsIntoForm();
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
            var chosen = ServiceFolder.Resolve(_register.Address, drives);
            var chosenBoInBox = ServiceFolder.Resolve(_backOffice.Address, drives);
            var problem = !chosen.Ok ? chosen.Problem
                : !_readBoInBox.Checked ? ""
                : !chosenBoInBox.Ok ? chosenBoInBox.Problem
                : ProcessorSettings.SameFolder(chosen.Path, chosenBoInBox.Path)
                    ? "The register and the back office have the same address. Give each its own, or turn off \"Send back office changes too\"."
                    : "";
            if (problem.Length == 0 && _deleteFromOutbox.Checked && ProcessorSettings.IsBoInBox(chosen.Path))
            {
                problem = "The register's address is the back office's, and the register still has to read what is there. "
                          + "Change the register's address, or turn off \"Delete files from the register\".";
            }
            if (problem.Length > 0)
            {
                MessageBox.Show(this, problem, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            // Both at once: a share that does not answer takes its full time.
            var checks = _readBoInBox.Checked
                ? await Task.WhenAll(_register.CheckAsync(), _backOffice.CheckAsync())
                : [await _register.CheckAsync()];
            var failed = checks.Where(c => !c.Ok).Select(c => c.Message).ToList();
            if (failed.Count > 0 && MessageBox.Show(this,
                    string.Join("\n\n", failed) + "\n\nSave anyway?", Text,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
            {
                return;
            }
            var settings = _setup.LoadSettings();
            var apiText = api.ToString().TrimEnd('/');
            var apiChanged = !string.Equals(settings.ApiUrl.TrimEnd('/'), apiText, StringComparison.OrdinalIgnoreCase);
            if (_deleteFromOutbox.Checked && !settings.DeleteFromOutbox
                && MessageBox.Show(this,
                    "Each file will be deleted from the register once it is copied to this computer. "
                    + "The older files still there go too: each is copied once more, then deleted.\n\n"
                    + "Modisoft or any other back office that reads the same files will stop seeing them. "
                    + "Only do this when DineroBook is the only program reading them.\n\nDelete files from the register?",
                    Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            {
                _deleteFromOutbox.Checked = false;
                return;
            }
            settings.WatchFolder = chosen.Path;
            // Off, the address is kept as given: nothing reads it.
            settings.BoInBoxFolder = chosenBoInBox.Path.Length > 0 ? chosenBoInBox.Path : ProcessorSettings.DefaultBoInBoxFolder;
            settings.ReadBoInBox = _readBoInBox.Checked;
            settings.ApiUrl = apiText;
            settings.DeleteFromOutbox = _deleteFromOutbox.Checked;
            settings.DeleteFromInbox = _deleteFromInbox.Checked;
            // Turned on again, whatever waits in the temp folder simply goes
            // (owner, 2026-11-21): the register's folder can hold files that are not
            // register files, and DineroBook keeps those aside (Developer tab)
            // without putting anything in its tables.
            settings.SendToDineroBook = _send.Checked;
            try
            {
                _setup.SaveSettings(settings);
                ManagerLog.Did($"Settings saved: register read at {PlaceNames.At(settings.WatchFolder)}; back office at {PlaceNames.At(settings.BoInBoxFolder)}, read {settings.ReadBoInBox}; send {settings.SendToDineroBook} to {settings.ApiUrl}; delete from the register {settings.DeleteFromOutbox}, in the temp folder {settings.DeleteFromInbox}.");
                _api.Text = apiText;
                _register.Address = settings.WatchFolder;
                _backOffice.Address = settings.BoInBoxFolder;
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
                _serviceResult.Text = "✔ Removed. What it kept on this computer was left in place.";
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
                + "A file still at the register or in the temp folder is sent once more; "
                + "DineroBook answers \"duplicate\" for the ones it already has, so nothing is counted twice. "
                + "New sales wait their turn behind them: with thousands of files that can take hours.",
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
            "The service did not answer in time. Try again. If this stays, call DineroBook support. [timeout]",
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
            // An older version wrote the register's address in it.
            var text = PlaceNames.Hide(AtomicFile.TryReadShared(Path.Combine(_paths.Logs, name)) ?? "");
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
