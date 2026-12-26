namespace DineroBook.CheckDesk;

/// <summary>A scanner library whose first call never comes back, like
/// one waiting for a scanner that is off. For install-test.ps1
/// (<c>--stuck-scanner</c>): the window must still close and open
/// again.</summary>
public sealed class StuckLibrary : IMagTekLibrary
{
    public string File => "pretend, never answers";

    public uint GetDevice(uint index, out string name) => throw Never();

    public uint OpenDevice(string name) => throw Never();

    public void CloseDevice(string name) => throw Never();

    public uint Connect(string address) => throw Never();

    public void SetTimeout(TimeSpan time) => throw Never();

    public string With(string options, string section, string key, string value, uint index = 0) => throw Never();

    public uint ProcessCheck(string device, string options, out string answer) => throw Never();

    public uint QueryInfo(string device, string section, out string answer) => throw Never();

    public string Value(string answer, string section, string key, uint index = 0) => throw Never();

    public byte[]? Image(string device, string url, uint bytes) => throw Never();

    private static Exception Never()
    {
        Thread.Sleep(Timeout.Infinite);
        return new InvalidOperationException();
    }
}
