using System.Text.Json.Nodes;
using DineroBook.CheckDesk;
using Xunit;

namespace CheckDesk.Tests;

// What the window does around the page: a second start, a small screen
// and the program's own version.
public class WindowTests
{
    [Theory]
    [InlineData(true, true, 0, SecondStartStep.Show)]
    [InlineData(true, true, 60, SecondStartStep.Show)]
    [InlineData(false, true, 3, SecondStartStep.Wait)] // opening or closing
    [InlineData(true, false, 3, SecondStartStep.Wait)] // busy for a moment
    [InlineData(false, true, 11, SecondStartStep.Replace)] // closed, but still there
    [InlineData(true, false, 11, SecondStartStep.Ask)]
    public void A_second_start(bool hasWindow, bool answers, int seconds, SecondStartStep step)
    {
        Assert.Equal(step, SecondStart.Next(hasWindow, answers, TimeSpan.FromSeconds(seconds)));
    }

    [Theory]
    [InlineData(1920, 1.0, 1.0)]
    [InlineData(1920, 1.5, 1.0)]
    [InlineData(1920, 2.0, 0.932)] // 960 wide
    [InlineData(1366, 1.5, 0.884)]
    [InlineData(1024, 1.0, 0.994)]
    [InlineData(0, 1.0, 1.0)]
    [InlineData(200, 1.0, 0.4)]
    public void A_small_screen_gets_a_smaller_page(int width, double scale, double zoom)
    {
        Assert.Equal(zoom, PageZoom.For(width, scale), 3);
    }

    private sealed class FakeUpdates : IAppUpdates
    {
        public string Version => "1.1.0";
        public string? Waiting { get; set; }
        public bool Restart() => Waiting is not null;
    }

    private static JsonObject Ask(FakeUpdates updates, string message) =>
        (JsonObject)JsonNode.Parse(new AppBridge(updates).Handle(message)!)!;

    [Fact]
    public void The_page_hears_the_version_and_the_one_waiting()
    {
        var updates = new FakeUpdates();
        var reply = Ask(updates, """{"type":"app.info","id":3}""");
        Assert.Equal("app.reply", (string)reply["type"]!);
        Assert.Equal(3, (long)reply["id"]!);
        Assert.Equal("1.1.0", (string)reply["version"]!);
        Assert.Null(reply["update"]);

        updates.Waiting = "1.2.0";
        Assert.Equal("1.2.0", (string)Ask(updates, """{"type":"app.info","id":4}""")["update"]!);
    }

    [Theory]
    [InlineData(null, false)]
    [InlineData("1.2.0", true)]
    public void Restart_only_with_a_version_waiting(string? waiting, bool ok)
    {
        var reply = Ask(new FakeUpdates { Waiting = waiting }, """{"type":"app.restart","id":1}""");
        Assert.Equal(ok, (bool)reply["ok"]!);
    }

    [Theory]
    [InlineData("not json")]
    [InlineData("[1]")]
    [InlineData("""{"type":"scanner.info","id":1}""")]
    [InlineData("""{"type":"app.restart"}""")]
    public void Anything_else_is_not_its_message(string message)
    {
        Assert.Null(new AppBridge(new FakeUpdates()).Handle(message));
    }
}
