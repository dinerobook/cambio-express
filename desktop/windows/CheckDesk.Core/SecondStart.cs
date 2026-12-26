namespace DineroBook.CheckDesk;

/// <summary>What a second start does about the Check Desk that is
/// already running.</summary>
public enum SecondStartStep
{
    /// <summary>It has a window: bring that one to the front.</summary>
    Show,
    /// <summary>It is still opening or closing: look again shortly.</summary>
    Wait,
    /// <summary>Its window does not answer: ask before ending it.</summary>
    Ask,
    /// <summary>It runs without a window and will not go away: end it
    /// and open.</summary>
    Replace,
}

public static class SecondStart
{
    /// <summary>Longer than a window takes to open, and than one that
    /// was closed takes to go away (<c>Program.EndSoon</c>).</summary>
    public static readonly TimeSpan Patience = TimeSpan.FromSeconds(10);

    public static SecondStartStep Next(bool hasWindow, bool answers, TimeSpan waited)
    {
        if (hasWindow && answers) return SecondStartStep.Show;
        if (waited < Patience) return SecondStartStep.Wait;
        return hasWindow ? SecondStartStep.Ask : SecondStartStep.Replace;
    }
}
