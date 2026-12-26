namespace DineroBook.Processor;

/// <summary>
/// Time that only ever goes forward, for every wait: it starts at the
/// computer's clock and from then on counts what really passed. Someone (or
/// Windows' own time service) setting the clock back an hour must not make
/// "again in 5 seconds" an hour and 5 seconds. What is written down or shown
/// (a list, the status) keeps the computer's own clock.
/// </summary>
public sealed class SteadyTime(TimeProvider time)
{
    private readonly DateTimeOffset _start = time.GetUtcNow();
    private readonly long _stamp = time.GetTimestamp();

    public DateTimeOffset Now => _start + time.GetElapsedTime(_stamp);
}
