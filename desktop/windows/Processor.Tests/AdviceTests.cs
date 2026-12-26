using DineroBook.Processor;
using Xunit;

namespace Processor.Tests;

/// <summary>What to do, under a problem in the Manager (owner, 2026-12-25).</summary>
public class AdviceTests
{
    [Theory]
    [InlineData(@"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOOutBox: The network path was not found. [Windows 53]", "same network as it, by cable or Wi-Fi")]
    [InlineData(@"Cannot open the Passport folder \\10.5.48.2\XMLGateway\BOInBox: It did not answer within 20 seconds. [timeout]", "same network as it, by cable or Wi-Fi")]
    [InlineData(@"Cannot open the Passport folder \\x\y: Access to the path is denied. [Windows 5]", "let this computer read it")]
    [InlineData(@"Cannot open the Passport folder \\x\y: You can't access this shared folder. [Windows 1272]", "Leave that protection on")]
    [InlineData(@"Cannot open the Passport folder \\x\y: It's not secure. [Windows 384]", "Do not turn SMB1 on here")]
    [InlineData("Could not copy A.XML from the Passport folder: Access is denied. [Windows 5] Trying again.", "let this computer read it")]
    [InlineData(@"Could not copy A.XML into C:\x\inbox: There is not enough space on the disk. [Windows 112] Trying again.", "disk is full")]
    [InlineData("Could not send A.XML: No such host is known. [Windows 11001 HostNotFound] Trying it again in 5 second(s); the other files go on.", "has internet")]
    [InlineData("Could not send A.XML: The request timed out. [timeout] Trying it again.", "has internet")]
    [InlineData("Could not send A.XML: DineroBook answered with an error [HTTP 503, request 3f0c] Trying it again.", "Nothing to do here")]
    [InlineData("Could not reach DineroBook: The SSL connection could not be established. [SecureConnectionError]", "date and time")]
    public void A_code_says_what_to_do(string problem, string advice)
    {
        Assert.Contains(advice, Advice.For(problem));
        Assert.StartsWith(problem + "\nWhat to do: ", Advice.Under(problem));
    }

    [Theory]
    [InlineData("Up to date.")]
    [InlineData("")]
    [InlineData("DineroBook refused the agent key. Open DineroBook Manager and choose Connect again. [HTTP 401, request 3f0c]")] // says it itself
    [InlineData("Could not save: Something odd. [Windows 99999]")]
    public void No_advice_is_better_than_a_guess(string text)
    {
        Assert.Equal("", Advice.For(text));
        Assert.Equal(text, Advice.Under(text));
    }

    /// <summary>Every code that means "the folder or the way to it is gone"
    /// has something to say.</summary>
    [Fact]
    public void Every_folder_failure_has_advice()
    {
        for (var code = 1; code < 3000; code++)
        {
            if (Faults.IsFolderGone(new IOException("x", unchecked((int)0x80070000) | code)))
            {
                Assert.NotEqual("", Advice.ForFolder("Windows " + code));
            }
        }
    }
}
