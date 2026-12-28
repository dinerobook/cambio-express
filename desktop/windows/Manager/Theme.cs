using System.Drawing.Drawing2D;
using System.Windows.Forms.Layout;

namespace DineroBook.Manager;

/// <summary>
/// The window's look (owner, 2026-12-25: sizes and layout that read well):
/// DineroBook's black bar with its neon green on top, light cards below it.
/// Every size is written for a 100% screen and goes through
/// <see cref="Px"/>, because a window that only lets its text grow cuts it
/// off. With Windows' high contrast on, Windows' own colours are used.
/// </summary>
internal static class Theme
{
    private static readonly int Dpi = SystemDpi();
    private static readonly bool Contrast = SystemInformation.HighContrast;

    public static readonly Color Bar = Pick(0x0B0D0C, SystemColors.Control);
    public static readonly Color BarText = Pick(0xFFFFFF, SystemColors.ControlText);
    public static readonly Color BarMuted = Pick(0xB9C0BC, SystemColors.ControlText);
    public static readonly Color Neon = Pick(0x3FFF00, SystemColors.Highlight);
    public static readonly Color NeonHover = Pick(0x36E000, SystemColors.Highlight);
    public static readonly Color NeonDown = Pick(0x2EC200, SystemColors.Highlight);
    public static readonly Color NeonEdge = Pick(0x23850A, SystemColors.WindowText);
    public static readonly Color OnNeon = Pick(0x0B0D0C, SystemColors.HighlightText);
    public static readonly Color Page = Pick(0xF1F3F2, SystemColors.Window);
    public static readonly Color Surface = Pick(0xFFFFFF, SystemColors.Window);
    public static readonly Color Line = Pick(0xD5DAD7, SystemColors.WindowText);
    /// <summary>The edge of something to click: 3 to 1 against white.</summary>
    public static readonly Color Edge = Pick(0x7F8984, SystemColors.WindowText);
    public static readonly Color Text = Pick(0x15191A, SystemColors.WindowText);
    public static readonly Color Muted = Pick(0x545C58, SystemColors.WindowText);

    /// <summary>Text and background of a state.</summary>
    public readonly record struct Tone(Color Ink, Color Fill);

    public static readonly Tone Good = new(Pick(0x0B5F22, SystemColors.WindowText), Pick(0xDDF6E1, SystemColors.Window));
    public static readonly Tone Warn = new(Pick(0x744300, SystemColors.WindowText), Pick(0xFFEFCF, SystemColors.Window));
    public static readonly Tone Bad = new(Pick(0x9C1518, SystemColors.WindowText), Pick(0xFDE4E4, SystemColors.Window));
    public static readonly Tone Quiet = new(Pick(0x454C49, SystemColors.WindowText), Pick(0xE6EAE8, SystemColors.Window));

    public static readonly Font Body = new("Segoe UI", 10.5f);
    public static readonly Font Small = new("Segoe UI", 9.75f);
    public static readonly Font Strong = new("Segoe UI Semibold", 10.5f);
    public static readonly Font Title = new("Segoe UI Semibold", 13f);

    public static int Px(int at100) => at100 * Dpi / 96;

    public static Padding Pad(int left, int top, int right, int bottom) => new(Px(left), Px(top), Px(right), Px(bottom));

    /// <summary>Built in real pixels of the main screen; Windows scales it
    /// from there when it is dragged to another one.</summary>
    public static void Prepare(Form form)
    {
        form.AutoScaleDimensions = new SizeF(Dpi, Dpi);
        form.AutoScaleMode = AutoScaleMode.Dpi;
        form.Font = Body;
        form.BackColor = Page;
        form.ForeColor = Text;
    }

    /// <summary>Text that wraps at the width it is given.</summary>
    public static Label Wrapping(string text = "", Font? font = null, Color? color = null, Padding? margin = null) => new()
    {
        AutoSize = true,
        Dock = DockStyle.Fill,
        Text = text,
        Font = font ?? Body,
        ForeColor = color ?? Text,
        Margin = margin ?? Pad(0, 0, 0, 6),
        UseMnemonic = false,
    };

    /// <summary>Things under each other, as wide as there is room.</summary>
    public static Stack Stack(params Control[] items)
    {
        var stack = new Stack();
        foreach (var item in items) stack.Controls.Add(item);
        return stack;
    }

    /// <summary>Shows a control in a <see cref="DineroBook.Manager.Stack"/>, or
    /// takes it out with its room.</summary>
    public static void Show(this Control control, bool on)
    {
        control.Tag = on ? null : DineroBook.Manager.Stack.Out;
        control.Visible = on;
    }

    /// <summary>The first control takes the room that is left.</summary>
    public static TableLayoutPanel Fill(Control wide, params Control[] rest)
    {
        var row = Grid(0);
        row.ColumnCount = 1 + rest.Length;
        row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        row.Controls.Add(wide);
        foreach (var c in rest)
        {
            row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            row.Controls.Add(c);
        }
        return row;
    }

    /// <summary>What a button did. Takes no room until it has something to
    /// say, green or red by its mark.</summary>
    public static Label Result()
    {
        var label = Wrapping(margin: Pad(0, 6, 0, 4));
        label.Show(false);
        label.TextChanged += (_, _) =>
        {
            label.Show(label.Text.Length > 0);
            label.ForeColor = label.Text.Contains('✖') ? Bad.Ink : label.Text.Contains('✔') ? Good.Ink : Text;
        };
        return label;
    }

    /// <summary>A thin line between two settings.</summary>
    public static Panel Rule() => new()
    {
        Height = Math.Max(1, Px(1)), Dock = DockStyle.Fill, BackColor = Line, Margin = Pad(0, 10, 0, 10),
    };

    /// <summary>One setting: its name, what it does in a line, its switch on
    /// the right. The name works like the switch.</summary>
    public static TableLayoutPanel Setting(string name, string hint, ToggleSwitch on)
    {
        var title = Wrapping(name, Strong, margin: Pad(0, 0, 0, 2));
        title.Click += (_, _) =>
        {
            if (on.Enabled) on.Checked = !on.Checked;
        };
        on.AccessibleName = name;
        on.AccessibleDescription = hint;
        return Fill(Stack(title, Wrapping(hint, Small, Muted, Padding.Empty)), on);
    }

    /// <summary>A box to type in, under its name, with its buttons.</summary>
    public static Stack Field(string name, string hint, TextBox box, params Button[] buttons)
    {
        return Stack(
            Wrapping(name, Strong, margin: Pad(0, 0, 0, 2)),
            Wrapping(hint, Small, Muted, Pad(0, 0, 0, 4)),
            Fill(new Input(box), buttons));
    }

    /// <summary>Equal columns.</summary>
    public static TableLayoutPanel Grid(int columns)
    {
        var grid = new TableLayoutPanel
        {
            AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Dock = DockStyle.Fill,
            ColumnCount = columns,
            Margin = Padding.Empty,
        };
        for (var i = 0; i < columns; i++) grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f / columns));
        return grid;
    }

    /// <summary>Buttons beside each other; on the next line when they do not fit.</summary>
    public static FlowLayoutPanel Buttons(params Control[] controls)
    {
        var row = new FlowLayoutPanel
        {
            AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Dock = DockStyle.Fill,
            Margin = Padding.Empty,
        };
        row.Controls.AddRange(controls);
        return row;
    }

    public static GraphicsPath Rounded(Rectangle r, int radius)
    {
        var d = Math.Max(1, Math.Min(radius * 2, Math.Min(r.Width, r.Height)));
        var path = new GraphicsPath();
        path.AddArc(r.Left, r.Top, d, d, 180, 90);
        path.AddArc(r.Right - d, r.Top, d, d, 270, 90);
        path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
        path.AddArc(r.Left, r.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }

    private static Color Pick(int rgb, Color highContrast) =>
        Contrast ? highContrast : Color.FromArgb(unchecked((int)0xFF000000) | rgb);

    private static int SystemDpi()
    {
        using var g = Graphics.FromHwnd(IntPtr.Zero);
        return (int)g.DpiX;
    }
}

/// <summary>
/// Controls under each other, each as wide as the stack and as high as its
/// text needs at that width. (A <see cref="TableLayoutPanel"/> inside another
/// measures wrapped text at the wrong width and leaves a gap below it.)
/// </summary>
internal class Stack : Panel
{
    /// <summary>The Tag of a control that takes no room. Its Visible does not
    /// say so: that is false for everything on a page not shown.</summary>
    public static readonly object Out = new();

    public Stack()
    {
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Dock = DockStyle.Fill;
        Margin = Padding.Empty;
    }

    public override LayoutEngine LayoutEngine => Engine.One;

    public override Size GetPreferredSize(Size proposedSize)
    {
        var width = proposedSize.Width is > 1 and < short.MaxValue ? proposedSize.Width : Width;
        return new Size(width, Place(width, move: false));
    }

    private int Place(int width, bool move)
    {
        var y = Padding.Top;
        foreach (Control c in Controls)
        {
            if (c.Tag == Out) continue;
            var w = Math.Max(1, width - Padding.Horizontal - c.Margin.Horizontal);
            var h = c.AutoSize ? c.GetPreferredSize(new Size(w, 0)).Height : c.Height;
            y += c.Margin.Top;
            // A button keeps its own width.
            if (move) c.SetBounds(Padding.Left + c.Margin.Left, y, c is Button ? c.GetPreferredSize(Size.Empty).Width : w, h);
            y += h + c.Margin.Bottom;
        }
        return y + Padding.Bottom;
    }

    private sealed class Engine : LayoutEngine
    {
        public static readonly Engine One = new();

        public override bool Layout(object container, LayoutEventArgs layoutEventArgs)
        {
            var stack = (Stack)container;
            stack.Place(stack.Width, move: true);
            return true; // its own height may have changed
        }
    }
}

/// <summary>A box to type in, as high as the buttons beside it.</summary>
internal sealed class Input : Panel
{
    private readonly TextBox _box;

    public Input(TextBox box)
    {
        _box = box;
        box.BorderStyle = BorderStyle.None;
        // Without its border Windows makes it too low for a "g" or a "y".
        box.AutoSize = false;
        box.Height = box.Font.Height + Theme.Px(4);
        Height = Theme.Px(40);
        BackColor = box.BackColor;
        Cursor = Cursors.IBeam;
        Anchor = AnchorStyles.Left | AnchorStyles.Right;
        Margin = Theme.Pad(3, 4, 5, 4);
        DoubleBuffered = true;
        ResizeRedraw = true;
        Controls.Add(box);
        Click += (_, _) => box.Focus();
        box.GotFocus += (_, _) => Invalidate();
        box.LostFocus += (_, _) => Invalidate();
    }

    protected override void OnLayout(LayoutEventArgs e)
    {
        base.OnLayout(e);
        var side = Theme.Px(10);
        _box.SetBounds(side, (Height - _box.Height) / 2, Math.Max(1, Width - side * 2), _box.Height);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var width = _box.Focused ? Theme.Px(2) : 1;
        using var pen = new Pen(_box.Focused ? Theme.Text : Theme.Edge, width) { Alignment = PenAlignment.Inset };
        e.Graphics.DrawRectangle(pen, 0, 0, Width - 1, Height - 1);
    }
}

/// <summary>A white box with round corners, its content under each other.</summary>
internal sealed class Card : Stack
{
    private readonly Color _edge;

    public Card(Color? fill = null, Color? edge = null, int pad = 18)
    {
        BackColor = fill ?? Theme.Surface;
        _edge = edge ?? Theme.Line;
        Padding = Theme.Pad(pad, pad - 4, pad, pad - 4);
        Margin = Theme.Pad(0, 0, 0, 12);
        DoubleBuffered = true;
        ResizeRedraw = true;
    }

    protected override void OnPaintBackground(PaintEventArgs e)
    {
        e.Graphics.Clear(Parent?.BackColor ?? Theme.Page);
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        using var path = Theme.Rounded(new Rectangle(0, 0, Width - 1, Height - 1), Theme.Px(8));
        using var brush = new SolidBrush(BackColor);
        using var pen = new Pen(_edge);
        e.Graphics.FillPath(brush, path);
        e.Graphics.DrawPath(pen, path);
    }
}

/// <summary>A state in one or two words on its own colour.</summary>
internal sealed class StatePill : Label
{
    private Theme.Tone _tone = Theme.Quiet;

    public StatePill()
    {
        AutoSize = true;
        Font = Theme.Strong;
        Padding = Theme.Pad(10, 3, 10, 4);
        Margin = Theme.Pad(8, 0, 0, 0);
        Anchor = AnchorStyles.Top | AnchorStyles.Right;
    }

    public void Show(string text, Theme.Tone tone)
    {
        if (Text == text && _tone == tone) return;
        _tone = tone;
        Text = text;
        Invalidate();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.Clear(Parent?.BackColor ?? Theme.Surface);
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        var box = new Rectangle(0, 0, Width - 1, Height - 1);
        using (var path = Theme.Rounded(box, Height / 2))
        using (var brush = new SolidBrush(_tone.Fill))
        {
            e.Graphics.FillPath(brush, path);
            if (SystemInformation.HighContrast) e.Graphics.DrawPath(SystemPens.WindowText, path);
        }
        TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, _tone.Ink,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
    }
}

/// <summary>A button as high as a finger, sized by its words. The main one
/// of a card is green.</summary>
internal sealed class AppButton : Button
{
    private bool _main;

    public AppButton(string text, bool main = false)
    {
        _main = main;
        Text = text;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Font = Theme.Strong;
        Padding = Theme.Pad(10, 3, 10, 3);
        MinimumSize = new Size(Theme.Px(88), Theme.Px(40));
        // 3: where a label's text begins.
        Margin = Theme.Pad(3, 4, 5, 4);
        if (SystemInformation.HighContrast) return;
        FlatStyle = FlatStyle.Flat;
        Recolor();
    }

    /// <summary>The next step of its card.</summary>
    public bool Main
    {
        set
        {
            if (_main == value) return;
            _main = value;
            Recolor();
        }
    }

    protected override void OnEnabledChanged(EventArgs e)
    {
        base.OnEnabledChanged(e);
        Recolor();
    }

    private void Recolor()
    {
        if (SystemInformation.HighContrast) return;
        var main = _main && Enabled;
        BackColor = !Enabled ? Theme.Page : main ? Theme.Neon : Theme.Surface;
        ForeColor = main ? Theme.OnNeon : Theme.Text;
        FlatAppearance.BorderColor = !Enabled ? Theme.Line : main ? Theme.NeonEdge : Theme.Edge;
        FlatAppearance.MouseOverBackColor = main ? Theme.NeonHover : Theme.Page;
        FlatAppearance.MouseDownBackColor = main ? Theme.NeonDown : Theme.Quiet.Fill;
    }
}

/// <summary>A page's name in the black bar: a radio button underneath, so
/// the arrow keys and screen readers know it.</summary>
internal sealed class PageTab : RadioButton
{
    public PageTab(string text)
    {
        Text = text;
        Font = new Font("Segoe UI Semibold", 11.5f);
        AutoSize = false;
        Size = new Size(TextRenderer.MeasureText(text, Font).Width + Theme.Px(36), Theme.Px(48));
        Margin = Padding.Empty;
        Cursor = Cursors.Hand;
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.Clear(Theme.Bar);
        TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, Checked ? Theme.BarText : Theme.BarMuted,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
        if (Checked)
        {
            using var brush = new SolidBrush(Theme.Neon);
            e.Graphics.FillRectangle(brush, Theme.Px(12), Height - Theme.Px(4), Width - Theme.Px(24), Theme.Px(4));
        }
        if (Focused && ShowFocusCues)
        {
            using var pen = new Pen(Theme.BarText);
            e.Graphics.DrawRectangle(pen, Theme.Px(6), Theme.Px(8), Width - Theme.Px(12), Height - Theme.Px(18));
        }
    }

    protected override void OnCheckedChanged(EventArgs e)
    {
        base.OnCheckedChanged(e);
        Invalidate();
    }
}
