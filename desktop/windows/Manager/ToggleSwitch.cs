using System.Drawing.Drawing2D;

namespace DineroBook.Manager;

/// <summary>
/// An on/off switch (owner, 2026-11-20: switches, not checkboxes). It is a
/// <see cref="CheckBox"/> underneath, so <c>Checked</c>, the space bar, focus
/// and screen readers work exactly as before; only the drawing changes.
/// It says On or Off beside the track, so the state is never only a colour;
/// the setting's name stands on its left (<see cref="Theme.Setting"/>).
/// </summary>
internal sealed class ToggleSwitch : CheckBox
{
    private static readonly int Gap = Theme.Px(8);

    public ToggleSwitch()
    {
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                 | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        Cursor = Cursors.Hand;
        AutoSize = true;
        Anchor = AnchorStyles.Right;
        Margin = Theme.Pad(16, 0, 0, 0);
        MinimumSize = new Size(0, Theme.Px(40));
    }

    private Size Track
    {
        get
        {
            var h = Theme.Px(24);
            return new Size(h * 2 - Theme.Px(4), h);
        }
    }

    public override Size GetPreferredSize(Size proposedSize)
    {
        var track = Track;
        var word = TextRenderer.MeasureText("Off", Font);
        return new Size(word.Width + Gap + track.Width + Theme.Px(6), Math.Max(track.Height, word.Height) + 2);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.Clear(Parent?.BackColor ?? SystemColors.Control);
        g.SmoothingMode = SmoothingMode.AntiAlias;

        var track = Track;
        var top = (Height - track.Height) / 2;
        var bounds = new Rectangle(Width - track.Width - Theme.Px(5), top, track.Width - 1, track.Height - 1);
        var on = Checked;
        var fill = !Enabled
            ? SystemColors.ControlLight
            : on ? Theme.Bar : Theme.Surface;
        var edge = !Enabled
            ? SystemColors.ControlDark
            : on ? Theme.Bar : Theme.Edge;

        using (var path = Pill(bounds))
        using (var brush = new SolidBrush(fill))
        using (var pen = new Pen(edge, Theme.Px(2)))
        {
            g.FillPath(brush, path);
            g.DrawPath(pen, path);
        }

        var gap = Theme.Px(4);
        var knob = bounds.Height - gap * 2;
        var knobX = on ? bounds.Right - knob - gap : bounds.Left + gap;
        var knobColor = !Enabled
            ? SystemColors.ControlDark
            : on ? Theme.Neon : Theme.Edge;
        using (var brush = new SolidBrush(knobColor))
        {
            g.FillEllipse(brush, knobX, bounds.Top + gap, knob, knob);
        }

        TextRenderer.DrawText(g, on ? "On" : "Off", Font, new Rectangle(0, 0, bounds.Left - Gap, Height),
            Enabled ? ForeColor : SystemColors.GrayText,
            TextFormatFlags.VerticalCenter | TextFormatFlags.Right);

        if (Focused && ShowFocusCues)
        {
            using var focus = Pill(Rectangle.Inflate(bounds, Theme.Px(3), Theme.Px(3)));
            using var pen = new Pen(Theme.Text, Theme.Px(2));
            g.DrawPath(pen, focus);
        }
    }

    protected override void OnCheckedChanged(EventArgs e)
    {
        base.OnCheckedChanged(e);
        Invalidate();
    }

    protected override void OnEnabledChanged(EventArgs e)
    {
        base.OnEnabledChanged(e);
        Invalidate();
    }

    private static GraphicsPath Pill(Rectangle r)
    {
        var d = r.Height;
        var path = new GraphicsPath();
        path.AddArc(r.Left, r.Top, d, d, 90, 180);
        path.AddArc(r.Right - d, r.Top, d, d, 270, 180);
        path.CloseFigure();
        return path;
    }
}
