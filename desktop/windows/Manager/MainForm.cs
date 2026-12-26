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

    // Banner
    private readonly Panel _banner = new() { Dock = DockStyle.Top, Height = 44, BackColor = SystemColors.Info, Padding = new Padding(10, 8, 10, 8) };
    private readonly Button _elevate = new() { Text = "Restart as administrator", AutoSize = true, Dock = DockStyle.Right };

    // Status
    private readonly Dictionary<string, Label> _values = new();
    /// <summary>About the computer as a whole.</summary>
    private static readonly string[] ServiceRows = ["Service", "Store", "DineroBook"];
    /// <summary>One line per Passport folder, each with its own figure.</summary>
    private static readonly string[] FolderRows =
    [
        "Now", "What to do", "Folder", "Last upload", "Sent today", "Waiting", "Skipped", "Missed", "Last problem", "Updated",
    ];
    private const string OutBox = "BOOutBox";
    private const string InBox = "BOInBox";

    // Setup
    private readonly Label _account = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly Button _connect = new() { Text = "Connect…", AutoSize = true };
    private readonly Button _test = new() { Text = "Test connection", AutoSize = true };
    private readonly Label _testResult = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly TextBox _folder = new()
    {
        Width = 430,
        AccessibleName = "BOOutBox folder",
        PlaceholderText = ProcessorSettings.DefaultWatchFolder,
    };
    private readonly Button _browse = new() { Text = "Browse…", AutoSize = true, AccessibleName = "Browse for the BOOutBox folder" };
    private readonly Button _check = new() { Text = "Check", AutoSize = true, AccessibleName = "Check the BOOutBox folder" };
    private readonly Label _folderResult = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly TextBox _boInBoxFolder = new()
    {
        Width = 430,
        AccessibleName = "BOInBox folder",
        PlaceholderText = ProcessorSettings.DefaultBoInBoxFolder,
    };
    private readonly Button _browseBoInBox = new() { Text = "Browse…", AutoSize = true, AccessibleName = "Browse for the BOInBox folder" };
    private readonly Button _checkBoInBox = new() { Text = "Check", AutoSize = true, AccessibleName = "Check the BOInBox folder" };
    private readonly Label _boInBoxResult = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    /// <summary>The second folder (owner, 2026-12-25). Off by default.</summary>
    private readonly ToggleSwitch _readBoInBox = new()
    {
        AutoSize = true,
        Text = "Read BOInBox too",
        Margin = new Padding(3, 4, 3, 0),
    };
    private readonly TextBox _api = new() { Width = 300, AccessibleName = "DineroBook address" };
    /// <summary>"Send to DineroBook": off, files are only collected in the
    /// temp folder (owner, 2026-11-20).</summary>
    private readonly ToggleSwitch _send = new()
    {
        AutoSize = true,
        Text = "Send",
        AccessibleName = "Send to DineroBook",
        Margin = new Padding(12, 5, 3, 0),
    };
    private readonly Button _openTemp = new() { Text = "Open temp folder", AutoSize = true };
    private readonly Label _sendOffHint = new()
    {
        AutoSize = true,
        Margin = new Padding(3, 0, 3, 4),
        ForeColor = SystemColors.GrayText,
        Text = "Send is off: files are only collected in the temp folder.",
        Visible = false,
    };
    private readonly ToggleSwitch _deleteFromOutbox = new()
    {
        AutoSize = true,
        Text = "Delete files from XMLGateway once copied (BOOutBox only)",
        Margin = new Padding(3, 8, 3, 0),
    };
    private readonly ToggleSwitch _deleteFromInbox = new()
    {
        AutoSize = true,
        Text = "Delete files from the temp folder once sent",
        Margin = new Padding(3, 4, 3, 0),
    };
    private readonly Button _save = new() { Text = "Save settings", AutoSize = true };
    private readonly Label _serviceState = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly Button _install = new() { Text = "Install / Update", AutoSize = true };
    private readonly Button _start = new() { Text = "Start", AutoSize = true };
    private readonly Button _stop = new() { Text = "Stop", AutoSize = true };
    private readonly Button _restart = new() { Text = "Restart", AutoSize = true };
    private readonly Button _uninstall = new() { Text = "Uninstall", AutoSize = true };
    private readonly Label _serviceResult = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly Button _clearCache = new() { Text = "Clear cache", AutoSize = true };
    private readonly Label _cacheSize = new() { AutoSize = true, Margin = new Padding(3, 8, 3, 0) };
    private readonly Label _cacheResult = new() { AutoSize = true, MaximumSize = new Size(620, 0) };
    private readonly ToolTip _tips = new() { AutoPopDelay = 20000 };

    // Log
    private readonly ComboBox _logFiles = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 260 };
    private readonly TextBox _logText = new()
    {
        Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Both, WordWrap = false, Dock = DockStyle.Fill,
        Font = new Font("Consolas", 9f), BackColor = SystemColors.Window,
    };

    private bool _busy;

    public MainForm(DataPaths paths, IReadOnlyList<string> args)
    {
        _paths = paths;
        _args = args;
        _setup = new MachineSetup(paths);

        Text = "DineroBook Manager" + (paths.IsCustom ? $" — test folder {paths.Root}" : "");
        ClientSize = new Size(720, 600);
        MinimumSize = new Size(640, 480);
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 9.75f);

        var tabs = new TabControl { Dock = DockStyle.Fill };
        tabs.TabPages.Add(BuildStatus());
        tabs.TabPages.Add(BuildSetup());
        tabs.TabPages.Add(BuildLog());
        Controls.Add(tabs);
        BuildBanner();
        Controls.Add(_banner);

        _timer.Tick += (_, _) => RefreshStatus();
        tabs.SelectedIndexChanged += (_, _) =>
        {
            if (tabs.SelectedIndex == 1) ShowCacheSize();
            if (tabs.SelectedIndex == 2) LoadLogList();
        };
        Load += (_, _) =>
        {
            LoadSettingsIntoForm();
            ShowCacheSize();
            RefreshStatus();
            _timer.Start();
        };
    }

    // ── Layout ──

    private void BuildBanner()
    {
        var text = new Label
        {
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleLeft,
            // Says the next step: the one prompt before Install, or the
            // no-prompt shortcut Install made.
            Text = _paths.IsCustom
                ? "Test folder: the key and settings are saved there. The service needs administrator rights."
                : File.Exists(NoPromptLaunch.DesktopShortcut)
                    ? "Viewing only. Open the DineroBook Manager shortcut on the desktop."
                    : "Viewing only. Restart as administrator once, then Install / Update.",
        };
        _tips.SetToolTip(text,
            "Install / Update puts a DineroBook Manager shortcut on the desktop.\n"
            + "That shortcut opens this window with administrator rights, without the Windows prompt.");
        _banner.Controls.Add(text);
        _banner.Controls.Add(_elevate);
        _banner.Visible = !Elevation.IsElevated;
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
    }

    private TabPage BuildStatus()
    {
        // The computer first, then one column per Passport folder.
        var page = new TabPage("Status") { Padding = new Padding(12), AutoScroll = true };
        var grid = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 3 };
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        var line = 0;
        foreach (var row in ServiceRows)
        {
            grid.Controls.Add(Heading(row), 0, line);
            var value = Value(row, 520);
            grid.Controls.Add(value, 1, line);
            grid.SetColumnSpan(value, 2);
            line++;
        }
        grid.Controls.Add(Heading(OutBox, 14), 1, line);
        grid.Controls.Add(Heading(InBox, 14), 2, line);
        line++;
        foreach (var row in FolderRows)
        {
            grid.Controls.Add(_values[Key("", row)] = Heading(row), 0, line);
            grid.Controls.Add(Value(Key(OutBox, row), 260), 1, line);
            grid.Controls.Add(Value(Key(InBox, row), 260), 2, line);
            line++;
        }
        page.Controls.Add(grid);
        return page;

        Label Heading(string text, int top = 6) =>
            new() { Text = text, AutoSize = true, Font = new Font(Font, FontStyle.Bold), Margin = new Padding(3, top, 3, 6) };

        Label Value(string key, int width) =>
            _values[key] = new Label { AutoSize = true, MaximumSize = new Size(width, 0), Margin = new Padding(3, 6, 3, 6), Text = "—" };
    }

    private static string Key(string folder, string row) => folder + "/" + row;

    private static GroupBox Group(string title, Control content) =>
        new()
        {
            Text = title,
            AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Dock = DockStyle.Top,
            Padding = new Padding(10, 6, 10, 10),
            Controls = { content },
        };

    private static FlowLayoutPanel Column() => new()
    {
        AutoSize = true,
        AutoSizeMode = AutoSizeMode.GrowAndShrink,
        FlowDirection = FlowDirection.TopDown,
        WrapContents = false,
        Dock = DockStyle.Fill,
    };

    /// <summary>A short grey line under a switch, lined up with its text.</summary>
    private static Label Hint(string text) => new()
    {
        AutoSize = true,
        Margin = new Padding(47, 0, 3, 6),
        ForeColor = SystemColors.GrayText,
        Text = text,
    };

    /// <summary>Result lines take no room until they have something to say.</summary>
    private static void HideWhenEmpty(params Label[] labels)
    {
        foreach (var label in labels)
        {
            label.Visible = label.Text.Length > 0;
            label.TextChanged += (_, _) => label.Visible = label.Text.Length > 0;
        }
    }

    private static FlowLayoutPanel Row(params Control[] controls)
    {
        var row = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, WrapContents = false, Margin = new Padding(0) };
        row.Controls.AddRange(controls);
        return row;
    }

    private TabPage BuildSetup()
    {
        var page = new TabPage("Setup") { Padding = new Padding(8), AutoScroll = true };

        var account = Column();
        account.Controls.Add(_account);
        account.Controls.Add(Row(_connect, _test));
        account.Controls.Add(_testResult);

        // One short line under each setting; the details are in its tooltip
        // (owner, 2026-11-20: no walls of text, no empty space).
        var folder = Column();
        folder.Controls.Add(new Label { AutoSize = true, Text = "BOOutBox: what the register writes" });
        folder.Controls.Add(Row(_folder, _browse, _check));
        folder.Controls.Add(_folderResult);
        folder.Controls.Add(new Label { AutoSize = true, Text = "BOInBox: what a back office writes for the register", Margin = new Padding(3, 8, 3, 0) });
        folder.Controls.Add(Row(_boInBoxFolder, _browseBoInBox, _checkBoInBox));
        folder.Controls.Add(_boInBoxResult);
        folder.Controls.Add(_readBoInBox);
        folder.Controls.Add(Hint("Only read: nothing is ever written or deleted in BOInBox."));
        folder.Controls.Add(Row(new Label { AutoSize = true, Text = "DineroBook address:", Margin = new Padding(3, 7, 3, 0) }, _api, _send));
        folder.Controls.Add(_sendOffHint);
        folder.Controls.Add(_deleteFromOutbox);
        folder.Controls.Add(Hint("Keep off while Modisoft reads the same folder."));
        folder.Controls.Add(_deleteFromInbox);
        folder.Controls.Add(Hint("Off: sent files are kept in the archive folder."));
        folder.Controls.Add(Row(_save, _openTemp));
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
        _send.CheckedChanged += (_, _) => ShowSendState();
        _openTemp.Click += (_, _) =>
        {
            try
            {
                Directory.CreateDirectory(_paths.Inbox);
                Process.Start(new ProcessStartInfo("explorer.exe") { ArgumentList = { _paths.Inbox }, UseShellExecute = false });
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception)
            {
                MessageBox.Show(this, "Cannot open " + _paths.Inbox + ": " + Faults.Describe(ex), Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        };
        _tips.SetToolTip(_deleteFromOutbox,
            "Every file is copied to this computer the moment Passport finishes it, and sent from there.\n"
            + "On: the original is deleted from BOOutbox once the copy is safe, the way Modisoft's service works.\n"
            + "Off: BOOutbox is only read. Keep it off while Modisoft or another back office reads the same folder.");
        _tips.SetToolTip(_deleteFromInbox,
            "Temp folder: " + _paths.Inbox + "\n"
            + "On: a copy is deleted as soon as DineroBook has the file.\n"
            + "Off: it is kept in " + _paths.Archive + ", one folder a day.");

        var service = Column();
        service.Controls.Add(_serviceState);
        service.Controls.Add(Row(_install, _start, _stop, _restart, _uninstall));
        service.Controls.Add(_serviceResult);
        service.Controls.Add(Row(_clearCache, _cacheSize));
        service.Controls.Add(_cacheResult);
        _tips.SetToolTip(_install, "Runs as NetworkService and reads the Passport shares as this computer: no Windows password to type.");
        _tips.SetToolTip(_clearCache,
            "Deletes the lists of files already copied and sent, of both folders (sent.txt, skipped.txt, collected\\*.txt).\n"
            + "The service is stopped meanwhile and started again.\n"
            + "Settings, the key, the logs, files still to send and the archive stay.");
        HideWhenEmpty(_testResult, _folderResult, _boInBoxResult, _serviceResult, _cacheResult);

        // Added bottom-up: Dock=Top stacks the last one added on top.
        page.Controls.Add(Group("3. Windows service", service));
        page.Controls.Add(Group("2. Passport folders", folder));
        page.Controls.Add(Group("1. Connect to DineroBook", account));

        _connect.Click += async (_, _) => await ConnectAsync();
        _test.Click += async (_, _) => await TestConnectionAsync();
        _browse.Click += async (_, _) =>
        {
            await Task.Yield();
            Browse(_folder, _folderResult, ProcessorSettings.DefaultWatchFolder);
        };
        _check.Click += async (_, _) => await CheckOutBoxAsync();
        _browseBoInBox.Click += async (_, _) =>
        {
            await Task.Yield();
            Browse(_boInBoxFolder, _boInBoxResult, ProcessorSettings.DefaultBoInBoxFolder);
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

    private TabPage BuildLog()
    {
        var page = new TabPage("Log") { Padding = new Padding(8) };
        var refresh = new Button { Text = "Refresh", AutoSize = true };
        var open = new Button { Text = "Open log folder", AutoSize = true };
        var bar = Row(_logFiles, refresh, open);
        bar.Dock = DockStyle.Top;
        page.Controls.Add(_logText);
        page.Controls.Add(bar);
        refresh.Click += (_, _) => ShowLog();
        _logFiles.SelectedIndexChanged += (_, _) => ShowLog();
        open.Click += (_, _) =>
        {
            Directory.CreateDirectory(_paths.Logs);
            Process.Start(new ProcessStartInfo("explorer.exe") { ArgumentList = { _paths.Logs }, UseShellExecute = false });
        };
        return page;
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
        ShowSendState();
        UpdateEnabled();
    }

    /// <summary>With Send off the address is not used: grey it and say so.</summary>
    private void ShowSendState()
    {
        _sendOffHint.Visible = !_send.Checked;
        _api.ReadOnly = !_send.Checked;
    }


    private void RefreshStatus()
    {
        var settings = _setup.LoadSettings();
        ServiceControl.Info service;
        try
        {
            service = ServiceControl.Query();
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
        {
            service = new ServiceControl.Info(false, null, "", "");
        }

        Set("Service", service.Installed
            ? service.Describe() + (service.Account.Length > 0 ? $" (runs as {service.Account})" : "")
            : "Not installed — Setup → Install / Update");
        Set("Store", settings.StoreName.Length > 0
            ? settings.StoreName + (settings.ConnectedBy.Length > 0
                ? $" — connected with a code from {settings.ConnectedBy}" + (settings.ConnectedAt is { } at ? $" on {at.LocalDateTime:d}" : "")
                : "")
            : "Not connected — Setup → Connect");
        Set("DineroBook", settings.ApiUrl);
        ShowFolder(OutBox, settings.WatchFolder + (settings.DeleteFromOutbox
            ? " — each file is deleted there once it is copied"
            : " — files are copied, never changed there"), ProcessorStatus.TryRead(_paths.Status), service);
        if (settings.ReadBoInBox)
        {
            ShowFolder(InBox, settings.BoInBoxFolder + " — files are copied, never changed there",
                ProcessorStatus.TryRead(_paths.ForBoInBox().Status), service);
        }
        else
        {
            foreach (var row in FolderRows) Set(Key(InBox, row), "—");
            Set(Key(InBox, "Now"), "Off — Setup → Read BOInBox too");
        }

        // Takes no room while neither folder has anything to do.
        var advice = new[] { OutBox, InBox }.Any(f => _values[Key(f, "What to do")].Text != "—");
        foreach (var f in new[] { "", OutBox, InBox }) _values[Key(f, "What to do")].Visible = advice;

        _account.Text = settings.StoreName.Length > 0
            ? $"This computer sends {settings.StoreName}'s register files" +
              (settings.KeyLabel.Length > 0 ? $" (key “{settings.KeyLabel}”)." : ".")
            : "Not connected yet. On DineroBook, open Account → Devices → Connect a computer, then choose Connect here and scan the code.";
        _connect.Text = settings.StoreName.Length > 0 ? "Connect again…" : "Connect…";
        _serviceState.Text = !service.Installed
            ? "Not installed on this computer."
            : $"{service.Describe()}. Runs as {service.Account}. Program: {service.ImagePath}" +
              (service.NeedsNewAccount ? $"\nInstalled by an older DineroBook Manager: choose Install / Update to run it as {ServiceControl.Account}." : "");
        UpdateEnabled(service);
    }

    /// <summary>One folder's column on the Status tab, from the status file
    /// its own half of the service writes.</summary>
    private void ShowFolder(string folder, string where, ProcessorStatus? status, ServiceControl.Info service)
    {
        var running = service.Status == ServiceControllerStatus.Running;
        void Show(string row, string text) => Set(Key(folder, row), text);

        Show("Folder", where);
        if (status is null)
        {
            foreach (var row in FolderRows.Where(r => r != "Folder")) Show(row, "—");
            // A service from before BOInBox writes no status for it.
            if (running) Show("Now", folder == InBox ? "Not read yet. If this stays: Setup → Install / Update." : "Starting…");
            return;
        }
        var stale = running && DateTimeOffset.UtcNow - status.UpdatedAt > TimeSpan.FromMinutes(2);
        Show("Now", (!running && service.Installed ? "The service is not running. " : "")
                    + (stale ? "(not updated for a while) " : "") + status.Message);
        // Only for what is wrong now; "Last problem" may be long over.
        Show("What to do", (running || _paths.IsCustom) && Advice.For(status.Message) is { Length: > 0 } advice ? advice : "—");
        Show("Last upload", status.LastUploadAt is { } lu
            ? $"{status.LastUploadFile} at {lu.LocalDateTime:g} ({status.LastUploadResult})"
            : "None yet");
        Show("Sent today", status.TodayCount.ToString("N0", CultureInfo.CurrentCulture));
        Show("Waiting", status.Waiting.ToString("N0", CultureInfo.CurrentCulture)
                        + (status.Uploading > 0 ? $" ({status.Uploading} being sent now)" : ""));
        Show("Skipped", status.SkippedTotal == 0
            ? "0"
            : $"{status.SkippedTotal:N0} refused for good by DineroBook (see the Log)");
        Show("Missed", status.MissedTotal == 0
            ? "0"
            : $"{status.MissedTotal:N0} left the folder before they could be copied (another program took them first)");
        Show("Last problem", status.LastError.Length > 0
            ? $"{status.LastError} ({status.LastErrorAt?.LocalDateTime:g})"
            : "None");
        Show("Updated", status.UpdatedAt.LocalDateTime.ToString("G", CultureInfo.CurrentCulture)
                        + (status.Version.Length > 0 ? $" · Processor {status.Version}" : ""));
    }

    private void Set(string row, string text) => _values[row].Text = text;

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
                MessageBox.Show(this, result.Message + next, Text, MessageBoxButtons.OK, MessageBoxIcon.Information);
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
            _testResult.Text = string.Join("\n", lines.Select(Advice.Under));
            var tested = "Test connection: " + string.Join(" ", lines);
            if (lines.Any(l => l.StartsWith('✖'))) ManagerLog.Failed(tested);
            else ManagerLog.Did(tested);
        });
    }

    private void Browse(TextBox box, Label into, string usual)
    {
        using var dialog = new FolderBrowserDialog
        {
            Description = "Passport's folder, normally " + usual,
            UseDescriptionForTitle = true,
            ShowNewFolderButton = false,
        };
        if (Directory.Exists(box.Text)) dialog.InitialDirectory = box.Text;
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
            settings.WatchFolder = _folder.Text.Trim();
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
                    ServiceControl.InstallOrUpdate(source);
                    _setup.SecureFolder();
                    ServiceControl.Start();
                    return RegisterNoPrompt();
                });
                _serviceResult.Text = $"Installed and started as {ServiceControl.Account}. It starts by itself with Windows. " + shortcut;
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
                _serviceResult.Text = done;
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
                _serviceResult.Text = "Removed. The data folder (" + _paths.Root + ") was left in place.";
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
                    var info = _paths.IsCustom ? new ServiceControl.Info(false, null, "", "") : ServiceControl.Query();
                    var wasRunning = info.Installed && info.Status is ServiceControllerStatus.Running or ServiceControllerStatus.StartPending;
                    if (info.Installed) ServiceControl.Stop();
                    try
                    {
                        return StateCache.Clear(_paths);
                    }
                    finally
                    {
                        if (wasRunning) ServiceControl.Start();
                    }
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
        var selected = _logFiles.SelectedItem as string;
        _logFiles.Items.Clear();
        try
        {
            if (Directory.Exists(_paths.Logs))
            {
                // The service's (processor-…) first, then this window's (manager-…).
                foreach (var f in Directory.GetFiles(_paths.Logs, "*.log").Select(f => Path.GetFileName(f)).OrderDescending())
                {
                    _logFiles.Items.Add(f);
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
        _logFiles.SelectedItem = selected is not null && _logFiles.Items.Contains(selected) ? selected : _logFiles.Items[0];
    }

    private void ShowLog()
    {
        if (_logFiles.SelectedItem is not string name) return;
        try
        {
            var text = AtomicFile.TryReadShared(Path.Combine(_paths.Logs, name)) ?? "";
            var lines = text.Split('\n');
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

    protected override void Dispose(bool disposing)
    {
        if (disposing) _timer.Dispose();
        base.Dispose(disposing);
    }
}
