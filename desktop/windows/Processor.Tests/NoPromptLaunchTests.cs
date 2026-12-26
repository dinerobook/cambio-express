using System.Xml.Linq;
using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>
/// <see cref="NoPromptLaunch"/>: the scheduled task and the desktop shortcut
/// that open DineroBook Manager with administrator rights, without the
/// Windows prompt (the owner's LdPosService way). Creating the task itself
/// needs administrator rights, so these check what is asked of Windows and
/// that the shortcut file says the right thing.
/// </summary>
public class NoPromptLaunchTests
{
    private const string Installed = @"C:\Program Files\DineroBook\Processor\DineroBookManager.exe";

    [Fact]
    public void The_task_starts_the_Program_Files_copy_with_highest_privileges_and_never_by_itself()
    {
        Assert.Equal(["/Create", "/F", "/TN", NoPromptLaunch.TaskName, "/XML", @"C:\x\task.xml"], NoPromptLaunch.CreateArguments(@"C:\x\task.xml"));

        var task = XDocument.Parse(NoPromptLaunch.TaskXml(Installed, "S-1-5-21-1").Replace("UTF-16", "utf-8")).Root!;
        string Value(string name) => task.Descendants().Single(e => e.Name.LocalName == name).Value;
        Assert.Equal(Installed, Value("Command"));
        // The flag that stops it sending itself round again.
        Assert.Equal("--from-task", Value("Arguments"));
        Assert.Equal("HighestAvailable", Value("RunLevel"));
        Assert.Equal("InteractiveToken", Value("LogonType"));
        Assert.Equal("S-1-5-21-1", Value("UserId"));
        Assert.Empty(task.Descendants().Single(e => e.Name.LocalName == "Triggers").Elements());
    }

    /// <summary>Windows ends a task after three days, and starts none on
    /// battery, unless told otherwise.</summary>
    [Fact]
    public void The_window_is_never_ended_by_Windows_and_opens_on_battery_too()
    {
        var xml = NoPromptLaunch.TaskXml(Installed, "S-1-5-21-1");
        Assert.Contains("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml);
        Assert.Contains("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", xml);
        Assert.Contains("<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>", xml);
    }

    [Fact]
    public void Running_and_removing_name_the_same_task()
    {
        Assert.Equal(["/Run", "/TN", NoPromptLaunch.TaskName], NoPromptLaunch.RunArguments);
        Assert.Equal(["/Delete", "/F", "/TN", NoPromptLaunch.TaskName], NoPromptLaunch.DeleteArguments);
        Assert.Equal("/Run /TN \"DineroBook\\Manager\"", NoPromptLaunch.ShortcutArguments);
    }

    [Fact]
    public void The_shortcut_runs_the_task_with_the_Managers_icon()
    {
        using var dir = new TempDir();
        var path = Path.Combine(dir.Path, NoPromptLaunch.ShortcutName);
        var icon = Path.Combine(Environment.SystemDirectory, "notepad.exe"); // any real file

        NoPromptLaunch.WriteShortcut(path, NoPromptLaunch.Schtasks, NoPromptLaunch.ShortcutArguments, icon,
            dir.Path, "test");

        var (target, arguments, iconFile) = NoPromptLaunch.ReadShortcut(path);
        Assert.Equal(NoPromptLaunch.Schtasks, target, ignoreCase: true);
        Assert.Equal(NoPromptLaunch.ShortcutArguments, arguments);
        Assert.Equal(icon, iconFile, ignoreCase: true);
    }
}
