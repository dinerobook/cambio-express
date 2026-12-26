namespace DineroBook.CheckDesk;

/// <summary>Check cashing needs a page 1024 wide (useDeskScreen in the
/// SPA). A small screen, or one where Windows makes everything 150%
/// large, has less: the page is then drawn smaller, never refused.</summary>
public static class PageZoom
{
    public const double PageWidth = 1030;

    /// <param name="width">The window's inside, in screen dots.</param>
    /// <param name="scale">Windows' own scale (1.5 for 150%).</param>
    public static double For(int width, double scale) =>
        width <= 0 || scale <= 0 ? 1 : Math.Clamp(width / scale / PageWidth, 0.4, 1);
}
