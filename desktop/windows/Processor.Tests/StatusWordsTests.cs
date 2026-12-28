using System.Reflection;
using System.Text.RegularExpressions;
using DineroBook.Processor;
using Xunit;
using Health = DineroBook.Processor.StatusWords.Health;

namespace Processor.Tests;

/// <summary>Status says what is wrong without naming where the data is read
/// (owner, 2026-12-27).</summary>
public class StatusWordsTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 27, 12, 0, 0, TimeSpan.Zero);

    /// <summary>The service's own sentences, as they are in status.json.</summary>
    private static readonly string[] Messages =
    [
        @"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOOutBox: The network path was not found. [Windows 53]",
        @"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOInBox: It did not answer within 20 seconds. [timeout]",
        @"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOOutBox: Access to the path is denied. [Windows 5] 3 file(s) already copied are still being sent.",
        @"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOOutBox: The system cannot find the path. [Windows 3]",
        @"Could not copy PJR001.XML into C:\ProgramData\DineroBook\Processor\state\inbox: There is not enough space on the disk. [Windows 112] Trying again.",
        "Could not copy PJR001.XML from the Passport folder: The file is in use. [Windows 32] Trying again.",
        "Could not delete PJR001.XML from the Passport folder: Access is denied. [Windows 5] It was copied and will be sent; check that this computer may change files in "
            + @"\\10.5.48.2\XMLGateway\BOOutBox, or untick ""Delete files from XMLGateway"".",
        "Could not send PJR001.XML: No such host is known. [Windows 11001 HostNotFound] Trying it again in 5 second(s); the other files go on.",
        "1 file cannot be sent; the others go on. PJR001.XML, tried 12 times: DineroBook answered with an error [HTTP 500, request 3f0c]",
        @"Sending to DineroBook is off: 4 file(s) collected in C:\ProgramData\DineroBook\Processor\state\inbox.",
        "Opening the Passport folder…",
    ];

    /// <summary>These carry only our own sentences about the key or the account.</summary>
    private static readonly string[] SaidAsWritten =
    [
        ProcessorState.NotSignedIn, ProcessorState.KeyUnreadable, ProcessorState.KeyRejected,
        ProcessorState.StoreClosed, ProcessorState.UpdateNeeded,
    ];

    private static IEnumerable<string> States =>
        typeof(ProcessorState).GetFields(BindingFlags.Public | BindingFlags.Static).Select(f => (string)f.GetRawConstantValue()!);

    private static StatusWords.Line Say(string state, string message = "") =>
        StatusWords.For(new ProcessorStatus { State = state, Message = message, UpdatedAt = Now }, Now);

    [Fact]
    public void No_state_names_a_folder_or_a_file()
    {
        var secret = new Regex(@"BOOut|BOIn|XMLGateway|Passport|\\|\.xml|inbox", RegexOptions.IgnoreCase);
        foreach (var state in States.Append("a state of a newer service").Except(SaidAsWritten))
        {
            foreach (var message in Messages)
            {
                var line = Say(state, message);
                Assert.DoesNotMatch(secret, line.Problem + " " + line.ToDo);
            }
        }
    }

    [Theory]
    [InlineData(ProcessorState.Idle, Health.Fine)]
    [InlineData(ProcessorState.Sending, Health.Fine)]
    [InlineData(ProcessorState.Waiting, Health.Fine)]
    [InlineData(ProcessorState.CollectOnly, Health.Fine)]
    [InlineData(ProcessorState.Off, Health.Fine)]
    [InlineData(ProcessorState.Starting, Health.Starting)]
    [InlineData(ProcessorState.NotSignedIn, Health.NeedsYou)]
    [InlineData(ProcessorState.KeyUnreadable, Health.NeedsYou)]
    [InlineData(ProcessorState.KeyRejected, Health.NeedsYou)]
    [InlineData(ProcessorState.StoreClosed, Health.NeedsYou)]
    [InlineData(ProcessorState.UpdateNeeded, Health.NeedsYou)]
    [InlineData(ProcessorState.SettingsInvalid, Health.NeedsYou)]
    [InlineData(ProcessorState.FolderUnavailable, Health.NeedsYou)]
    [InlineData(ProcessorState.RetryLater, Health.NeedsYou)]
    [InlineData(ProcessorState.FileStuck, Health.NeedsYou)]
    [InlineData(ProcessorState.Stopped, Health.NeedsYou)]
    [InlineData("a state of a newer service", Health.NeedsYou)]
    public void Each_state_is_fine_or_says_what_is_wrong(string state, Health health)
    {
        var line = Say(state, "said by the service");
        Assert.Equal(health, line.Health);
        Assert.Equal(health == Health.NeedsYou, line.Problem.Length > 0);
        if (health != Health.NeedsYou) Assert.Equal("", line.ToDo);
    }

    [Theory]
    [InlineData(0, "register's computer is on")]
    [InlineData(1, "register's computer is on")]
    [InlineData(2, "choose Check")]
    [InlineData(3, "choose Check")]
    [InlineData(4, "disk is full")]
    [InlineData(5, "tried again by itself")]
    public void A_register_that_cannot_be_read_says_what_to_do(int message, string toDo)
    {
        var line = Say(ProcessorState.FolderUnavailable, Messages[message]);
        Assert.Equal("The register cannot be read right now.", line.Problem);
        Assert.Contains(toDo, line.ToDo);
    }

    /// <summary>The data is safe; it must not read as "nothing is coming".</summary>
    [Fact]
    public void A_delete_that_fails_is_not_called_unreadable()
    {
        var line = Say(ProcessorState.FolderUnavailable, Messages[6]);
        Assert.StartsWith("The data is safe, but", line.Problem);
    }

    [Fact]
    public void Sending_that_fails_says_to_look_at_the_internet()
    {
        Assert.Contains("has internet", Say(ProcessorState.RetryLater, Messages[7]).ToDo);
    }

    [Theory]
    [InlineData(ProcessorState.Idle)]
    [InlineData(ProcessorState.CollectOnly)]
    public void A_service_that_went_quiet_needs_you_whatever_it_said_last(string state)
    {
        var status = new ProcessorStatus { State = state, UpdatedAt = Now };
        Assert.Equal(Health.Fine, StatusWords.For(status, Now + StatusWords.Late).Health);
        Assert.Contains("Restart", StatusWords.For(status, Now + StatusWords.Late + TimeSpan.FromSeconds(1)).ToDo);
    }

    /// <summary>However long ago it stopped.</summary>
    [Fact]
    public void A_stopped_service_is_called_stopped()
    {
        var status = new ProcessorStatus { State = ProcessorState.Stopped, UpdatedAt = Now };
        Assert.Contains("Start", StatusWords.For(status, Now.AddDays(3)).ToDo);
        Assert.Equal("The service is stopped.", StatusWords.For(status, Now.AddDays(3)).Problem);
    }

    [Fact]
    public void Nothing_written_yet_is_starting_and_then_a_problem()
    {
        Assert.Equal(Health.Starting, StatusWords.For(null, Now, StatusWords.Late).Health);
        Assert.Equal(Health.NeedsYou, StatusWords.For(null, Now, StatusWords.Late + TimeSpan.FromSeconds(1)).Health);
        Assert.Contains("Install / Update", StatusWords.For(null, Now, tooOld: true).ToDo);
    }

    /// <summary>A problem on either side is said, though the other works.</summary>
    [Fact]
    public void A_problem_goes_before_what_works()
    {
        var fine = Say(ProcessorState.Idle);
        var starting = Say(ProcessorState.Starting);
        var wrong = Say(ProcessorState.FolderUnavailable, Messages[1]);
        Assert.Same(wrong, StatusWords.Together(fine, wrong));
        Assert.Same(wrong, StatusWords.Together(wrong, starting));
        Assert.Same(starting, StatusWords.Together(fine, starting));
        Assert.Equal(Health.Fine, StatusWords.Together(fine, fine).Health);
    }
}
