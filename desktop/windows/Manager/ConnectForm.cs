using DineroBook.Processor;
using DineroBook.Processor.Connect;

namespace DineroBook.Manager;

/// <summary>
/// "Connect": one box for the connect code. Someone makes the code on
/// DineroBook (Account → Devices → Connect a computer);
/// here it is scanned with the barcode scanner, which types it and presses
/// Enter, or typed by hand. Nobody types a name or a password (owner,
/// 2026-11-19). Only the store's agent key is kept.
/// </summary>
internal sealed class ConnectForm : Form
{
    // Shared across tries: the server allows 10 a minute per address.
    private static readonly RateWindow Guard = new(8, TimeSpan.FromMinutes(1));

    private readonly Uri _api;
    private readonly MachineSetup _setup;
    private readonly string? _previousKey;

    private readonly TextBox _code = new()
    {
        MaxLength = 40, CharacterCasing = CharacterCasing.Upper,
        Font = new Font("Consolas", 20f), AccessibleName = "Connect code",
        PlaceholderText = "XXXX-XXXX-XXXX",
    };
    private readonly AppButton _connect = new("Connect", main: true) { Enabled = false };
    private readonly AppButton _cancel = new("Cancel");
    private readonly Label _progress = Theme.Wrapping(margin: Theme.Pad(0, 10, 0, 0));

    /// <summary>The code is on its way: it works once, so a Cancel now could
    /// use it up and leave this computer without the key.</summary>
    private bool _running;

    public ConnectResult? Result { get; private set; }

    public ConnectForm(Uri api, MachineSetup setup, string? previousKey)
    {
        _api = api;
        _setup = setup;
        _previousKey = previousKey;

        Text = "Connect to DineroBook";
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent;
        Theme.Prepare(this);
        ClientSize = new Size(Theme.Px(520), Theme.Px(400));

        var col = Theme.Stack(
            Theme.Wrapping($"1. On DineroBook ({api.Host}), open Account → Devices.", margin: Theme.Pad(0, 0, 0, 4)),
            Theme.Wrapping("2. Choose Connect a computer.", margin: Theme.Pad(0, 0, 0, 4)),
            Theme.Wrapping("3. Scan the barcode it shows, or type the code here.", margin: Theme.Pad(0, 0, 0, 16)),
            Theme.Wrapping("Connect code", Theme.Strong, margin: Theme.Pad(0, 0, 0, 4)),
            new Input(_code) { Height = Theme.Px(56), Margin = Theme.Pad(3, 0, 5, 12) },
            Theme.Buttons(_connect, _cancel),
            _progress);
        col.Dock = DockStyle.Top;
        var page = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = Theme.Pad(24, 20, 24, 16) };
        page.Controls.Add(col);
        Controls.Add(page);
        AcceptButton = _connect;
        CancelButton = _cancel;

        _code.TextChanged += (_, _) => _connect.Enabled = !_running && ConnectCode.IsComplete(_code.Text);
        // A barcode scanner types the code and presses Enter: AcceptButton.
        _connect.Click += async (_, _) => await ConnectAsync();
        _cancel.Click += (_, _) => Close();
        FormClosing += (_, e) =>
        {
            if (!_running || e.CloseReason == CloseReason.WindowsShutDown) return;
            e.Cancel = true;
            _progress.Text = "Please wait, almost done…";
        };
        Shown += (_, _) => _code.Focus();
    }

    private async Task ConnectAsync()
    {
        if (_running || !ConnectCode.IsComplete(_code.Text)) return;
        _running = true;
        _connect.Enabled = false;
        _cancel.Enabled = false;
        _code.Enabled = false;
        _progress.ForeColor = Theme.Text;
        _progress.Text = "Connecting…";
        try
        {
            using var http = Http.Create(Http.UserAgent("dinerobook-manager"), TimeSpan.FromSeconds(30));
            var client = new ConnectClient(http, _api, Guard);
            Result = await client.ConnectAsync(_code.Text, ConnectClient.KeyLabel(Environment.MachineName),
                _previousKey, _setup.Sink(), CancellationToken.None);
            if (Result.Ok)
            {
                _running = false;
                DialogResult = DialogResult.OK;
                Close();
                return;
            }
            _progress.ForeColor = Theme.Bad.Ink;
            _progress.Text = Advice.Under(Result.Message, asked: true);
            ManagerLog.Failed("Connect: " + Result.Message);
            _code.SelectAll();
        }
        finally
        {
            _running = false;
            if (!IsDisposed)
            {
                _cancel.Enabled = true;
                _code.Enabled = true;
                _connect.Enabled = ConnectCode.IsComplete(_code.Text);
                _code.Focus();
            }
        }
    }
}
