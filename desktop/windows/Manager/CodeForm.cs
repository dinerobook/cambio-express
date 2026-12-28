using DineroBook.Processor;
using DineroBook.Processor.Connect;

namespace DineroBook.Manager;

/// <summary>
/// A dialog with one box for a code that DineroBook shows. It is scanned with
/// the barcode scanner, which types it and presses Enter, or typed by hand.
/// </summary>
internal abstract class CodeForm : Form
{
    private readonly int _length;
    private readonly TextBox _code;
    private readonly AppButton _go;
    private readonly AppButton _cancel = new("Cancel");
    private readonly Label _progress = Theme.Wrapping(margin: Theme.Pad(0, 10, 0, 0));

    /// <summary>The code is on its way: a connect code works once, so a Cancel
    /// now could use it up and leave this computer without the key.</summary>
    private bool _running;

    /// <param name="name">"Connect code": what the box holds.</param>
    /// <param name="length">How many letters and numbers it has.</param>
    /// <param name="go">The button.</param>
    /// <param name="steps">What to do, a line each.</param>
    protected CodeForm(string title, string name, int length, string go, params string[] steps)
    {
        _length = length;
        _code = new TextBox
        {
            MaxLength = 40, CharacterCasing = CharacterCasing.Upper,
            Font = new Font("Consolas", 20f), AccessibleName = name,
            PlaceholderText = string.Join("-", Enumerable.Repeat("XXXX", length / 4)),
        };
        _go = new AppButton(go, main: true) { Enabled = false };

        Text = title;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent;
        Theme.Prepare(this);
        ClientSize = new Size(Theme.Px(520), Theme.Px(400));

        var col = Theme.Stack(steps.Select(s => (Control)Theme.Wrapping(s, margin: Theme.Pad(0, 0, 0, 4))).ToArray());
        foreach (var c in new Control[]
                 {
                     Theme.Wrapping(name, Theme.Strong, margin: Theme.Pad(0, 12, 0, 4)),
                     new Input(_code) { Height = Theme.Px(56), Margin = Theme.Pad(3, 0, 5, 12) },
                     Theme.Buttons(_go, _cancel),
                     _progress,
                 }) col.Controls.Add(c);
        col.Dock = DockStyle.Top;
        var page = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = Theme.Pad(24, 20, 24, 16) };
        page.Controls.Add(col);
        Controls.Add(page);
        AcceptButton = _go;
        CancelButton = _cancel;

        _code.TextChanged += (_, _) => _go.Enabled = !_running && IsLongEnough;
        // A barcode scanner types the code and presses Enter: AcceptButton.
        _go.Click += async (_, _) => await GoAsync();
        _cancel.Click += (_, _) => Close();
        FormClosing += (_, e) =>
        {
            if (!_running || e.CloseReason == CloseReason.WindowsShutDown) return;
            e.Cancel = true;
            _progress.Text = "Please wait, almost done…";
        };
        Shown += (_, _) => _code.Focus();
    }

    /// <summary>A longer one goes too: the answer says how long this code is.</summary>
    private bool IsLongEnough => ConnectCode.Normalize(_code.Text).Length >= _length;

    /// <summary>Sends the code. What is wrong, or "" when it worked.</summary>
    protected abstract Task<string> SendAsync(string code);

    private async Task GoAsync()
    {
        if (_running || !IsLongEnough) return;
        _running = true;
        _go.Enabled = false;
        _cancel.Enabled = false;
        _code.Enabled = false;
        _progress.ForeColor = Theme.Text;
        _progress.Text = "Asking DineroBook…";
        try
        {
            var problem = await SendAsync(_code.Text);
            if (problem.Length == 0)
            {
                _running = false;
                DialogResult = DialogResult.OK;
                Close();
                return;
            }
            _progress.ForeColor = Theme.Bad.Ink;
            _progress.Text = Advice.Under(problem, asked: true);
            ManagerLog.Failed(Text + ": " + problem);
            _code.SelectAll();
        }
        finally
        {
            _running = false;
            if (!IsDisposed)
            {
                _cancel.Enabled = true;
                _code.Enabled = true;
                _go.Enabled = IsLongEnough;
                _code.Focus();
            }
        }
    }
}

/// <summary>
/// "Connect": someone makes the code on DineroBook (Account → Devices →
/// Connect a computer). Nobody types a name or a password (owner,
/// 2026-11-19). Only the store's agent key is kept.
/// </summary>
internal sealed class ConnectForm(Uri api, MachineSetup setup, string? previousKey) : CodeForm(
    "Connect to DineroBook", "Connect code", ConnectCode.Length, "Connect",
    $"1. On DineroBook ({api.Host}), open Account → Devices.",
    "2. Choose Connect a computer.",
    "3. Scan the barcode it shows, or type the code here.")
{
    // Shared across tries: the server allows 10 a minute per address.
    private static readonly RateWindow Guard = new(8, TimeSpan.FromMinutes(1));

    public ConnectResult? Result { get; private set; }

    protected override async Task<string> SendAsync(string code)
    {
        using var http = Http.Create(Http.UserAgent("dinerobook-manager"), TimeSpan.FromSeconds(30));
        Result = await new ConnectClient(http, api, Guard).ConnectAsync(code, ConnectClient.KeyLabel(Environment.MachineName),
            previousKey, setup.Sink(), CancellationToken.None);
        return Result.Ok ? "" : Result.Message;
    }
}

/// <summary>"Advanced settings": opens with the code only DineroBook's
/// superadmin has (owner, 2026-12-27).</summary>
/// <param name="api">The address in the settings, or null when it is no address.</param>
internal sealed class AdvancedCodeForm(Uri? api) : CodeForm(
    "Advanced settings", "Advanced settings code", AdvancedCodeClient.Length, "Open",
    "These settings are for DineroBook support.",
    "Type the code that support reads to you.")
{
    private static readonly RateWindow Guard = new(8, TimeSpan.FromMinutes(1));

    protected override async Task<string> SendAsync(string code)
    {
        using var http = Http.Create(Http.UserAgent("dinerobook-manager"), TimeSpan.FromSeconds(20));
        return (await new AdvancedCodeClient(http, Guard).CheckAsync(code, api, CancellationToken.None)).Message;
    }
}
