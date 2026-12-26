using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>A run that ended without closing is said at the next start.</summary>
public class RunMarkerTests
{
    private static readonly DateTimeOffset Started = new(2026, 12, 25, 9, 0, 0, TimeSpan.Zero);

    [Fact]
    public void A_normal_stop_leaves_nothing_to_say()
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        Assert.Null(new RunMarker(paths).Begin(Started, Started.AddDays(-1)));
        new RunMarker(paths).End();
        Assert.Null(new RunMarker(paths).Begin(Started.AddHours(1), Started.AddDays(-1)));
    }

    [Theory]
    [InlineData(30, "This computer was started again at")]      // Windows came up after the last sign of life
    [InlineData(-600, "the service itself crashed or was ended")] // the computer never went off
    public void A_run_that_never_closed_is_reported_with_when_it_was_last_seen(int windowsStartedAfterMinutes, string why)
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        new RunMarker(paths).Begin(Started, Started.AddDays(-1));
        var seen = Started.AddMinutes(10);
        new ProcessorStatus { UpdatedAt = seen }.Write(paths.ForBoInBox().Status);
        new ProcessorStatus { UpdatedAt = seen.AddMinutes(-5) }.Write(paths.Status);

        var told = new RunMarker(paths).Begin(Started.AddHours(1), Started.AddMinutes(windowsStartedAfterMinutes));

        Assert.NotNull(told);
        Assert.Contains(why, told);
        Assert.Contains("last seen working " + seen.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss"), told);
        Assert.DoesNotContain("\n", told);
    }

    [Fact]
    public void A_status_left_by_an_older_run_is_not_this_runs_last_sign_of_life()
    {
        using var dir = new TempDir();
        var paths = new DataPaths(dir.Path, isCustom: true);
        new ProcessorStatus { UpdatedAt = Started.AddDays(-2) }.Write(paths.Status);
        new RunMarker(paths).Begin(Started, Started.AddDays(-1));

        var told = new RunMarker(paths).Begin(Started.AddMinutes(1), Started.AddDays(-1));

        Assert.Contains("last seen working " + Started.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss"), told);
        Assert.Contains("the service itself crashed or was ended", told);
    }
}
