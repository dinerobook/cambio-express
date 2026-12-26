using System.Collections.Concurrent;
using System.Runtime.ExceptionServices;

namespace DineroBook.Processor;

/// <summary>Tells the collector, the moment it happens, that a file appeared
/// in Passport's folder (a test passes its own).</summary>
public interface IOutboxWatcher : IDisposable
{
    /// <summary>False once the watcher failed (the share dropped, its buffer
    /// overflowed): the collector makes a new one.</summary>
    bool Alive { get; }

    /// <summary>Why it failed, with the code ("" when it did not say).</summary>
    string Failure => "";

    /// <summary>The names noticed since the last call.</summary>
    IReadOnlyList<string> TakeNames();

    /// <summary>Completes when a name arrives or the watcher fails, so the
    /// collector wakes at once instead of at its next scan.</summary>
    Task Noticed { get; }
}

/// <summary>
/// A <see cref="FileSystemWatcher"/> on the BOOutbox share, the way the
/// owner's LdPosService catches every file before Modisoft's service moves
/// it away. A watcher on a network share can die without a word (the
/// Passport PC reboots, the SMB session goes stale), so it is never the only
/// way in: <see cref="OutboxCollector"/> still lists the folder every poll.
/// </summary>
public sealed class OutboxWatcher : IOutboxWatcher
{
    /// <summary>Making the watcher touches the share and can hang on a dead
    /// one, so it gets a time limit (LdPosService: 30 s).</summary>
    public static readonly TimeSpan StartTimeout = TimeSpan.FromSeconds(30);

    /// <summary>Starts a share has not answered yet, by folder: the next try
    /// waits for the same one, so a dead share never piles up threads.</summary>
    private static readonly ConcurrentDictionary<string, Task<FileSystemWatcher>> Starting = new(StringComparer.OrdinalIgnoreCase);

    private readonly FileSystemWatcher _watcher;
    private readonly ConcurrentQueue<string> _names = new();
    private readonly object _gate = new();
    private TaskCompletionSource _noticed = NewSignal();
    private volatile bool _alive = true;

    private OutboxWatcher(FileSystemWatcher watcher)
    {
        _watcher = watcher;
        // Created: a new file. Renamed: Passport (or a copy tool) writes a
        // temp name and renames it. Changed: a file rewritten in place.
        _watcher.Created += (_, e) => Add(e.Name);
        _watcher.Renamed += (_, e) => Add(e.Name);
        _watcher.Changed += (_, e) => Add(e.Name);
        _watcher.Error += (_, e) =>
        {
            Failure = Faults.Describe(e.GetException());
            _alive = false;
            Wake();
        };
    }

    public bool Alive => _alive;

    public string Failure { get; private set; } = "";

    public Task Noticed
    {
        get
        {
            lock (_gate) return _noticed.Task;
        }
    }

    /// <summary>A running watcher on <paramref name="folder"/>. Throws when it
    /// cannot be made, or not in time (the caller tries again later).</summary>
    public static OutboxWatcher Start(string folder, TimeSpan? timeout = null)
    {
        var start = Starting.GetOrAdd(folder, _ => Task.Run(() =>
        {
            var w = new FileSystemWatcher(folder)
            {
                Filter = "*",
                IncludeSubdirectories = false,
                // No DirectoryName: a new subfolder is not a file to send.
                NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size,
                // 64 KB: room for a burst of files from several registers.
                InternalBufferSize = 64 * 1024,
            };
            try
            {
                w.EnableRaisingEvents = true;
                return w;
            }
            catch
            {
                w.Dispose();
                throw;
            }
        }));
        try
        {
            if (!start.Wait(timeout ?? StartTimeout))
            {
                Faults.Observe(start);
                throw new FolderTimeoutException($"The folder {folder} did not answer within {(timeout ?? StartTimeout).TotalSeconds:N0} seconds.");
            }
            Starting.TryRemove(folder, out _);
            return new OutboxWatcher(start.Result);
        }
        catch (AggregateException ex) when (ex.InnerException is { } inner)
        {
            Starting.TryRemove(folder, out _);
            ExceptionDispatchInfo.Capture(inner).Throw();
            throw;
        }
    }

    public IReadOnlyList<string> TakeNames()
    {
        lock (_gate)
        {
            if (_noticed.Task.IsCompleted) _noticed = NewSignal();
        }
        var list = new List<string>();
        while (_names.TryDequeue(out var name)) list.Add(name);
        return list;
    }

    private void Add(string? name)
    {
        if (string.IsNullOrEmpty(name)) return;
        _names.Enqueue(name);
        Wake();
    }

    private void Wake()
    {
        lock (_gate) _noticed.TrySetResult();
    }

    private static TaskCompletionSource NewSignal() => new(TaskCreationOptions.RunContinuationsAsynchronously);

    public void Dispose()
    {
        _alive = false;
        try
        {
            _watcher.EnableRaisingEvents = false;
            _watcher.Dispose();
        }
        catch (Exception ex) when (ex is IOException or ObjectDisposedException)
        {
            // A dead share: nothing to release.
        }
        Wake();
    }
}
