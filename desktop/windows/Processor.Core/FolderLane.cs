using Microsoft.Extensions.Logging;

namespace DineroBook.Processor;

/// <summary>
/// One Passport folder from end to end: an <see cref="OutboxCollector"/>
/// that copies its files to this computer and a <see cref="ProcessorEngine"/>
/// that sends them. The service runs two, BOOutBox and BOInBox, side by side
/// (owner, 2026-12-25: neither may ever hold up the other), so a lane shares
/// nothing that can be waited on: its own two loops, its own files on disk
/// (<see cref="DataPaths.ForBoInBox"/>), its own retry and pause, and its own
/// upload address, which the server counts against a rate limit of its own.
/// Nothing that goes wrong in a pass stops a loop.
/// </summary>
public sealed class FolderLane : IDisposable
{
    private static readonly TimeSpan AfterUnexpectedError = TimeSpan.FromSeconds(30);

    /// <summary>An error that keeps coming back is not written every time.</summary>
    private static readonly TimeSpan SayAgainEvery = TimeSpan.FromMinutes(30);

    private readonly SteadyTime _steady;
    private readonly ILogger _log;
    private readonly OutboxCollector _collector;
    private readonly ProcessorEngine _engine;

    /// <param name="config">Called twice: each loop reads the settings on its
    /// own (an <see cref="IConfigSource"/> belongs to one thread).</param>
    /// <param name="folder">Called twice: a listing that hangs in one loop is
    /// nobody else's.</param>
    /// <param name="othersMayWrite">See <see cref="OutboxCollector"/>.</param>
    public FolderLane(
        string name,
        DataPaths paths,
        Func<IConfigSource> config,
        Func<IPassportFolder> folder,
        Func<Uri, string, IAgentUploader> uploaderFor,
        TimeProvider time,
        ILogger log,
        string version,
        Func<string, IOutboxWatcher?>? watcherFor = null,
        bool othersMayWrite = false)
    {
        _log = new SafeLogger(log, name);
        _steady = new SteadyTime(time);
        ProcessorEngine? engine = null;
        var collector = new OutboxCollector(paths, config(), folder(), time, _log, watcherFor,
            onCopied: () => engine?.Nudge(), othersMayWrite: othersMayWrite);
        engine = new ProcessorEngine(paths, config(), folder(), uploaderFor, time, _log, version,
            inbox: paths.Inbox,
            onFinished: (file, delete) => InboxFiles.Finish(paths, file, delete, time.GetUtcNow(), time.LocalTimeZone),
            source: () => new ProcessorEngine.SourceInfo(collector.Problem, collector.MissedCount, collector.Opening),
            goesAgain: collector.GoesAgain);
        _collector = collector;
        _engine = engine;
    }

    /// <summary>Copies and sends until <paramref name="ct"/> stops it, then
    /// records the uploads that made it (the rest go again next time and come
    /// back "duplicate" if the server had them).</summary>
    public async Task RunAsync(CancellationToken ct)
    {
        try
        {
            await Task.WhenAll(
                Loop("collect", () => Task.Run(_collector.RunOnce, ct).OrStop(ct), wait => WaitForCollector(wait, ct), ct),
                Loop("send", () => Task.Run(() => _engine.RunCycleAsync(ct), ct),
                    wait => _engine.WaitAsync(wait, ct), ct)).ConfigureAwait(false);
        }
        finally
        {
            await _engine.DrainAsync(TimeSpan.FromSeconds(10)).ConfigureAwait(false);
            _engine.Stopped();
        }
    }

    /// <summary>Until the next pass is due, or the watcher notices a file.</summary>
    private async Task WaitForCollector(TimeSpan wait, CancellationToken ct)
    {
        if (wait <= TimeSpan.Zero) return;
        await Task.WhenAny(Task.Delay(wait, ct), _collector.Noticed).ConfigureAwait(false);
        ct.ThrowIfCancellationRequested();
    }

    private async Task Loop(string loop, Func<Task<TimeSpan>> pass, Func<TimeSpan, Task> waitFor, CancellationToken ct)
    {
        // Each loop on its own thread: a pass that blocks on a dead share
        // (up to its time limit) never holds up another loop.
        await Task.Yield();
        var said = (What: "", At: DateTimeOffset.MinValue);
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await waitFor(await pass().ConfigureAwait(false)).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                // The wait counts too: a loop that ended here would leave its
                // folder unread with nothing to show for it.
                var what = Faults.Unexpected(ex);
                if (what != said.What || _steady.Now - said.At >= SayAgainEvery)
                {
                    said = (what, _steady.Now);
                    _log.LogError(ex, "Unexpected error while the service was busy with \"{Loop}\"; carrying on in {Seconds} seconds.",
                        loop, AfterUnexpectedError.TotalSeconds);
                }
                await Task.WhenAny(Task.Delay(AfterUnexpectedError, ct)).ConfigureAwait(false);
            }
        }
    }

    public void Dispose() => _collector.Dispose();
}
