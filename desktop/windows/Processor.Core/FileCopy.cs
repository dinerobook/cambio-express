namespace DineroBook.Processor;

/// <summary>Replacing a program's file: the program that just ended, or a
/// virus scanner looking at it, can hold it for some seconds more.</summary>
public static class FileCopy
{
    public static readonly TimeSpan Patience = TimeSpan.FromSeconds(10);

    public static void Over(string from, string to, TimeSpan? patience = null)
    {
        var until = Environment.TickCount64 + (long)(patience ?? Patience).TotalMilliseconds;
        while (true)
        {
            try
            {
                File.Copy(from, to, overwrite: true);
                return;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException && Environment.TickCount64 < until)
            {
                Thread.Sleep(250);
            }
        }
    }
}
