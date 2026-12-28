using System.Reflection;
using System.Text.RegularExpressions;
using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>The words under the Windows service say what is wrong without naming where the data is read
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
            + @"\\10.5.48.2\XMLGateway\BOOutBox, or turn off ""Delete files from the register"" in Advanced settings.",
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

    private static StatusWords.Trouble? Say(string state, string message = "") =>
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
                Assert.DoesNotMatch(secret, line?.Problem + " " + line?.ToDo);
            }
        }
    }

    [Theory]
    [InlineData(ProcessorState.Idle, false)]
    [InlineData(ProcessorState.Sending, false)]
    [InlineData(ProcessorState.Waiting, false)]
    [InlineData(ProcessorState.CollectOnly, false)]
    [InlineData(ProcessorState.Off, false)]
    [InlineData(ProcessorState.Starting, false)]
    [InlineData(ProcessorState.NotSignedIn, true)]
    [InlineData(ProcessorState.KeyUnreadable, true)]
    [InlineData(ProcessorState.KeyRejected, true)]
    [InlineData(ProcessorState.StoreClosed, true)]
    [InlineData(ProcessorState.UpdateNeeded, true)]
    [InlineData(ProcessorState.SettingsInvalid, true)]
    [InlineData(ProcessorState.FolderUnavailable, true)]
    [InlineData(ProcessorState.RetryLater, true)]
    [InlineData(ProcessorState.FileStuck, true)]
    [InlineData(ProcessorState.Stopped, true)]
    [InlineData("a state of a newer service", true)]
    public void Each_state_is_fine_or_says_what_is_wrong(string state, bool wrong)
    {
        Assert.Equal(wrong, Say(state, "said by the service") is { Problem.Length: > 0 });
    }

    [Theory]
    [InlineData(0, "register's computer is on")]
    [InlineData(1, "register's computer is on")]
    [InlineData(2, "needs Advanced settings: call DineroBook support")]
    [InlineData(3, "needs Advanced settings: call DineroBook support")]
    [InlineData(4, "disk is full")]
    [InlineData(5, "tried again by itself")]
    public void A_register_that_cannot_be_read_says_what_to_do(int message, string toDo)
    {
        var line = Say(ProcessorState.FolderUnavailable, Messages[message]);
        Assert.Equal("The register cannot be read right now.", line!.Problem);
        Assert.Contains(toDo, line.ToDo);
    }

    /// <summary>The sales still arrive: nobody is told the register is not read.</summary>
    [Fact]
    public void The_back_offices_trouble_is_not_called_the_registers()
    {
        StatusWords.Trouble? BackOffice(string state, string message) => StatusWords.For(
            new ProcessorStatus { State = state, Message = message, UpdatedAt = Now }, Now, place: PlaceNames.BackOffice);
        Assert.Equal("The back office's changes cannot be read right now.", BackOffice(ProcessorState.FolderUnavailable, Messages[1])!.Problem);
        Assert.Contains("register's computer is on", BackOffice(ProcessorState.FolderUnavailable, Messages[1])!.ToDo);
        Assert.StartsWith("A part of the back office's changes cannot be sent.", BackOffice(ProcessorState.FileStuck, Messages[8])!.Problem);
        Assert.StartsWith("A part of the register's data cannot be sent.", Say(ProcessorState.FileStuck, Messages[8])!.Problem);
    }

    /// <summary>Install / Update puts it right, and that button is under the
    /// sentence; Advanced settings and the register have nothing to do with it.</summary>
    [Theory]
    [InlineData(ProcessorState.FolderUnavailable, @"Cannot use the data folder C:\ProgramData\DineroBook\Processor\state: Access is denied. [Windows 5] Open DineroBook Manager and choose Install / Update.", "Install / Update")]
    [InlineData(ProcessorState.SettingsInvalid, @"Cannot use the data folder C:\ProgramData\DineroBook\Processor\state: Access is denied. [Windows 5] Open DineroBook Manager and choose Install / Update.", "Install / Update")]
    [InlineData(ProcessorState.FolderUnavailable, "Cannot read this computer's temp folder: Access is denied. [Windows 5]", "Install / Update")]
    [InlineData(ProcessorState.FolderUnavailable, "Could not copy PJR001.XML into this computer's temp folder: Access is denied. [Windows 5] Trying again.", "Install / Update")]
    [InlineData(ProcessorState.FolderUnavailable, "Could not copy PJR001.XML into this computer's temp folder: There is not enough space on the disk. [Windows 112] Trying again.", "disk is full")]
    public void This_computers_own_folder_is_not_called_the_register(string state, string message, string toDo)
    {
        var line = Say(state, message);
        Assert.Equal("The service cannot use its own folder on this computer.", line!.Problem);
        Assert.Contains(toDo, line.ToDo);
    }

    /// <summary>The sentences those words are recognised by are the service's own.</summary>
    [Fact]
    public void The_service_still_says_it_that_way()
    {
        var code = string.Concat(new[] { "OutboxCollector.cs", "ProcessorEngine.cs" }
            .Select(f => File.ReadAllText(Path.Combine(FaultTests.SourceRoot(), "Processor.Core", f))));
        Assert.Equal(2, Regex.Matches(code, Regex.Escape("$\"Cannot use the data folder {")).Count);
        Assert.Contains("$\"Cannot read this computer's temp folder: {", code);
        Assert.Contains("into this computer's temp folder: {", code);
    }

    /// <summary>The data is safe; it must not read as "nothing is coming".</summary>
    [Fact]
    public void A_delete_that_fails_is_not_called_unreadable()
    {
        var line = Say(ProcessorState.FolderUnavailable, Messages[6]);
        Assert.StartsWith("The data is safe, but", line!.Problem);
    }

    [Fact]
    public void Sending_that_fails_says_to_look_at_the_internet()
    {
        Assert.Contains("has internet", Say(ProcessorState.RetryLater, Messages[7])!.ToDo);
    }

    [Theory]
    [InlineData(ProcessorState.Idle)]
    [InlineData(ProcessorState.CollectOnly)]
    public void A_service_that_went_quiet_needs_you_whatever_it_said_last(string state)
    {
        var status = new ProcessorStatus { State = state, UpdatedAt = Now };
        Assert.Null(StatusWords.For(status, Now + StatusWords.Late));
        Assert.Contains("Restart", StatusWords.For(status, Now + StatusWords.Late + TimeSpan.FromSeconds(1))!.ToDo);
    }

    /// <summary>However long ago it stopped.</summary>
    [Fact]
    public void A_stopped_service_is_called_stopped()
    {
        var status = new ProcessorStatus { State = ProcessorState.Stopped, UpdatedAt = Now };
        Assert.Contains("Start", StatusWords.For(status, Now.AddDays(3))!.ToDo);
        Assert.Equal("The service is stopped.", StatusWords.For(status, Now.AddDays(3))!.Problem);
    }

    [Fact]
    public void Nothing_written_yet_is_starting_and_then_a_problem()
    {
        Assert.Null(StatusWords.For(null, Now, StatusWords.Late));
        Assert.NotNull(StatusWords.For(null, Now, StatusWords.Late + TimeSpan.FromSeconds(1)));
        Assert.Contains("Install / Update", StatusWords.For(null, Now, tooOld: true)!.ToDo);
    }
}
