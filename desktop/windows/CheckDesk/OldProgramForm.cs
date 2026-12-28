using DineroBook.CheckDesk.OldProgram;

namespace DineroBook.CheckDesk;

/// <summary>"Old program layout…": pick the old program's database, see
/// the report about its layout, and copy or save it to send to us. This
/// window sends nothing itself.</summary>
internal sealed class OldProgramForm : Form
{
    private readonly AppLog _log;
    private readonly string _workFolder;
    private readonly CancellationTokenSource _closing = new();
    private readonly TextBox _report = new()
    {
        Dock = DockStyle.Fill, Multiline = true, ReadOnly = true, WordWrap = false,
        ScrollBars = ScrollBars.Both, Font = new Font("Consolas", 10), MaxLength = 0,
    };
    private readonly Button _pick = Button("Choose the file…");
    private readonly Button _copy = Button("Copy");
    private readonly Button _save = Button("Save…");

    public OldProgramForm(AppLog log, string folder)
    {
        _log = log;
        _workFolder = WorkFolder(folder);
        Text = "Old program layout";
        StartPosition = FormStartPosition.CenterParent;
        ClientSize = new Size(900, 620);
        MinimumSize = new Size(560, 360);
        ShowInTaskbar = false;
        MinimizeBox = false;
        var buttons = new FlowLayoutPanel
        {
            Dock = DockStyle.Bottom, AutoSize = true, Padding = new Padding(8), WrapContents = false,
        };
        buttons.Controls.AddRange([_pick, _copy, _save]);
        Controls.Add(_report);
        Controls.Add(buttons);
        _copy.Enabled = _save.Enabled = false;
        _report.Text =
            "This looks at how your old check cashing program (Emaginet) stores its data, so we can plan moving it "
            + "to DineroBook.\r\n\r\n"
            + "1. Close the old program on every computer.\r\n"
            + "2. Click \"Choose the file…\" and pick its database, often check.mdb in the program's folder.\r\n"
            + "3. Read the report here, then copy or save it and send it to us.\r\n\r\n"
            + "The report has no customer's name, number, address, date or picture in it. The old program's file "
            + "is only read, and nothing is sent from here.";
        _report.WordWrap = true;
        _pick.Click += async (_, _) => await PickAsync();
        _copy.Click += (_, _) => Clipboard.SetText(_report.Text);
        _save.Click += (_, _) => Save();
        FormClosed += (_, _) => _closing.Cancel();
    }

    internal static string WorkFolder(string folder) => Path.Combine(folder, "old-program-copy");

    /// <summary>Everything about the database happens on one thread of
    /// its own, as Jet wants, and the window stays alive.</summary>
    internal static Task<string> LookAsync(
        string file, string workFolder, Action<string> progress, CancellationToken stop)
    {
        var done = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        var thread = new Thread(() =>
        {
            try
            {
                done.SetResult(LayoutReport.Make(file, workFolder, f => new AccessData(f), progress, stop));
            }
            catch (OperationCanceledException)
            {
                done.SetCanceled(stop);
            }
            catch (Exception e)
            {
                done.SetException(e);
            }
        })
        { IsBackground = true, Name = "old program" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        return done.Task;
    }

    private async Task PickAsync()
    {
        using var pick = new OpenFileDialog
        {
            Title = "Choose the old program's database",
            Filter = "Access databases|*.mdb;*.accdb;*.mbd|All files|*.*",
            InitialDirectory = LikelyFolder(),
        };
        if (pick.ShowDialog(this) != DialogResult.OK) return;
        if (CopyOfFile.InUse(pick.FileName) && MessageBox.Show(
                this,
                "The old program looks open. Close it on every computer first.\n\nIs it closed everywhere?",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes)
        {
            return;
        }
        _pick.Enabled = _copy.Enabled = _save.Enabled = false;
        try
        {
            var report = await LookAsync(pick.FileName, _workFolder, Progress, _closing.Token);
            if (IsDisposed) return;
            _report.WordWrap = false;
            _report.Text = report;
            _copy.Enabled = _save.Enabled = true;
            _log.Write("old program: layout report made");
        }
        catch (OperationCanceledException)
        {
            // The window was closed.
        }
        catch (Exception e)
        {
            _log.Write($"old program: no report: {e.GetType().Name} 0x{e.HResult:X8}");
            if (IsDisposed) return;
            _report.WordWrap = true;
            _report.Text = e is OldDataException
                ? e.Message.ReplaceLineEndings()
                : $"The report could not be made. The old program's file was not changed. ({e.GetType().Name} 0x{e.HResult:X8})";
        }
        finally
        {
            if (!IsDisposed) _pick.Enabled = true;
        }
    }

    private void Progress(string text)
    {
        try
        {
            BeginInvoke(() => _report.Text = text);
        }
        catch (InvalidOperationException)
        {
            // The window was just closed.
        }
    }

    private void Save()
    {
        using var save = new SaveFileDialog
        {
            FileName = "old-program-layout.txt", Filter = "Text|*.txt",
            InitialDirectory = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
        };
        if (save.ShowDialog(this) != DialogResult.OK) return;
        try
        {
            File.WriteAllText(save.FileName, _report.Text);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            MessageBox.Show(this, $"It could not be saved there. {e.Message}", Text,
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    private static string LikelyFolder()
    {
        var program = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "EmagineNET QuickCheck");
        return Directory.Exists(program) ? program : "";
    }

    private static Button Button(string text) => new() { Text = text, AutoSize = true, Padding = new Padding(8, 4, 8, 4) };
}
