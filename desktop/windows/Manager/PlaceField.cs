using DineroBook.Processor;

namespace DineroBook.Manager;

/// <summary>
/// Where the register (or the back office) is read, in Advanced settings: Check
/// and Change address, but never the address itself (owner, 2026-12-27). It
/// says only whether it is the usual one. "Change address" shows one that a
/// person chose (<see cref="PlaceNames.ToShow"/>).
/// </summary>
internal sealed class PlaceField : Stack
{
    private readonly string _name;
    private readonly string _usual;
    private readonly Label _where = Theme.Wrapping(font: Theme.Small, color: Theme.Muted, margin: Padding.Empty);
    private readonly AppButton _check = new("Check");
    private readonly AppButton _change = new("Change address…");
    private readonly Label _result = Theme.Result();
    private string _address;
    private bool _chosen;

    /// <summary>Another address than before.</summary>
    public event EventHandler? AddressChanged;

    /// <param name="name">"Register": what is read there.</param>
    /// <param name="usual">Where it is on nearly every computer.</param>
    public PlaceField(string name, string usual)
    {
        _name = name;
        _usual = usual;
        _address = usual;
        _check.AccessibleName = "Check: " + name;
        _change.AccessibleName = "Change address: " + name;
        Controls.Add(Theme.Fill(
            Theme.Stack(Theme.Wrapping(name, Theme.Strong, margin: Theme.Pad(0, 0, 0, 2)), _where), _check, _change));
        Controls.Add(_result);
        ShowWhere();
        _check.Click += async (_, _) => await CheckAsync();
        _change.Click += async (_, _) =>
        {
            // First back to the message loop, as for every dialog here (MainForm).
            await Task.Yield();
            Change();
        };
    }

    /// <summary>Empty means the usual one.</summary>
    public string Address
    {
        get => _address;
        set
        {
            var address = PlaceNames.IsUsual(value, _usual) ? _usual : value.Trim();
            if (address == _address) return;
            _address = address;
            _chosen = false;
            _result.Text = "";
            ShowWhere();
            AddressChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    /// <summary>The address from the settings: nobody chose it just now.</summary>
    public void Load(string address)
    {
        Address = address;
        _chosen = false;
    }

    public bool CanChange
    {
        set => _change.Enabled = value;
    }

    private void ShowWhere() => _where.Text = "Read at " + PlaceNames.At(_address) + ".";

    private void Change()
    {
        using var dialog = ChangeWindow();
        if (dialog.ShowDialog(FindForm()) == DialogResult.OK) Choose(dialog.Address, dialog.Note);
    }

    internal AddressForm ChangeWindow() => new(_name, PlaceNames.ToShow(_address, _usual, _chosen));

    internal void Choose(string address, string note)
    {
        Address = address;
        _chosen = true;
        _result.Text = note;
    }

    /// <summary>Can it be read from this computer? Says so under the buttons.</summary>
    public async Task<FolderCheck.Result> CheckAsync()
    {
        var chosen = ServiceFolder.Resolve(_address, new WindowsDriveMap());
        if (!chosen.Ok)
        {
            _result.Text = "✖ " + chosen.Problem;
            return new FolderCheck.Result(false, chosen.Problem, 0);
        }
        Address = chosen.Path;
        var asked = _address;
        _result.Text = "Checking…";
        var result = await Task.Run(() => FolderCheck.Check(chosen.Path, place: _name));
        // Changed while it was being read: this says nothing about the new one.
        if (_address != asked) return result;
        _result.Text = (result.Ok ? "✔ " : "✖ ") + result.Message
                       + (chosen.Note.Length > 0 ? "\n" + chosen.Note : "")
                       + (ServiceFolder.IsShare(chosen.Path)
                           ? "\nThis checks with your Windows login; the service reads it as this computer (NetworkService)."
                           : "");
        return result;
    }
}

/// <summary>
/// "Change address": another place to read, for the rare computer where it is
/// not the usual one. The box and Browse show what was chosen before (owner,
/// 2026-12-28); while nobody chose one, the box is empty.
/// </summary>
internal sealed class AddressForm : Form
{
    private readonly string _before;
    private readonly TextBox _box = new() { AccessibleName = "Address", PlaceholderText = @"\\computer\folder" };
    private readonly AppButton _browse = new("Browse…");
    private readonly AppButton _use = new("Use this address", main: true) { Enabled = false };
    private readonly Label _problem = Theme.Result();
    private bool _looking;

    /// <summary>What was chosen, as the service must see it.</summary>
    public string Address { get; private set; } = "";

    /// <summary>Something to know about it, or "".</summary>
    public string Note { get; private set; } = "";

    /// <param name="before">The address chosen before, also a moment ago and not saved yet; "" when nobody chose one.</param>
    public AddressForm(string name, string before)
    {
        _before = before;
        Text = "Change address: " + name;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent;
        Theme.Prepare(this);
        ClientSize = new Size(Theme.Px(560), Theme.Px(330));

        var cancel = new AppButton("Cancel") { DialogResult = DialogResult.Cancel };
        var col = Theme.Stack(
            Theme.Wrapping("Change it only when DineroBook support asks you to.", margin: Theme.Pad(0, 0, 0, 14)),
            Theme.Field("Address", "Type it, or find it with Browse.", _box, _browse),
            _problem,
            Theme.Buttons(_use, cancel),
            Theme.Wrapping((before.Length > 0 ? "The box shows the address chosen before. " : "No other address is chosen. ")
                           + "Nothing changes until you choose Save settings.",
                Theme.Small, Theme.Muted, Theme.Pad(0, 10, 0, 0)));
        col.Dock = DockStyle.Top;
        var page = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = Theme.Pad(24, 20, 24, 16) };
        page.Controls.Add(col);
        Controls.Add(page);
        AcceptButton = _use;
        CancelButton = cancel;

        _box.TextChanged += (_, _) =>
        {
            _use.Enabled = _box.Text.Trim().Length > 0;
            _problem.Text = "";
        };
        _browse.Click += async (_, _) =>
        {
            await Task.Yield();
            await BrowseAsync();
        };
        _use.Click += (_, _) => Take(_box.Text);
        _box.Text = before;
        Shown += (_, _) =>
        {
            _box.Focus();
            _box.SelectAll(); // typing puts another in its place
        };
    }

    /// <summary>Opens at what the box says, else at the address chosen before.</summary>
    private async Task BrowseAsync()
    {
        // A flag, not Browse switched off: that would move the keyboard on to
        // Cancel, and the next Enter would lose what was picked.
        if (_looking) return;
        _looking = true;
        var typed = _box.Text;
        var look = Task.Run(() => FolderCheck.BrowseStart(typed, _before));
        if (await Task.WhenAny(look, Task.Delay(400)) != look && _box.Text == typed) _problem.Text = "Looking for the address…";
        var start = await look;
        _looking = false;
        // Closed while it looked, or typing after all: no window over that.
        if (IsDisposed || !Visible || _box.Text != typed) return;
        _problem.Text = start.Length > 0 || typed.Trim().Length + _before.Length == 0
            ? "" : "Browse could not open this address, so it opened on the desktop.";
        using var dialog = BrowseWindow(start);
        if (dialog.ShowDialog(this) != DialogResult.OK) return;
        _box.Text = dialog.SelectedPath;
        _use.Focus();
    }

    /// <summary>Windows' own window. From <c>SelectedPath</c> it takes the
    /// folder above and writes the name in its box. A whole drive or share has
    /// none above, and without a first place Windows opens at the last one,
    /// which may be a share that is down.</summary>
    internal static FolderBrowserDialog BrowseWindow(string start) => new()
    {
        Description = "Find the new address",
        UseDescriptionForTitle = true,
        ShowNewFolderButton = false,
        SelectedPath = start,
        InitialDirectory = start.Length == 0 ? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory)
            : Path.GetDirectoryName(start) is null ? start : "",
    };

    private void Take(string address)
    {
        var chosen = ServiceFolder.Resolve(address, new WindowsDriveMap());
        var problem = !chosen.Ok ? chosen.Problem
            : Path.IsPathFullyQualified(chosen.Path) ? ""
            : @"Use the full network address, like \\computer\folder.";
        if (problem.Length > 0)
        {
            _problem.Text = "✖ " + problem;
            return;
        }
        Address = chosen.Path;
        Note = chosen.Note;
        DialogResult = DialogResult.OK;
    }
}
