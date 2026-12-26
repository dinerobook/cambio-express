using DineroBook.CheckDesk;
using Xunit;

namespace CheckDesk.Tests;

public class ExcellaCodesTests
{
    [Theory]
    [InlineData(6u, ScanErrors.NotConnected)]
    [InlineData(8u, ScanErrors.NotConnected)]
    [InlineData(25u, ScanErrors.NotConnected)]
    [InlineData(26u, ScanErrors.NotConnected)]
    [InlineData(49u, ScanErrors.NotConnected)]
    [InlineData(10u, ScanErrors.NoCheck)]
    [InlineData(15u, ScanErrors.NoCheck)]
    [InlineData(23u, ScanErrors.NoCheck)]
    [InlineData(16u, ScanErrors.Failed)]
    [InlineData(999u, ScanErrors.Failed)]
    public void A_failed_call(uint status, string error)
    {
        Assert.Equal(error, ExcellaCodes.FromCall(status));
    }

    // The call said OK, but the document did not go through.
    [Theory]
    [InlineData("202", ScanErrors.NoCheck)]
    [InlineData("250", ScanErrors.NoCheck)]
    [InlineData("204", ScanErrors.Jam)]
    [InlineData(" 205 ", ScanErrors.Jam)]
    [InlineData("201", ScanErrors.Failed)]
    [InlineData("351", ScanErrors.Failed)]
    public void A_document_that_did_not_go_through(string code, string error)
    {
        Assert.Equal(error, ExcellaCodes.FromDocument(code));
    }

    [Theory]
    [InlineData("0")]
    [InlineData("")]
    [InlineData(null)]
    [InlineData("OK")]
    public void A_document_that_did(string? code)
    {
        Assert.Null(ExcellaCodes.FromDocument(code));
    }
}
