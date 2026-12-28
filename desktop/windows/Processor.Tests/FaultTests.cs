using System.ComponentModel;
using System.Net.Http;
using System.Net.Sockets;
using System.Runtime.CompilerServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text.RegularExpressions;
using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>What a problem looks like in the log: one line, its code in
/// brackets (owner, 2026-12-25).</summary>
public class FaultTests
{
    private static Exception Thrown(Action act)
    {
        try
        {
            act();
        }
        catch (Exception ex)
        {
            return ex;
        }
        throw new InvalidOperationException("nothing was thrown");
    }

    [Fact]
    public void Windows_own_number_is_in_the_brackets()
    {
        using var dir = new TempDir();
        Assert.EndsWith("[Windows 2]", Faults.Describe(Thrown(() => File.ReadAllBytes(dir.File("no.xml")))));
        Assert.EndsWith("[Windows 3]", Faults.Describe(Thrown(() => File.ReadAllBytes(dir.File(@"no\no.xml")))));
        Assert.EndsWith("[Windows 5]", Faults.Describe(Thrown(() => File.ReadAllBytes(dir.Path))));
        using var held = new FileStream(dir.File("held.xml"), FileMode.Create, FileAccess.Write, FileShare.None);
        Assert.EndsWith("[Windows 32]", Faults.Describe(Thrown(() => File.ReadAllBytes(dir.File("held.xml")))));
        Assert.EndsWith("[Windows 1069]", Faults.Describe(new InvalidOperationException("Cannot start.", new Win32Exception(1069))));
        Assert.EndsWith("[Windows 0x8009000B]", Faults.Describe(new CryptographicException(unchecked((int)0x8009000B))));
    }

    [Fact]
    public void A_network_failure_names_the_socket_error()
    {
        var ex = new HttpRequestException(HttpRequestError.NameResolutionError, "No such host is known. (dinerobook.com:443)",
            new SocketException(11001));
        Assert.EndsWith("[Windows 11001 HostNotFound]", Faults.Describe(ex));
        Assert.Equal("SecureConnectionError", Faults.Code(new HttpRequestException(HttpRequestError.SecureConnectionError, "The SSL connection could not be established.")));
    }

    [Fact]
    public void A_time_limit_says_timeout_and_which_one()
    {
        var closed = new IOException("Unable to read data", new SocketException(995));
        var ex = new TaskCanceledException("The request was canceled due to the configured HttpClient.Timeout of 120 seconds elapsing.",
            new TimeoutException("The operation was canceled.", new TaskCanceledException("The operation was canceled.", closed)));
        Assert.Equal("The request was canceled due to the configured HttpClient.Timeout of 120 seconds elapsing. [timeout]", Faults.Describe(ex));
        Assert.EndsWith("[timeout]", Faults.Describe(new FolderTimeoutException("The folder X did not answer within 20 seconds")));
    }

    [Fact]
    public void An_unexpected_error_says_what_and_where_on_one_line()
    {
        var ex = Thrown(() => new RunMarker(null!).End());
        var line = Faults.Unexpected(new AggregateException(ex));
        Assert.StartsWith("NullReferenceException: ", line);
        Assert.Contains("[NullReferenceException 0x80004003]", line);
        Assert.Contains(" at RunMarker.", line);
        Assert.DoesNotContain('\n', Faults.Describe(new IOException("two\r\nlines")));
    }

    /// <summary>A bare <c>ex.Message</c> has no code. Every message goes
    /// through <see cref="Faults"/>.</summary>
    [Fact]
    public void No_source_file_reports_an_error_without_its_code()
    {
        var root = SourceRoot();
        var bare = new[] { "Processor", "Processor.Core", "Manager" }
            .SelectMany(p => Directory.EnumerateFiles(Path.Combine(root, p), "*.cs", SearchOption.AllDirectories))
            .Where(f => !Regex.IsMatch(f, @"[\\/](obj|bin)[\\/]") && Path.GetFileName(f) != "Faults.cs")
            .SelectMany(f => File.ReadLines(f).Select((text, i) => (File: Path.GetFileName(f), Line: i + 1, Text: text)))
            .Where(x => Regex.IsMatch(x.Text, @"\b(ex|inner|e|err)\.Message\b"))
            .Select(x => $"{x.File}:{x.Line} {x.Text.Trim()}")
            .ToList();
        Assert.Empty(bare);
    }

    /// <summary>desktop/windows, where the programs' source is.</summary>
    internal static string SourceRoot([CallerFilePath] string path = "") => Path.GetFullPath(Path.Combine(Path.GetDirectoryName(path)!, ".."));

    /// <summary>A folder Windows refuses looked like an empty one: "Up to
    /// date", and not a word in the log.</summary>
    [Fact]
    public void A_folder_Windows_refuses_is_an_error_not_an_empty_folder()
    {
        using var dir = new TempDir();
        var info = new DirectoryInfo(dir.Path);
        var deny = new FileSystemAccessRule(WindowsIdentity.GetCurrent().User!, FileSystemRights.ListDirectory, AccessControlType.Deny);
        var security = info.GetAccessControl();
        security.AddAccessRule(deny);
        info.SetAccessControl(security);
        try
        {
            var ex = Assert.Throws<UnauthorizedAccessException>(() => new PassportFolder().List(dir.Path));
            Assert.EndsWith("[Windows 5]", Faults.Describe(ex));
        }
        finally
        {
            security.RemoveAccessRule(deny);
            info.SetAccessControl(security);
        }
    }
}
