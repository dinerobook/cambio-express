using System.Globalization;
using Microsoft.Extensions.Logging;

namespace DineroBook.Processor;

/// <summary>
/// The Processor's pipeline: list the folder → wait until each file held
/// still → read its business day → send, several at a time → ledger. In the
/// service the folder is the local inbox: <see cref="OutboxCollector"/> copies
/// each file there from Passport's BOOutbox the moment it is complete, and a
/// file's inbox copy is deleted once the server has it (or refused it for
/// good).
/// The service calls <see cref="RunCycleAsync"/>, then
/// <see cref="WaitAsync"/> for the time it returns (or until an upload
/// finishes), in a loop.
/// <para>
/// The rules it keeps:
/// <list type="bullet">
/// <item>read only — the engine never moves, renames, deletes or locks a
/// Passport file (only the collector may delete one, and only when the store
/// turned on "Delete files from the register");</item>
/// <item>a file goes up once its size and time held still across two
/// polls;</item>
/// <item>from the service's inbox every file goes the moment it is listed,
/// in the order the files arrived, many at once (owner, 2026-11-20). Without
/// an inbox (tests, a folder read directly) business days go in order
/// (<see cref="UploadScheduler"/>);</item>
/// <item>a slow or failing file never holds up files of its own day; it is
/// retried with backoff;</item>
/// <item>nothing is ever dropped: every answer but "accepted" and "refused
/// for good (422)" leaves the file to be tried again;</item>
/// <item>every start sends every file once more, after the ones that never
/// went (owner, 2026-12-28): the server alone keeps a file from counting
/// twice, the ledgers only say which files are new;</item>
/// <item>every file in the folder goes, and no fixed number at once: the
/// server's rate limit (<see cref="UploadPacer"/>) is the only limit (owner,
/// 2026-11-18);</item>
/// <item>a network share that stops answering is "folder unavailable", never
/// a hang (<see cref="PassportFolder"/>'s time limits).</item>
/// </list>
/// All bookkeeping happens on the thread that calls RunCycleAsync; an
/// upload task only reads the file and talks to the server.
/// </para>
/// </summary>
public sealed class ProcessorEngine
{
    /// <summary>With many files ready, the folder is listed again only this
    /// often (listing 100,000 files on a network share every 5 seconds is
    /// wasted work while a backlog drains).</summary>
    public static readonly TimeSpan BacklogSweepEvery = TimeSpan.FromMinutes(1);
    public const int BacklogThreshold = 50;

    /// <summary>When the engine cannot run (no key, bad settings) or is
    /// paused, it still looks again this often, so a new key or new settings
    /// take effect quickly.</summary>
    public static readonly TimeSpan RecheckEvery = TimeSpan.FromSeconds(10);

    /// <summary>Business days read per pass (a first run in a big folder
    /// reads them over several passes).</summary>
    public const int DayReadsPerCycle = 500;

    /// <summary>This many different files failing with none going through in
    /// between means DineroBook (or the network) is down: one upload at a
    /// time, with the backoff ladder between them, until one goes through.
    /// One bad file failing again and again never counts as that.</summary>
    public const int OutageStreak = 4;

    private static readonly TimeSpan StatusEvery = TimeSpan.FromSeconds(2);
    private static readonly TimeSpan ProgressEvery = TimeSpan.FromMinutes(1);
    private static readonly TimeSpan RepeatProblemLogEvery = TimeSpan.FromMinutes(30);

    private readonly DataPaths _paths;
    private readonly IConfigSource _config;
    private readonly IPassportFolder _folder;
    private readonly Func<Uri, string, IAgentUploader> _uploaderFor;
    private readonly TimeProvider _time;
    private readonly SteadyTime _steady;
    private readonly ILogger _log;
    private readonly Action<ProcessorStatus> _writeStatus;

    private readonly string? _inbox;
    private readonly Action<string, bool>? _onFinished;
    private readonly Func<SourceInfo>? _source;
    private volatile bool _nudged;
    private readonly UploadScheduler _schedule;
    private readonly UploadPacer _pacer = new();
    private readonly List<InFlight> _inFlight = new();
    private readonly ProcessorStatus _status;
    private readonly object _signalGate = new();
    private TaskCompletionSource _activity = NewSignal();

    /// <summary>The files dealt with since this start, and whether the inbox
    /// copy is to be kept.</summary>
    private readonly Dictionary<string, bool> _done = new(StringComparer.OrdinalIgnoreCase);
    private FileLedger? _sent;
    private FileLedger? _skipped;
    private EngineConfig? _cfg;
    private IAgentUploader? _uploader;
    private int _generation;
    private readonly int _maxInFlight;
    private string _watchFolder = "";
    private DateTimeOffset _nextSweepAt = DateTimeOffset.MinValue;
    private bool _folderOk = true;

    private DateTimeOffset _pausedUntil;
    /// <summary>The pause is the ladder of an outage, over with the first
    /// file that goes through; any other lasts its full time.</summary>
    private bool _pausedByOutage;
    /// <summary>The files that failed since one last went through.</summary>
    private readonly HashSet<string> _failing = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>Uploads that were on their way together are one try of the
    /// network: together they climb the ladder one step.</summary>
    private int _round;
    private int _outageStep;
    /// <summary>What the last try said while nothing goes through: shown until
    /// something does, not only between two tries.</summary>
    private string _trouble = "";
    /// <summary>"Send to DineroBook" is off: files are only collected.</summary>
    private bool _collectingOnly;

    private DateOnly _today;
    private int _todayCount;
    private DateTimeOffset _lastStatusWrite;
    private DateTimeOffset _lastProgressLog;
    private int _sentSinceProgress;
    private (string State, string Message, DateTimeOffset At)? _lastLoggedProblem;
    /// <summary>What was written about one file, and when (<see cref="SayNow"/>).</summary>
    private readonly Dictionary<string, DateTimeOffset> _said = new();
    private bool _statusWriteFailed;

    private sealed record InFlight(TrackedFile File, BusinessDay Day, int Generation, int Round, Task<Attempt> Task);

    /// <summary>How collecting from Passport's folder is going
    /// (<see cref="OutboxCollector"/>), for the status page.</summary>
    public readonly record struct SourceInfo(string Problem, int Missed, bool Opening = false);

    private enum AttemptKind { Uploaded, NotReady, Gone, DayChanged, ReadFailed, Cancelled }

    private sealed record Attempt(AttemptKind Kind, UploadResult? Result = null, BusinessDay Day = default, string Error = "");

    public ProcessorEngine(
        DataPaths paths,
        IConfigSource config,
        IPassportFolder folder,
        Func<Uri, string, IAgentUploader> uploaderFor,
        TimeProvider time,
        ILogger log,
        string version,
        Action<ProcessorStatus>? writeStatus = null,
        int? maxInFlight = null,
        string? inbox = null,
        Action<string, bool>? onFinished = null,
        Func<SourceInfo>? source = null,
        Func<string, bool>? goesAgain = null)
    {
        // inbox: send from this local folder instead of the Passport folder
        // (the service); onFinished: a file is done with (accepted, or
        // refused for good) — the service deletes its inbox copy (true) or
        // archives it (InboxFiles.Finish); source:
        // how the collector is doing; goesAgain: the collector copied it in
        // an earlier run too.
        _inbox = inbox;
        _onFinished = onFinished;
        _source = source;
        // From the inbox every file is whole and goes at once, as it came
        // (owner, 2026-11-20): no business-day order, no settling.
        _schedule = new UploadScheduler(inOrder: inbox is null, again: name =>
            _sent!.Contains(name) || _skipped!.Contains(name) || (goesAgain?.Invoke(name) ?? false));
        _paths = paths;
        _config = config;
        _folder = folder;
        _uploaderFor = uploaderFor;
        _time = time;
        _steady = new SteadyTime(time);
        _log = log;
        _writeStatus = writeStatus ?? (s => s.Write(paths.Status));
        // Tests only: the real service has no fixed limit.
        _maxInFlight = maxInFlight ?? int.MaxValue;
        _status = new ProcessorStatus { Version = version, Running = true, StartedAt = time.GetUtcNow() };
    }

    /// <summary>The status as last written (for tests and the console).</summary>
    public ProcessorStatus Status => _status;

    /// <summary>The schedule (for tests).</summary>
    public UploadScheduler Schedule => _schedule;

    public int UploadsInFlight => _inFlight.Count;

    /// <summary>For every wait (<see cref="SteadyTime"/>).</summary>
    private DateTimeOffset Now => _steady.Now;

    /// <summary>This computer's clock: for what is written down or shown.</summary>
    private DateTimeOffset Clock => _time.GetUtcNow();

    /// <summary>Nothing goes through: DineroBook or the network is down.</summary>
    private bool Down => _failing.Count >= OutageStreak;

    private static TaskCompletionSource NewSignal() => new(TaskCreationOptions.RunContinuationsAsynchronously);

    private void Signal()
    {
        lock (_signalGate) _activity.TrySetResult();
    }

    /// <summary>A file just arrived in the inbox: list it on the next pass
    /// instead of at the next poll. Safe from any thread.</summary>
    public void Nudge()
    {
        _nudged = true;
        Signal();
    }

    /// <summary>Waits <paramref name="wait"/>, or less when an upload
    /// finishes first.</summary>
    public async Task WaitAsync(TimeSpan wait, CancellationToken ct)
    {
        Task signal;
        lock (_signalGate) signal = _activity.Task;
        if (wait <= TimeSpan.Zero || signal.IsCompleted) return;
        await Task.WhenAny(Task.Delay(wait, _time, ct), signal).ConfigureAwait(false);
        ct.ThrowIfCancellationRequested();
    }

    /// <summary>One pass. It never waits on an upload (those run on their
    /// own), so it finishes at once; the returned time is when the next
    /// pass is due.</summary>
    public Task<TimeSpan> RunCycleAsync(CancellationToken ct) => Task.FromResult(RunCycle(ct));

    private TimeSpan RunCycle(CancellationToken ct)
    {
        lock (_signalGate)
        {
            if (_activity.Task.IsCompleted) _activity = NewSignal();
        }
        if (!OpenLedgers())
        {
            FlushStatus(force: true);
            return RecheckEvery;
        }
        Collect();

        var cfg = _config.Current(out var changed);
        if (changed || _cfg is null) Apply(cfg);
        var poll = TimeSpan.FromSeconds(cfg.Settings.EffectivePollSeconds);

        if (cfg.State == ProcessorState.Off)
        {
            _lastLoggedProblem = null;
            _status.Uploading = _inFlight.Count;
            _status.NextTryAt = null;
            SetState(ProcessorState.Off, cfg.Problem);
            FlushStatus(force: true);
            return poll;
        }
        if (!cfg.Settings.SendToDineroBook)
        {
            CollectOnly();
            FlushStatus(force: true);
            return poll;
        }
        if (_collectingOnly)
        {
            _collectingOnly = false;
            _nextSweepAt = DateTimeOffset.MinValue;
            // As after a start: every file once more.
            _done.Clear();
            _log.LogInformation("Sending to DineroBook is on again: the files waiting in the temp folder go now, then every file still at the register once more.");
        }

        if (!cfg.CanRun)
        {
            Problem(cfg.State, cfg.Problem,
                cfg.State == ProcessorState.NotSignedIn ? LogLevel.Warning : LogLevel.Error);
            FlushStatus(force: true);
            return RecheckEvery;
        }

        var now = Now;
        if (_nudged)
        {
            _nudged = false;
            _nextSweepAt = DateTimeOffset.MinValue;
        }
        if (now >= _nextSweepAt) Sweep(now, poll);
        var moreDays = _folderOk && ReadDays();

        // Start what may go; uploads that finish at once make room for more.
        for (var i = 0; i < 50 && _folderOk; i++)
        {
            var started = Dispatch(ct);
            var finished = Collect();
            if (!started && !finished) break;
        }

        Summarize();
        FlushStatus(force: true);
        return NextWake(poll, moreDays);
    }

    /// <summary>At shutdown: lets uploads in flight finish (briefly) and
    /// records the ones that went through.</summary>
    public async Task DrainAsync(TimeSpan timeout)
    {
        if (_inFlight.Count > 0)
        {
            await Task.WhenAny(Task.WhenAll(_inFlight.Select(x => x.Task)), Task.Delay(timeout)).ConfigureAwait(false);
        }
        Collect();
    }

    /// <summary>Marks the status stopped (service shutting down).</summary>
    public void Stopped()
    {
        _status.Running = false;
        _status.Uploading = 0;
        SetState(ProcessorState.Stopped, "The service is stopped.");
        _status.NextTryAt = null;
        FlushStatus(force: true);
    }

    // ── Sweep and business days ──

    private void Sweep(DateTimeOffset now, TimeSpan poll)
    {
        List<FileSnapshot> pending;
        try
        {
            var listed = _folder.List(_watchFolder);
            if (_inbox is not null)
            {
                // An inbox copy of a file already dealt with (it could not be
                // deleted then): tidy it away.
                foreach (var f in listed.Where(f => _done.ContainsKey(f.Name))) Finished(f.Name);
            }
            pending = listed
                .Where(f => FileNames.Sendable(f.Name) && !_done.ContainsKey(f.Name))
                .ToList();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException
                                       or System.Security.SecurityException or ArgumentException)
        {
            FolderDown(Faults.Describe(ex));
            _nextSweepAt = now + poll;
            return;
        }
        if (!_folderOk || _status.State == ProcessorState.FolderUnavailable)
        {
            _folderOk = true;
            ClearProblem("The register can be read again.");
        }
        _schedule.Observe(pending, now);
        var backlog = _schedule.Files.Count(f => f.Stage is FileStage.Ready or FileStage.Retrying) > BacklogThreshold;
        _nextSweepAt = now + (backlog ? Max(poll, BacklogSweepEvery) : poll);
    }

    private void FolderDown(string error)
    {
        _folderOk = false;
        if (_inbox is not null)
        {
            Problem(ProcessorState.FolderUnavailable, $"Cannot read this computer's temp folder: {error}", LogLevel.Error);
            return;
        }
        // A mapped drive letter (Z:) is the signed-in person's; the service never sees it.
        var hint = MissingDrive(_watchFolder)
            ? " The service does not see mapped drive letters: choose the address again in DineroBook Manager, which saves its network path."
            : "";
        Problem(ProcessorState.FolderUnavailable,
            OutboxCollector.CannotRead + $": {error}" + hint, LogLevel.Error);
    }

    /// <summary>Reads business days that are still needed. True when more
    /// are waiting than one pass reads.</summary>
    private bool ReadDays()
    {
        var batch = _schedule.NeedDay(DayReadsPerCycle);
        foreach (var f in batch)
        {
            var complete = f.Stage != FileStage.Settling;
            try
            {
                _schedule.SetDay(f.Name, _folder.ReadDay(f.Snapshot, complete), final: complete);
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                _schedule.Gone(f.Name);
            }
            catch (FolderTimeoutException ex)
            {
                // The share stopped answering: no more reads until a listing works.
                _schedule.DayUnreadable(f.Name, Faults.Describe(ex));
                FolderDown(Faults.Describe(ex));
                return false;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // Locked for a moment, or not readable: tried again next pass.
                _schedule.DayUnreadable(f.Name, Faults.Describe(ex));
            }
        }
        return batch.Count >= DayReadsPerCycle;
    }

    // ── Sending ──

    private bool Dispatch(CancellationToken ct)
    {
        var now = Now;
        if (_pausedUntil > now || _uploader is null) return false;
        var limit = Down ? 1 : _maxInFlight;
        var slots = limit - _inFlight.Count;
        if (slots <= 0) return false;

        var started = false;
        foreach (var f in _schedule.NextToStart(now, slots, probe: Down))
        {
            if (f.Name.Length > ServerContract.MaxFilenameLength)
            {
                Skip(f.Name, "name_too_long",
                    $"the name is longer than the {ServerContract.MaxFilenameLength} characters the server takes");
                started = true;
                continue;
            }
            if (f.Snapshot.Length > ServerContract.MaxFileBytes)
            {
                Skip(f.Name, "too_large", $"{f.Snapshot.Length:N0} bytes; the server takes up to {ServerContract.MaxFileBytes:N0}");
                started = true;
                continue;
            }
            if (_pacer.WaitBeforeNext(now) > TimeSpan.Zero) break;
            _pacer.Record(now);
            _schedule.Started(f);
            var task = SendAsync(f.Snapshot, f.Day, _uploader, ct);
            _inFlight.Add(new InFlight(f, f.Day, _generation, _round, task));
            _ = task.ContinueWith(_ => Signal(), CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
            started = true;
        }
        return started;
    }

    /// <summary>Reads one file and sends it. Touches no engine state.</summary>
    private async Task<Attempt> SendAsync(FileSnapshot file, BusinessDay day, IAgentUploader uploader, CancellationToken ct)
    {
        try
        {
            byte[]? content;
            try
            {
                content = await _folder.ReadAsync(file, ct).ConfigureAwait(false);
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                return new Attempt(AttemptKind.Gone);
            }
            catch (IOException ex) when (IsSharingViolation(ex))
            {
                return new Attempt(AttemptKind.NotReady);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                return new Attempt(AttemptKind.ReadFailed, Error: "cannot read the file: " + Faults.Describe(ex));
            }
            if (content is null) return new Attempt(AttemptKind.NotReady);

            // The bytes about to go decide the day, not an earlier look
            // (only when files go in business-day order).
            if (_schedule.InOrder)
            {
                var actual = BusinessDateReader.Read(content, complete: true);
                if (actual != day) return new Attempt(AttemptKind.DayChanged, Day: actual);
            }

            var result = await uploader.UploadAsync(file.Name, content, ct).ConfigureAwait(false);
            return new Attempt(AttemptKind.Uploaded, result);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            return new Attempt(AttemptKind.Cancelled);
        }
        catch (Exception ex)
        {
            return new Attempt(AttemptKind.Uploaded, UploadAnswers.FromException(ex));
        }
    }

    /// <summary>Takes in every upload that has finished. True when any did.</summary>
    private bool Collect()
    {
        var done = _inFlight.Where(x => x.Task.IsCompleted).ToList();
        foreach (var x in done)
        {
            _inFlight.Remove(x);
            var attempt = x.Task.IsCompletedSuccessfully
                ? x.Task.Result
                : new Attempt(AttemptKind.Uploaded, UploadAnswers.FromException(x.Task.Exception?.GetBaseException() ?? new IOException("upload failed")));
            Apply(x, attempt);
        }
        return done.Count > 0;
    }

    private void Apply(InFlight x, Attempt attempt)
    {
        var name = x.File.Name;
        switch (attempt.Kind)
        {
            case AttemptKind.Gone:
                _log.LogInformation("{File} was removed from the folder before it could be sent.", name);
                _schedule.Gone(name);
                return;
            case AttemptKind.NotReady:
                _schedule.Unsettle(name);
                return;
            case AttemptKind.Cancelled:
                _schedule.Requeue(name);
                return;
            case AttemptKind.DayChanged:
                _log.LogInformation("{File}: business day is {Day}, not {Expected}; it waits for its own day.", name, attempt.Day, x.Day);
                _schedule.SetDay(name, attempt.Day, final: true);
                _schedule.Requeue(name);
                return;
            case AttemptKind.ReadFailed:
                Failed(name, attempt.Error, "", round: null);
                return;
        }

        var result = attempt.Result!;
        // A refusal for a key or server that has since been replaced
        // says nothing about the new one.
        var current = x.Generation == _generation;
        switch (result.Verdict)
        {
            case UploadVerdict.Accepted:
                Accepted(name, x.Day, result.Accepted!);
                break;
            case UploadVerdict.RejectedForGood:
                Skip(name, "rejected", result.DetailWithCode);
                WentThrough();
                break;
            case UploadVerdict.KeyRejected:
                _schedule.Requeue(name);
                if (current)
                {
                    Pause(RetryPolicy.BlockedPause, ProcessorState.KeyRejected,
                        "DineroBook refused the agent key. Open DineroBook Manager and choose Connect again.", code: result.Code);
                }
                break;
            case UploadVerdict.StoreClosed:
                _schedule.Requeue(name);
                if (current)
                {
                    Pause(RetryPolicy.BlockedPause, ProcessorState.StoreClosed,
                        "DineroBook is not taking uploads for this store: " + result.Detail, code: result.Code);
                }
                break;
            case UploadVerdict.ContractMismatch:
                _schedule.Requeue(name);
                if (current)
                {
                    Pause(RetryPolicy.BlockedPause, ProcessorState.UpdateNeeded,
                        "DineroBook refused the upload format; this DineroBook Processor needs an update. " + result.Detail, code: result.Code);
                }
                break;
            case UploadVerdict.RateLimited:
                _schedule.Requeue(name);
                if (current)
                {
                    Pause(RetryPolicy.RateLimitedPause, ProcessorState.RetryLater,
                        "DineroBook asked us to slow down (too many uploads). Carrying on in a minute.", LogLevel.Warning, result.Code);
                }
                break;
            default:
                // 5xx (two uploads colliding on the server end up here too),
                // network, odd answers: this file waits, the others go on.
                Failed(name, result.Detail, result.Code, x.Round);
                break;
        }
    }

    private void Accepted(string name, BusinessDay day, AcceptedFile answer)
    {
        var at = Clock;
        var again = _sent!.Contains(name);
        try
        {
            if (!again) _sent.Add(name, at, answer.Outcome);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Still remembered for this run; after a restart it would only
            // count as new.
            if (SayNow("sent list")) _log.LogError("Could not write {Ledger}: {Error}", _paths.SentLedger, Faults.Describe(ex));
        }
        _schedule.Done(name);
        WentThrough();
        _done[name] = _cfg is { Settings.DeleteFromInbox: false };
        Finished(name);

        var today = Today(at);
        if (today != _today)
        {
            _today = today;
            _todayCount = 0;
        }
        if (!again) _todayCount++;
        _sentSinceProgress++;
        _status.TodayCount = _todayCount;
        _status.TodayDate = _today.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
        _status.SentTotal = _sent!.Count;
        _status.LastUploadAt = at;
        _status.LastUploadFile = name;
        _status.LastUploadResult = answer.Outcome;
        if (_lastLoggedProblem is not null && _pausedUntil <= Now)
        {
            _log.LogInformation("Uploads are going through again.");
            _lastLoggedProblem = null;
        }

        switch (answer.Outcome)
        {
            case "duplicate" when again:
                break; // it has it, as expected: no line for every file at every start
            case "duplicate":
                _log.LogInformation("{File}: already on the server (duplicate).", name);
                break;
            case "parse_error":
                _log.LogWarning("{File}: sent; the server could not read it (parse_error: {Error}).", name, answer.ParseError);
                break;
            default:
                // A BOInBox file has no business day.
                var on = answer.BusinessDate ?? (day.Kind == DayKind.Dated ? day.ToString() : "");
                _log.LogInformation("{File}: staged{Day}.", name, on.Length > 0 ? $" (business day {on})" : "");
                break;
        }
        LogProgress();
    }

    private void Skip(string name, string outcome, string why)
    {
        var again = _skipped!.Contains(name);
        try
        {
            if (!again) _skipped.Add(name, Clock, outcome + ": " + why);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            if (SayNow("skipped list")) _log.LogError("Could not write {Ledger}: {Error}", _paths.SkippedLedger, Faults.Describe(ex));
        }
        _schedule.Done(name);
        // Always kept: with the original deleted too, this copy is the only one left.
        _done[name] = true;
        Finished(name);
        _status.SkippedTotal = _skipped!.Count;
        _log.LogWarning("{File}: not sent, and not tried again until the service starts next ({Why}).", name, why);
    }

    /// <summary>The file is done with; the service deletes its inbox copy
    /// (or keeps it in the archive when "Delete files from the temp folder"
    /// is unticked). A refused file is always kept in the archive.
    /// A failure there is only logged and tried again at the next look: the
    /// file is done with and does not go again.</summary>
    private void Finished(string name)
    {
        if (_onFinished is null) return;
        try
        {
            _onFinished(name, !_done[name]);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            if (SayNow("inbox|" + name)) _log.LogWarning("Could not delete the inbox copy of {File}: {Error}", name, Faults.Describe(ex));
        }
    }

    /// <summary>A try that did not work (5xx, network, odd answer, a read
    /// error). That file is retried on the ladder; files of its own day go
    /// on, later days wait for it.</summary>
    /// <param name="round">Which uploads it was on its way with; null when
    /// it never got as far as DineroBook.</param>
    private void Failed(string name, string detail, string code, int? round)
    {
        var now = Now;
        var file = _schedule.Get(name);
        var tries = (file?.Failures ?? 0) + 1;
        var stuck = tries >= RetryPolicy.StuckAfter;
        var wait = RetryPolicy.AfterFailures(tries);
        var shown = Faults.WithCode(detail, code);
        var message = (stuck ? $"Stuck on {name} ({tries} tries): " : $"Could not send {name}: ")
                      + shown + $" Trying it again in {Describe(wait)}; "
                      + (_schedule.InOrder ? "files of later business days wait for it." : "the other files go on.");
        if (round is not null && file is { OthersWentThrough: false })
        {
            _failing.Add(name);
            _trouble = message;
        }
        _schedule.Failed(name, shown, now + wait);
        // Written when it starts, when the reason changes, when the file
        // counts as stuck, and now and then; the request number in the code
        // is new each time and changes nothing. While everything fails, the
        // reason is written once, not once per file.
        var say = SayNow((_failing.Count > OutageStreak ? "" : name) + "|" + detail);
        if (stuck) say |= SayNow("stuck|" + name);
        Problem(ProcessorState.RetryLater, message, stuck ? LogLevel.Error : LogLevel.Warning, log: say);
        if (Down && round == _round)
        {
            // One upload at a time, spaced on the ladder, until one works.
            _round++;
            _outageStep++;
            PauseFor(RetryPolicy.AfterFailures(_outageStep), outage: true);
        }
    }

    /// <summary>DineroBook answered about a file: it is there.</summary>
    private void WentThrough()
    {
        _schedule.WentThrough(Now, afterOutage: Down);
        EndOutage();
    }

    private void EndOutage()
    {
        _failing.Clear();
        _outageStep = 0;
        _trouble = "";
        if (!_pausedByOutage) return;
        _pausedByOutage = false;
        _pausedUntil = DateTimeOffset.MinValue;
        _status.NextTryAt = null;
    }

    private void PauseFor(TimeSpan pause, bool outage)
    {
        _pausedByOutage = outage;
        _pausedUntil = Now + pause;
        _status.NextTryAt = Clock + pause;
    }

    // ── State, status, logging ──

    /// <summary>Whether to write this now: not when the same thing was
    /// written a short while ago.</summary>
    private bool SayNow(string what)
    {
        var now = Now;
        if (_said.TryGetValue(what, out var at) && now - at < RepeatProblemLogEvery) return false;
        foreach (var old in _said.Where(kv => now - kv.Value >= RepeatProblemLogEvery).Select(kv => kv.Key).ToList())
        {
            _said.Remove(old);
        }
        _said[what] = now;
        return true;
    }

    private bool OpenLedgers()
    {
        if (_sent is not null && _skipped is not null) return true;
        try
        {
            Directory.CreateDirectory(_paths.State);
            var zone = _time.LocalTimeZone;
            _sent = FileLedger.Open(_paths.SentLedger, zone);
            _skipped = FileLedger.Open(_paths.SkippedLedger, zone);
            _today = Today(Clock);
            _todayCount = _sent.CountOn(_today);
            _status.TodayCount = _todayCount;
            _status.TodayDate = _today.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            _status.SentTotal = _sent.Count;
            _status.SkippedTotal = _skipped.Count;
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _sent = null;
            _skipped = null;
            Problem(ProcessorState.SettingsInvalid,
                $"Cannot use the data folder {_paths.State}: {Faults.Describe(ex)} Open DineroBook Manager and choose Install / Update.",
                LogLevel.Error);
            return false;
        }
    }

    private void Apply(EngineConfig cfg)
    {
        var keyChanged = _cfg is null || _cfg.AgentKey != cfg.AgentKey || _cfg.ApiBase != cfg.ApiBase;
        var folderChanged = !string.Equals(_cfg?.Settings.WatchFolder, cfg.Settings.WatchFolder,
            StringComparison.OrdinalIgnoreCase);
        _cfg = cfg;
        _watchFolder = _inbox ?? cfg.Settings.WatchFolder;
        _status.ApiUrl = cfg.ApiBase?.ToString().TrimEnd('/') ?? cfg.Settings.ApiUrl;
        _status.StoreName = cfg.Settings.StoreName;
        if (cfg.State == ProcessorState.Off)
        {
            // Off by its switch, or switched on and set up wrong.
            _log.Log(cfg.Settings.ReadBoInBox ? LogLevel.Warning : LogLevel.Information, "{Problem}", cfg.Problem);
        }
        else
        {
            _log.LogInformation("Settings: read at {Place}; delete there {DeleteThere}; send {Send} to {Api}; delete temp copies {DeleteTemp}; key {Key}.",
                PlaceNames.At(cfg.Settings.WatchFolder), OnOff(cfg.Settings.DeleteFromOutbox), OnOff(cfg.Settings.SendToDineroBook), _status.ApiUrl,
                OnOff(cfg.Settings.DeleteFromInbox), cfg.AgentKey is null ? "missing" : "saved");
        }
        if (cfg.Problem.Length > 0 && cfg.CanRun) _log.LogWarning("{Problem}", cfg.Problem);
        if (keyChanged)
        {
            _generation++;
            _uploader = cfg.CanRun ? _uploaderFor(cfg.ApiBase!, cfg.AgentKey!) : null;
            // A new key (or server) means someone acted: try at once.
            _pausedUntil = DateTimeOffset.MinValue;
            _status.NextTryAt = null;
            EndOutage();
            // With Send off the engine only collects, and says so itself.
            if (cfg.CanRun && cfg.Settings.SendToDineroBook)
            {
                _log.LogInformation("Sending every file to {Api} for {Store}, as many at once as DineroBook's rate limit allows. Files that went before this start go once more, after the new ones.",
                    _status.ApiUrl,
                    cfg.Settings.StoreName.Length > 0 ? cfg.Settings.StoreName : "this store");
                ClearProblem("Ready to send.");
            }
        }
        if (folderChanged && _inFlight.Count == 0 && _inbox is null)
        {
            _schedule.Reset();
            _nextSweepAt = DateTimeOffset.MinValue;
        }
    }

    private static string OnOff(bool on) => on ? "on" : "off";

    private void Pause(TimeSpan pause, string state, string message, LogLevel level = LogLevel.Error, string code = "")
    {
        PauseFor(pause, outage: false);
        Problem(state, message, level, code);
    }

    /// <param name="code">Shown in brackets behind the message. Apart from
    /// it, because the same problem comes with a new request number each time
    /// and is still the same problem.</param>
    private void Problem(string state, string message, LogLevel level, string code = "", bool log = true)
    {
        var now = Now;
        var shown = Faults.WithCode(message, code);
        SetState(state, shown);
        _status.LastError = shown;
        _status.LastErrorAt = Clock;
        if (!log) return;
        // Log a problem when it starts or changes, then only now and then:
        // a key refused for a week must not write a week of identical lines
        // into the Event Log.
        if (_lastLoggedProblem is { } last && last.State == state && last.Message == message
            && now - last.At < RepeatProblemLogEvery)
        {
            return;
        }
        _lastLoggedProblem = (state, message, now);
        _log.Log(level, "{Message}", shown);
    }

    private void ClearProblem(string message)
    {
        _lastLoggedProblem = null;
        _status.NextTryAt = null;
        SetState(ProcessorState.Idle, message);
    }

    /// <summary>"Send to DineroBook" is off (owner, 2026-11-20): files are only
    /// collected in the temp folder, to be taken away by hand. Nothing goes to
    /// the server; an upload already on its way finishes.</summary>
    private void CollectOnly()
    {
        if (!_collectingOnly)
        {
            _collectingOnly = true;
            _log.LogInformation("Sending to DineroBook is off: files are only collected in the temp folder.");
        }
        var collected = 0;
        if (_inbox is not null)
        {
            try
            {
                collected = _folder.List(_inbox).Count;
                if (!_folderOk)
                {
                    _folderOk = true;
                    ClearProblem("");
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
            {
                FolderDown(Faults.Describe(ex));
                return;
            }
        }
        var source = _source?.Invoke() ?? default;
        _status.MissedTotal = source.Missed;
        _status.Uploading = _inFlight.Count;
        _status.Waiting = collected;
        _status.WaitingOn = "";
        _status.NextTryAt = null;
        var off = $"Sending to DineroBook is off: {collected:N0} file(s) collected in the temp folder.";
        if (string.IsNullOrEmpty(source.Problem)) SetState(ProcessorState.CollectOnly, off);
        else SourceDown(source.Problem, " " + off);
    }

    /// <summary>The status after a pass (a pause keeps its own message).</summary>
    private void Summarize()
    {
        var now = Now;
        _status.Uploading = _inFlight.Count;
        _status.Waiting = _schedule.Files.Count(f => f.Snapshot.Length != 0);
        var held = _schedule.HeldBy(now);
        _status.WaitingOn = held is { } h
            ? $"{h.File.Name}" + (h.File.Day.Kind == DayKind.Dated ? $" (business day {h.File.Day})" : "") + $": {h.Why}"
            : "";

        var source = _source?.Invoke() ?? default;
        _status.MissedTotal = source.Missed;
        if (_pausedUntil > now || !_folderOk) return;
        if (!string.IsNullOrEmpty(source.Problem))
        {
            // Passport's folder cannot be read (or a delete failed): say so,
            // and keep sending what is already in the inbox.
            SourceDown(source.Problem, _status.Waiting > 0 ? $" {_status.Waiting:N0} file(s) already copied are still being sent." : "");
            return;
        }
        if (_trouble.Length > 0 && _schedule.Files.Any(f => f.Failures > 0))
        {
            SetState(ProcessorState.RetryLater, _trouble);
            return;
        }
        var stuck = _schedule.Files.Where(f => f.Failures >= RetryPolicy.StuckAfter).OrderBy(f => f.FirstSeen).ToList();
        if (stuck.Count > 0)
        {
            SetState(ProcessorState.FileStuck,
                (stuck.Count == 1 ? "1 file cannot be sent" : $"{stuck.Count:N0} files cannot be sent")
                + $"; the others go on. {stuck[0].Name}, tried {stuck[0].Failures:N0} times: {stuck[0].LastError}");
            return;
        }
        var heldNote = _status.WaitingOn.Length > 0 ? $" Later business days wait on {_status.WaitingOn}." : "";
        if (_inFlight.Count > 0 || _schedule.Files.Any(f => f.Stage == FileStage.Ready))
        {
            _status.NextTryAt = null;
            SetState(ProcessorState.Sending, $"Sending {_status.Waiting:N0} {(_status.Waiting == 1 ? "file" : "files")} now." + heldNote);
        }
        else if (_status.Waiting > 0)
        {
            SetState(ProcessorState.Waiting, $"{_status.Waiting:N0} {(_status.Waiting == 1 ? "file is" : "files are")} waiting." + heldNote);
        }
        else
        {
            _status.NextTryAt = null;
            SetState(ProcessorState.Idle, source.Opening ? "Opening the register…" : "Up to date.");
        }
    }

    /// <summary>Passport's folder cannot be read, or a file not copied or
    /// deleted there.</summary>
    private void SourceDown(string problem, string also)
    {
        if (_status.LastError != problem) _status.LastErrorAt = Clock;
        _status.LastError = problem;
        SetState(ProcessorState.FolderUnavailable, problem + also);
    }

    private TimeSpan NextWake(TimeSpan poll, bool moreDays)
    {
        if (moreDays) return TimeSpan.Zero;
        var now = Now;
        var wake = RecheckEvery;
        void Consider(TimeSpan t)
        {
            if (t < wake) wake = t < TimeSpan.Zero ? TimeSpan.Zero : t;
        }
        Consider(_nextSweepAt - now);
        if (_pausedUntil > now)
        {
            Consider(_pausedUntil - now);
        }
        else
        {
            var limit = Down ? 1 : _maxInFlight;
            // With no room for another, an upload that finishes wakes us.
            if (_inFlight.Count < limit)
            {
                if (_schedule.NextToStart(now, 1).Count > 0) Consider(_pacer.WaitBeforeNext(now));
                if (_schedule.NextRetryAfter(now) is { } r) Consider(r - now);
            }
        }
        return wake;
    }

    private void SetState(string state, string message)
    {
        _status.State = state;
        _status.Message = message;
    }

    private void LogProgress()
    {
        var now = Now;
        if (now - _lastProgressLog < ProgressEvery) return;
        if (_lastProgressLog != default && _sentSinceProgress > 1)
        {
            _log.LogInformation("Sent {Count} file(s) in the last {Minutes:N0} minute(s); {Waiting:N0} waiting.",
                _sentSinceProgress, (now - _lastProgressLog).TotalMinutes, _schedule.Count);
        }
        _lastProgressLog = now;
        _sentSinceProgress = 0;
    }

    private void FlushStatus(bool force)
    {
        var now = Now;
        if (!force && now - _lastStatusWrite < StatusEvery) return;
        _lastStatusWrite = now;
        _status.UpdatedAt = Clock;
        try
        {
            _writeStatus(_status);
            _statusWriteFailed = false;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            if (!_statusWriteFailed) _log.LogWarning("Could not write {Status}: {Error}", _paths.Status, Faults.Describe(ex));
            _statusWriteFailed = true;
        }
    }

    /// <summary>A path on a drive letter this process has no such drive for.</summary>
    internal static bool MissingDrive(string path)
    {
        if (path.Length < 2 || path[1] != ':' || !char.IsAsciiLetter(path[0])) return false;
        try
        {
            return !Directory.Exists(path[..2] + @"\");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    /// <summary>ERROR_SHARING_VIOLATION (32) or ERROR_LOCK_VIOLATION (33).</summary>
    internal static bool IsSharingViolation(IOException ex) => (ex.HResult & 0xFFFF) is 32 or 33;

    private DateOnly Today(DateTimeOffset at) =>
        DateOnly.FromDateTime(TimeZoneInfo.ConvertTime(at, _time.LocalTimeZone).DateTime);

    private static TimeSpan Max(TimeSpan a, TimeSpan b) => a > b ? a : b;

    private static string Describe(TimeSpan t) =>
        t.TotalMinutes >= 1 ? $"{t.TotalMinutes:N0} minute(s)" : $"{t.TotalSeconds:N0} second(s)";
}
