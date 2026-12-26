using System.Globalization;
using System.ServiceProcess;
using DineroBook.Processor;

namespace DineroBook.Manager;

/// <summary>
/// The Status page: is the service running, and one card per Passport
/// folder with its state in a word, what it is doing, what to do when
/// something is wrong, and its figures. A row with nothing to say takes no
/// room.
/// </summary>
internal sealed class StatusPage : Panel
{
    private readonly StatePill _servicePill = new();
    private readonly Label _service = Theme.Wrapping(font: Theme.Title);
    private readonly Label _store = Theme.Wrapping(color: Theme.Muted, margin: Padding.Empty);
    private readonly FolderCard _outBox = new("BOOutBox", "What the register writes");
    private readonly FolderCard _inBox = new("BOInBox", "What a back office writes for the register");

    private readonly AppButton _toSetup = new("Open Setup", main: true);
    private readonly TableLayoutPanel _folders = Theme.Grid(2);

    /// <summary>The next step is on the Setup page.</summary>
    public event EventHandler? SetupWanted;

    public StatusPage()
    {
        AutoScroll = true;
        BackColor = Theme.Page;
        Padding = Theme.Pad(18, 18, 18, 4);

        var service = new Card();
        service.Controls.Add(Theme.Fill(_service, _servicePill));
        service.Controls.Add(_store);
        _toSetup.Margin = Theme.Pad(3, 12, 0, 2);
        service.Controls.Add(_toSetup);
        _toSetup.Click += (_, _) => SetupWanted?.Invoke(this, EventArgs.Empty);

        Place(sideBySide: true);
        var page = Theme.Stack(service, _folders);
        page.Dock = DockStyle.Top;
        Controls.Add(page);
    }

    /// <summary>Two cards need room to be read; in a narrow window they
    /// stand under each other.</summary>
    protected override void OnSizeChanged(EventArgs e)
    {
        base.OnSizeChanged(e);
        if (Width == 0) return;
        var sideBySide = Width >= Theme.Px(740);
        if (sideBySide != (_folders.ColumnCount == 2)) Place(sideBySide);
    }

    private void Place(bool sideBySide)
    {
        _folders.SuspendLayout();
        _folders.Controls.Clear();
        _folders.ColumnStyles.Clear();
        _folders.ColumnCount = sideBySide ? 2 : 1;
        for (var i = 0; i < _folders.ColumnCount; i++) _folders.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f / _folders.ColumnCount));
        _outBox.Box.Margin = Theme.Pad(0, 0, sideBySide ? 6 : 0, 12);
        _inBox.Box.Margin = Theme.Pad(sideBySide ? 6 : 0, 0, 0, 12);
        _folders.Controls.Add(_outBox.Box);
        _folders.Controls.Add(_inBox.Box);
        _folders.ResumeLayout();
    }

    /// <param name="testFolder">No service of its own: the program runs in a
    /// window, and what it wrote last is what counts.</param>
    /// <param name="settingsProblem">settings.json is damaged, or "".</param>
    public void Show(ProcessorSettings settings, string settingsProblem, ServiceControl.Info service, bool testFolder,
        ProcessorStatus? outBox, ProcessorStatus? inBox)
    {
        var running = testFolder || service.Status == ServiceControllerStatus.Running;
        _store.Text = settingsProblem.Length > 0
            ? settingsProblem + " Look at every box on the Setup page, then choose Save settings."
            : (settings.StoreName.Length > 0
                          ? "Store: " + settings.StoreName
                            + (settings.ConnectedBy.Length > 0
                                ? $", connected with a code from {settings.ConnectedBy}"
                                  + (settings.ConnectedAt is { } at ? $" on {at.LocalDateTime:d}" : "")
                                : "")
                          + "\nSends to: " + (settings.SendToDineroBook ? settings.ApiUrl : "nowhere, Send to DineroBook is off in Setup")
                          : "The next step is on the Setup page.");

        var help = _outBox.Show(settings.WatchFolder, settings.DeletesOriginals, outBox, running, service.Installed || testFolder);
        if (settings.ReadBoInBox)
        {
            help |= _inBox.Show(settings.BoInBoxFolder, false, inBox, running, service.Installed || testFolder,
                tooOld: ProcessorStatus.TooOldForBoInBox(outBox, inBox, DateTimeOffset.UtcNow));
        }
        else
        {
            _inBox.ShowOff();
        }

        var connected = settings.StoreName.Length > 0;
        var stopped = !testFolder && (!service.Installed || service.Status == ServiceControllerStatus.Stopped);
        _service.Text = settingsProblem.Length > 0 ? "The settings cannot be read"
            : !connected ? "This computer is not connected to a store yet"
            : !service.Installed && !testFolder ? "The service is not installed yet"
            : stopped ? "The service is stopped"
            : !running ? "The service is " + service.Describe().ToLowerInvariant()
            : help ? "Something needs your attention"
            : !settings.SendToDineroBook ? "Files are collected, not sent"
            : "Everything is working";
        _servicePill.Show(testFolder ? "Test folder" : service.Describe(),
            testFolder ? Theme.Quiet : running ? Theme.Good : stopped ? Theme.Bad : Theme.Warn);
        _toSetup.Show(!connected || stopped || settingsProblem.Length > 0);
    }

    private sealed class FolderCard
    {
        private static readonly TimeSpan Late = TimeSpan.FromMinutes(2);

        /// <summary>Since when the service runs without a word about this folder.</summary>
        private DateTimeOffset? _silentSince;

        public readonly Card Box = new();
        private readonly StatePill _pill = new();
        private readonly Label _message = Theme.Wrapping(margin: Theme.Pad(0, 10, 0, 10));
        private readonly Card _advice = new(Theme.Warn.Fill, Theme.Warn.Fill, pad: 12);
        private readonly Label _adviceText = Theme.Wrapping(color: Theme.Warn.Ink, margin: Padding.Empty);
        private readonly TableLayoutPanel _figures = Theme.Grid(3);
        private readonly Label _sent = Figure();
        private readonly Label _waiting = Figure();
        private readonly Label _last = Figure();
        private readonly TableLayoutPanel _details = new()
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill, ColumnCount = 2,
            Margin = Theme.Pad(0, 10, 0, 0),
        };
        private readonly Dictionary<string, (Label Name, Label Value)> _rows = new();

        public FolderCard(string name, string what)
        {
            Box.Controls.Add(Theme.Fill(Theme.Wrapping(name, Theme.Title, margin: Padding.Empty), _pill));
            Box.Controls.Add(Theme.Wrapping(what, Theme.Small, Theme.Muted, Padding.Empty));
            Box.Controls.Add(_message);
            _advice.Controls.Add(Theme.Wrapping("What to do", Theme.Strong, Theme.Warn.Ink, Theme.Pad(0, 0, 0, 2)));
            _advice.Controls.Add(_adviceText);
            _advice.Margin = Theme.Pad(3, 0, 0, 12);
            Box.Controls.Add(_advice);

            Add(_sent, "Sent today", 0);
            Add(_waiting, "Waiting", 1);
            Add(_last, "Last sent", 2);
            Box.Controls.Add(_figures);

            _details.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            _details.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            foreach (var row in new[] { "Last file", "Refused", "Missed", "Last problem", "Folder", "Originals", "Checked" })
            {
                var label = new Label { AutoSize = true, Text = row, Font = Theme.Small, ForeColor = Theme.Muted, Margin = Theme.Pad(0, 0, 12, 6) };
                var value = Theme.Wrapping(font: Theme.Small);
                _rows[row] = (label, value);
                _details.Controls.Add(label);
                _details.Controls.Add(value);
            }
            Box.Controls.Add(_details);

            void Add(Label figure, string text, int column)
            {
                _figures.Controls.Add(figure, column, 0);
                _figures.Controls.Add(Theme.Wrapping(text, Theme.Small, Theme.Muted, Padding.Empty), column, 1);
            }
        }

        private static Label Figure() => Theme.Wrapping("—", Theme.Figure, margin: Padding.Empty);

        public void ShowOff()
        {
            _pill.Show("Off", Theme.Quiet);
            _message.Text = "This folder is not read. To turn it on, go to Setup → Read BOInBox too.";
            Only(advice: "", figures: false, details: false);
        }

        /// <param name="tooOld">The service that runs does not know this folder.</param>
        /// <returns>True when somebody has to look at it.</returns>
        public bool Show(string folder, bool deletes, ProcessorStatus? status, bool running, bool installed, bool tooOld = false)
        {
            if (status is not null || !running) _silentSince = null;
            else _silentSince ??= DateTimeOffset.UtcNow;
            if (status is null)
            {
                var silent = tooOld || DateTimeOffset.UtcNow - _silentSince > Late;
                _pill.Show(silent ? "Not read" : running ? "Starting" : "Not running", silent ? Theme.Bad : Theme.Quiet);
                _message.Text = !running ? "Nothing is read or sent until the service runs."
                    : tooOld ? "The service on this computer is an older one that does not read this folder."
                    : silent ? "The service runs, but has said nothing about this folder."
                    : "Starting…";
                Only(advice: !silent ? "" : tooOld ? "Go to Setup → Install / Update."
                    : "Go to Setup → Install / Update. If this stays, send us the log (Log → Open log folder).", figures: false, details: false);
                return silent;
            }
            var late = running && DateTimeOffset.UtcNow - status.UpdatedAt > Late;
            var (word, tone) = !running ? (installed ? "Stopped" : "Not running", Theme.Bad) : late ? ("No answer", Theme.Warn) : Word(status.State);
            _pill.Show(word, tone);
            _message.Text = !running ? "Nothing is read or sent until the service runs."
                : late ? $"The service has said nothing since {When(status.UpdatedAt)}. Last: {status.Message}"
                : status.Message;
            var advice = running ? Advice.For(status.Message) : "";
            if (late && advice.Length == 0) advice = "Go to Setup → Restart. If this stays, send us the log (Log → Open log folder).";
            Only(advice, figures: true, details: true);

            _sent.Text = status.SentOn(DateOnly.FromDateTime(DateTime.Today)).ToString("N0", CultureInfo.CurrentCulture);
            _waiting.Text = status.Waiting.ToString("N0", CultureInfo.CurrentCulture);
            _last.Text = status.LastUploadAt is { } lu ? When(lu) : "—";
            Row("Last file", status.LastUploadAt is null ? "" : $"{status.LastUploadFile} ({status.LastUploadResult})");
            Row("Refused", status.SkippedTotal == 0 ? "" : $"{status.SkippedTotal:N0} refused for good by DineroBook (see the Log)");
            Row("Missed", status.MissedTotal == 0 ? "" : $"{status.MissedTotal:N0} left the folder before they could be copied: another program took them first");
            // While it lasts it is the message above.
            Row("Last problem", status.LastError.Length == 0 || running && status.Message.StartsWith(status.LastError, StringComparison.Ordinal)
                ? ""
                : $"{(status.LastErrorAt is { } at ? When(at) + ": " : "")}{status.LastError}");
            Row("Folder", folder);
            Row("Originals", deletes ? "Deleted there once copied" : "Only copied, never changed there");
            Row("Checked", $"{status.UpdatedAt.LocalDateTime:T}" + (status.Version.Length > 0 ? $", Processor {status.Version}" : ""));
            return running && (tone == Theme.Bad || tone == Theme.Warn && status.State != ProcessorState.CollectOnly);
        }

        private static (string Word, Theme.Tone Tone) Word(string state) => state switch
        {
            ProcessorState.Idle => ("Working", Theme.Good),
            ProcessorState.Sending => ("Sending", Theme.Good),
            ProcessorState.Waiting => ("Waiting", Theme.Good),
            ProcessorState.Starting => ("Starting", Theme.Quiet),
            ProcessorState.CollectOnly => ("Not sending", Theme.Warn),
            ProcessorState.RetryLater => ("Trying again", Theme.Warn),
            ProcessorState.FileStuck => ("File stuck", Theme.Warn),
            ProcessorState.NotSignedIn => ("Not connected", Theme.Bad),
            ProcessorState.Off => ("Off", Theme.Quiet),
            ProcessorState.Stopped => ("Stopped", Theme.Bad),
            _ => ("Problem", Theme.Bad),
        };

        /// <summary>The time alone today, else the day with it.</summary>
        private static string When(DateTimeOffset at) =>
            at.LocalDateTime.Date == DateTime.Today ? at.LocalDateTime.ToString("t") : at.LocalDateTime.ToString("g");

        private void Only(string advice, bool figures, bool details)
        {
            _adviceText.Text = advice;
            _advice.Show(advice.Length > 0);
            _figures.Show(figures);
            _details.Show(details);
        }

        private void Row(string name, string text)
        {
            var (label, value) = _rows[name];
            value.Text = text;
            label.Visible = value.Visible = text.Length > 0;
        }
    }
}
