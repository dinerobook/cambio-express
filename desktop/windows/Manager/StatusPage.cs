using System.ServiceProcess;
using DineroBook.Processor;

namespace DineroBook.Manager;

/// <summary>
/// The Status page: one card that says whether everything is working, for
/// which store, and when something is wrong what it is and what to do. It
/// names no folder and no file (owner, 2026-12-27): the words are
/// <see cref="StatusWords"/>.
/// </summary>
internal sealed class StatusPage : Panel
{
    private readonly StatePill _servicePill = new();
    private readonly Label _service = Theme.Wrapping(font: Theme.Title);
    private readonly Label _store = Theme.Wrapping(color: Theme.Muted, margin: Padding.Empty);
    private readonly Card _wrong = new(Theme.Warn.Fill, Theme.Warn.Fill, pad: 12);
    private readonly Label _problem = Theme.Wrapping(font: Theme.Strong, color: Theme.Warn.Ink, margin: Padding.Empty);
    private readonly Label _toDo = Theme.Wrapping(color: Theme.Warn.Ink, margin: Theme.Pad(0, 4, 0, 0));
    private readonly AppButton _toSetup = new("Open Setup", main: true);

    /// <summary>Since when the service runs without a word, for the register
    /// (0) and the back office (1).</summary>
    private readonly DateTimeOffset?[] _silentSince = new DateTimeOffset?[2];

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
        _wrong.Controls.Add(_problem);
        _wrong.Controls.Add(_toDo);
        _wrong.Margin = Theme.Pad(3, 12, 0, 2);
        service.Controls.Add(_wrong);
        _toSetup.Margin = Theme.Pad(3, 12, 0, 2);
        service.Controls.Add(_toSetup);
        _toSetup.Click += (_, _) => SetupWanted?.Invoke(this, EventArgs.Empty);

        var page = Theme.Stack(service);
        page.Dock = DockStyle.Top;
        Controls.Add(page);
    }

    /// <param name="testFolder">No service of its own: the program runs in a
    /// window, and what it wrote last is what counts.</param>
    /// <param name="settingsProblem">settings.json is damaged, or "".</param>
    public void Show(ProcessorSettings settings, string settingsProblem, ServiceControl.Info service, bool testFolder,
        ProcessorStatus? outBox, ProcessorStatus? inBox)
    {
        var running = testFolder || service.Status == ServiceControllerStatus.Running;
        var connected = settings.StoreName.Length > 0;
        var stopped = !testFolder && (!service.Installed || service.Status == ServiceControllerStatus.Stopped);
        _store.Text = settingsProblem.Length > 0
            ? settingsProblem + " Look at every box on the Setup page, then choose Save settings."
            : connected
                ? "Store: " + settings.StoreName
                  + (settings.ConnectedBy.Length > 0
                      ? $", connected with a code from {settings.ConnectedBy}"
                        + (settings.ConnectedAt is { } at ? $" on {at.LocalDateTime:d}" : "")
                      : "")
                  + "\nSends to: " + (settings.SendToDineroBook ? settings.ApiUrl : "nowhere, Send to DineroBook is off in Setup")
                : "The next step is on the Setup page.";

        // Until it runs, the title says what is wrong.
        var line = running && connected && settingsProblem.Length == 0
            ? StatusWords.Together(
                Read(0, Running(outBox), tooOld: false),
                settings.ReadBoInBox
                    ? Read(1, Running(inBox), ProcessorStatus.TooOldForBoInBox(outBox, inBox, DateTimeOffset.UtcNow))
                    : new StatusWords.Line(StatusWords.Health.Fine))
            : new StatusWords.Line(StatusWords.Health.Fine);
        if (!running) Array.Clear(_silentSince);
        _problem.Text = line.Problem;
        _toDo.Text = line.ToDo.Length > 0 ? "What to do: " + line.ToDo : "";
        _toDo.Show(line.ToDo.Length > 0);
        _wrong.Show(line.Problem.Length > 0);

        _service.Text = settingsProblem.Length > 0 ? "The settings cannot be read"
            : !connected ? "This computer is not connected to a store yet"
            : !service.Installed && !testFolder ? "The service is not installed yet"
            : stopped ? "The service is stopped"
            : !running ? "The service is " + service.Describe().ToLowerInvariant()
            : line.Health == StatusWords.Health.NeedsYou ? "Something needs your attention"
            : line.Health == StatusWords.Health.Starting ? "Starting…"
            : !settings.SendToDineroBook ? "Files are collected, not sent"
            : "Everything is working";
        _servicePill.Show(testFolder ? "Test folder" : service.Describe(),
            testFolder ? Theme.Quiet : running ? Theme.Good : stopped ? Theme.Bad : Theme.Warn);
        _toSetup.Show(!connected || stopped || settingsProblem.Length > 0);

        // Windows says it runs: "stopped" is what the run before wrote last.
        ProcessorStatus? Running(ProcessorStatus? status) =>
            !testFolder && status?.State == ProcessorState.Stopped ? null : status;
    }

    private StatusWords.Line Read(int which, ProcessorStatus? status, bool tooOld)
    {
        var now = DateTimeOffset.UtcNow;
        if (status is not null) _silentSince[which] = null;
        else _silentSince[which] ??= now;
        return StatusWords.For(status, now, now - (_silentSince[which] ?? now), tooOld);
    }
}
