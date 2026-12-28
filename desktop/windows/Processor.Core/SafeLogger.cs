using Microsoft.Extensions.Logging;

namespace DineroBook.Processor;

/// <summary>
/// A log that never throws: one log refusing a line (a full Windows Event
/// Log) must not end a loop, or the service at every start. Every other log
/// has already been given the line. Both lanes write one log, so each says
/// its name first (<paramref name="name"/>, or "" for none). No line names a
/// folder of the register (<see cref="PlaceNames"/>).
/// </summary>
public sealed class SafeLogger(ILogger inner, string name = "") : ILogger
{
    private readonly string _before = name.Length > 0 ? $"[{name}] " : "";

    public IDisposable? BeginScope<TState>(TState state) where TState : notnull => inner.BeginScope(state);

    public bool IsEnabled(LogLevel logLevel) => inner.IsEnabled(logLevel);

    public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
        Func<TState, Exception?, string> formatter)
    {
        try
        {
            inner.Log(logLevel, eventId, state, exception, (s, e) => PlaceNames.Hide(_before + formatter(s, e)));
        }
        catch (Exception)
        {
            // Nowhere left to say it.
        }
    }
}
