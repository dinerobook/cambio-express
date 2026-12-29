using System.Collections.Concurrent;
using Microsoft.Extensions.Logging;

namespace DineroBook.Processor;

/// <summary>
/// Copies each file Passport writes to its BOOutbox share into this
/// computer's own inbox (<see cref="DataPaths.Inbox"/>) the moment the file
/// is complete; <see cref="ProcessorEngine"/> sends from the inbox.
/// <para>
/// Why a copy first: Modisoft's service, which many stores run beside
/// DineroBook, copies every file to its own temp folder and deletes it from
/// BOOutbox at once. A file read only when it is time to send it may be gone
/// by then. The owner's LdPosService copies at once and runs beside Modisoft
/// at 50+ stores (owner, 2026-11-20); this does the same.
/// </para>
/// <list type="bullet">
/// <item>A file is noticed by the watcher (<see cref="IOutboxWatcher"/>) the
/// moment it appears, and by a listing of the folder every poll in case the
/// watcher missed it or died.</item>
/// <item>It is copied once nobody is writing it: opened for reading while
/// refusing other writers (Passport still writing it means "not yet", tried
/// again every <see cref="RetryBusyEvery"/>). Other programs may still read
/// it and delete it while it is open. In BOInBox a program that is writing is
/// not refused: that is another back office's file for the register.
/// The copy is taken at once and kept when the file is still the same a
/// second later (or the register has taken it by then).</item>
/// <item>The copy is written beside the inbox and moved in whole, then the
/// name goes in that day's <c>state\collected\YYYY-MM-DD.txt</c>
/// (<see cref="DailyLedger"/>). A file that stays in BOOutbox is copied once
/// a run.</item>
/// <item>Every start takes every file in the folder once more (owner,
/// 2026-12-28): the server alone keeps a file from counting twice. The ones
/// the ledger knows stand in a line of their own, are taken after the new
/// ones, and only <see cref="RepeatsAhead"/> wait in the inbox at a time.</item>
/// <item>The watcher is checked on every pass and made again, at most every
/// <see cref="WatcherRetryEvery"/> (30 s), when it failed, when the share
/// came back after being unreachable (a watcher on a dropped share is dead
/// even when it says nothing), or when a listing finds a file it should
/// have reported. Store PCs are often on Wi-Fi: the network drops.</item>
/// <item>Only with "Delete files from the register" on
/// (<see cref="ProcessorSettings.DeleteFromOutbox"/>) is the original deleted,
/// after the copy is safe, the switch being asked before each one. A delete that fails is reported, never fatal.</item>
/// <item>Every call to the share has a time limit (a dead share does not
/// fail, it waits).</item>
/// </list>
/// All of it runs on the thread that calls <see cref="RunOnce"/>.
/// </summary>
public sealed class OutboxCollector : IDisposable
{
    public static readonly TimeSpan RetryBusyEvery = TimeSpan.FromMilliseconds(250);
    /// <summary>A file still being written (or still empty) after this long
    /// is left to the next listing instead of being tried 4 times a second.</summary>
    public static readonly TimeSpan BusyGiveUpAfter = TimeSpan.FromMinutes(2);
    public static readonly TimeSpan CopyTimeout = TimeSpan.FromSeconds(30);
    public static readonly TimeSpan DeleteTimeout = TimeSpan.FromSeconds(15);
    /// <summary>A watcher is made again at most this often (owner: retry
    /// every 30 seconds).</summary>
    public static readonly TimeSpan WatcherRetryEvery = TimeSpan.FromSeconds(30);
    /// <summary>A file a listing found that the watcher still has not
    /// reported this long after (by this computer's clock, never the file's
    /// time: Passport's clock may be off) means the watcher died without a
    /// word.</summary>
    public static readonly TimeSpan WatcherGrace = TimeSpan.FromSeconds(2);
    public static readonly TimeSpan RecheckEvery = TimeSpan.FromSeconds(10);
    /// <summary>With thousands of files waiting, a pass stops after this long
    /// so that what the watcher sees meanwhile is copied before the rest
    /// (another program may be about to take it).</summary>
    public static readonly TimeSpan PassLimit = TimeSpan.FromSeconds(1.5);
    /// <summary>How long a copied BOInBox file must have stayed the same.</summary>
    public static readonly TimeSpan StillFor = TimeSpan.FromSeconds(1);
    private static readonly TimeSpan RetryDownEvery = TimeSpan.FromSeconds(5);
    private static readonly TimeSpan RepeatProblemLogEvery = TimeSpan.FromMinutes(30);
    /// <summary>Files that go once more are copied only while fewer than this
    /// many wait in the inbox. The sender takes about 7 in 5 seconds; a start
    /// must not copy 87,000 files at once onto a store's old disk.</summary>
    public const int RepeatsAhead = 200;
    /// <summary>With this many files failing at once (a full disk), the rest
    /// are not named one by one.</summary>
    public const int FailingFilesNamed = 20;

    private readonly DataPaths _paths;
    private readonly IConfigSource _config;
    private readonly IPassportFolder _folder;
    private readonly Func<string, IOutboxWatcher?>? _watcherFor;
    private readonly TimeProvider _time;
    private readonly SteadyTime _steady;
    private readonly bool _othersMayWrite;
    private readonly ILogger _log;
    private readonly Action? _onCopied;
    private readonly TimeSpan _copyTimeout;

    private readonly Dictionary<string, Candidate> _candidates = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>Every file ever copied: which ones are not new.</summary>
    private DailyLedger? _collected;
    /// <summary>The files copied since this start, and whether they had been
    /// copied in an earlier run too: none goes twice in a run. The sender asks
    /// it from its own thread (<see cref="GoesAgain"/>).</summary>
    private readonly ConcurrentDictionary<string, bool> _taken = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>Files to copy once more, in turn. Apart from the candidates,
    /// which every pass looks through: this can be 87,000 names for hours.</summary>
    private readonly Queue<string> _again = new();
    private readonly HashSet<string> _inAgain = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>"Send to DineroBook" as last seen. Off, files are collected to
    /// be taken away by hand, and none comes back.</summary>
    private bool _sending;
    private IOutboxWatcher? _watcher;
    private string _watching = "";
    private readonly HashSet<string> _watcherSaw = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>Files a listing found that the watcher had not reported, and
    /// when: the watcher has <see cref="WatcherGrace"/> to report them.</summary>
    private readonly Dictionary<string, DateTimeOffset> _unreported = new(StringComparer.OrdinalIgnoreCase);
    /// <summary>The first listing after a watcher starts only shows what was
    /// already there; files in it never count against the watcher.</summary>
    private bool _watcherListed;
    /// <summary>Names in the last listing: a file is new only the first time
    /// a listing shows it (one left for later, busy or hidden, is not).</summary>
    private HashSet<string> _listedBefore = new(StringComparer.OrdinalIgnoreCase);
    private DateTimeOffset _nextWatcherTry = DateTimeOffset.MinValue;
    private DateTimeOffset _nextScanAt = DateTimeOffset.MinValue;
    /// <summary>How the problem starts when the folder cannot be listed.</summary>
    internal const string CannotRead = "Cannot read the register";

    private string _source = "";
    /// <summary>Problems in the log since things last worked, and when: the
    /// same one is written again only now and then, whichever file it is met
    /// on (a share that is down fails for every waiting file).</summary>
    private readonly Dictionary<string, DateTimeOffset> _logged = new();
    private (string Message, DateTimeOffset At)? _lastWatchProblem;
    /// <summary>What listing the folder said in this pass (null: not asked).</summary>
    private bool? _folderAnswers;
    private bool _askedAgain;
    /// <summary>Files given up on as busy, said once each.</summary>
    private readonly HashSet<string> _toldBusy = new(StringComparer.OrdinalIgnoreCase);

    private sealed class Candidate(DateTimeOffset firstSeen, bool again)
    {
        /// <summary>Copied in an earlier run: it goes once more.</summary>
        public bool Again { get; } = again;
        public DateTimeOffset FirstSeen { get; } = firstSeen;
        public DateTimeOffset NextTry { get; set; } = firstSeen;
        /// <summary>Why it cannot be copied ("" while nothing failed).</summary>
        public string Error { get; set; } = "";
        public DateTimeOffset LoggedAt { get; set; }
        /// <summary>How the file was when the copy waiting beside the inbox
        /// was taken (BOInBox).</summary>
        public Look? Copy { get; set; }
    }

    private enum Outcome { Copied, Busy, Settling, Gone, Skip, Failed }

    /// <summary>A file's size and time.</summary>
    private readonly record struct Look(long Length, DateTime WriteUtc);

    /// <param name="watcherFor">Makes the watcher for a folder (null: never
    /// watch, only list — tests).</param>
    /// <param name="onCopied">Called after each file lands in the inbox, so
    /// the sender looks at once.</param>
    /// <param name="othersMayWrite">BOInBox: never in the way of a program that
    /// writes there (see above).</param>
    public OutboxCollector(
        DataPaths paths,
        IConfigSource config,
        IPassportFolder folder,
        TimeProvider time,
        ILogger log,
        Func<string, IOutboxWatcher?>? watcherFor = null,
        Action? onCopied = null,
        TimeSpan? copyTimeout = null,
        bool othersMayWrite = false)
    {
        _paths = paths;
        _config = config;
        _folder = folder;
        _time = time;
        _steady = new SteadyTime(time);
        _othersMayWrite = othersMayWrite;
        _log = log;
        _watcherFor = watcherFor;
        _onCopied = onCopied;
        _copyTimeout = copyTimeout ?? CopyTimeout;
    }

    /// <summary>What is wrong with reaching Passport's folder right now
    /// ("" when nothing is): shown on the Manager's status page.</summary>
    public string Problem { get; private set; } = "";

    /// <summary>The folder has not answered yet since collecting started: a
    /// share that is down can take a minute to say so.</summary>
    public bool Opening { get; private set; }

    /// <summary>Files seen in the folder and not yet copied.</summary>
    public int Pending => _candidates.Count + _again.Count;

    public int CopiedCount { get; private set; }
    public int DeletedCount { get; private set; }

    /// <summary>Files that disappeared from the folder before they could be
    /// copied (another program took them first).</summary>
    public int MissedCount { get; private set; }

    /// <summary>Completes when the watcher notices something; the service
    /// waits on it next to the time <see cref="RunOnce"/> returns.</summary>
    public Task Noticed => _watcher?.Noticed ?? Task.Delay(Timeout.Infinite);

    /// <summary>The sender asks: a copy of a file that was copied in an
    /// earlier run too, so every new file goes before it.</summary>
    public bool GoesAgain(string name) => _taken.TryGetValue(name, out var again) && again;

    private DateTimeOffset Now => _steady.Now;

    /// <summary>One pass: take what the watcher saw, list the folder when a
    /// listing is due, copy what is ready. Returns when the next pass is due.</summary>
    public TimeSpan RunOnce()
    {
        var cfg = _config.Current(out _);
        if (!cfg.CanCollect)
        {
            StandDown();
            return cfg.State == ProcessorState.Off
                ? TimeSpan.FromSeconds(cfg.Settings.EffectivePollSeconds)
                : RecheckEvery;
        }
        if (!OpenLedger()) return RecheckEvery;

        var settings = cfg.Settings;
        if (!string.Equals(_source, settings.WatchFolder, StringComparison.OrdinalIgnoreCase))
        {
            _source = settings.WatchFolder;
            Opening = true;
            _candidates.Clear();
            ForgetAgain();
            _listedBefore.Clear();
            _toldBusy.Clear();
            _nextScanAt = DateTimeOffset.MinValue;
            StopWatcher();
        }
        if (!settings.DeletesOriginals && Problem.StartsWith("Could not delete", StringComparison.Ordinal))
        {
            Clear("Files are no longer deleted from the register.");
        }
        if (_sending != settings.SendToDineroBook)
        {
            _sending = settings.SendToDineroBook;
            foreach (var name in _candidates.Where(kv => kv.Value.Again).Select(kv => kv.Key).ToList()) _candidates.Remove(name);
            ForgetAgain();
            // Turned on it is as after a start: every file once more.
            _taken.Clear();
            _nextScanAt = DateTimeOffset.MinValue;
        }
        _folderAnswers = null;
        _askedAgain = false;
        var poll = TimeSpan.FromSeconds(settings.EffectivePollSeconds);
        var now = Now;

        if (_watcher is not null)
        {
            foreach (var name in _watcher.TakeNames())
            {
                _watcherSaw.Add(name);
                _unreported.Remove(name);
                Notice(name, now);
            }
            CheckWatcher(now);
        }
        EnsureWatcher(now);
        if (now >= _nextScanAt)
        {
            Scan(now);
            // Counted from the end: a folder of thousands takes seconds to
            // list, and while they are being copied the watcher says what is new.
            var backlog = _candidates.Count > ProcessorEngine.BacklogThreshold && _watcher is { Alive: true };
            _nextScanAt = Now + (backlog && poll < ProcessorEngine.BacklogSweepEvery ? ProcessorEngine.BacklogSweepEvery : poll);
        }

        NextToGoAgain(now);

        var began = Now;
        foreach (var name in _candidates.Where(kv => kv.Value.NextTry <= now)
                     .OrderBy(kv => kv.Value.Again).ThenByDescending(kv => kv.Value.FirstSeen).Select(kv => kv.Key).ToList())
        {
            if (Now - began >= PassLimit) break;
            // Down: every other file would only wait for its time limit too.
            if (_folderAnswers == false) break;
            Collect(name);
        }

        if (Problem.StartsWith("Could not copy", StringComparison.Ordinal) && _candidates.Values.All(c => c.Error.Length == 0))
        {
            Clear("Files are being copied again.");
        }

        if (_folderAnswers == false)
        {
            var until = _nextScanAt - Now;
            return until < TimeSpan.FromSeconds(1) ? TimeSpan.FromSeconds(1) : until > RetryDownEvery ? RetryDownEvery : until;
        }
        var next = _nextScanAt;
        foreach (var c in _candidates.Values)
        {
            if (c.NextTry < next) next = c.NextTry;
        }
        var wait = next - Now;
        return wait < TimeSpan.Zero ? TimeSpan.Zero : wait > RecheckEvery ? RecheckEvery : wait;
    }

    /// <summary>A name the watcher (or a listing) reported.</summary>
    /// <param name="inbox">What waits in the inbox, when it was just listed.</param>
    private void Notice(string name, DateTimeOffset now, HashSet<string>? inbox = null)
    {
        if (!FileNames.Sendable(name) || name.StartsWith('.')) return;
        if (_candidates.ContainsKey(name) || _inAgain.Contains(name) || _taken.ContainsKey(name)) return;
        if (inbox?.Contains(name) ?? File.Exists(Path.Combine(_paths.Inbox, name)))
        {
            // Its copy from an earlier run still waits to be sent.
            _taken[name] = false;
        }
        else if (!_collected!.Contains(name))
        {
            _candidates[name] = new Candidate(now, again: false);
        }
        else if (_sending)
        {
            _inAgain.Add(name);
            _again.Enqueue(name);
        }
    }

    /// <summary>The next files that go once more, as many as there is room for.</summary>
    private void NextToGoAgain(DateTimeOffset now)
    {
        if (_again.Count == 0) return;
        // An inbox that cannot be read has no room: the new files say what is wrong.
        var room = RepeatsAhead - (Inbox(RepeatsAhead)?.Count ?? RepeatsAhead) - _candidates.Values.Count(c => c.Again);
        for (; room > 0 && _again.TryDequeue(out var name); room--)
        {
            _inAgain.Remove(name);
            _candidates[name] = new Candidate(now, again: true);
        }
    }

    private void ForgetAgain()
    {
        _again.Clear();
        _inAgain.Clear();
    }

    /// <summary>The names waiting in the inbox to be sent, no more than
    /// <paramref name="most"/>; null when it cannot be read.</summary>
    private HashSet<string>? Inbox(int most = int.MaxValue)
    {
        try
        {
            Directory.CreateDirectory(_paths.Inbox);
            return Directory.EnumerateFiles(_paths.Inbox).Take(most).Select(p => Path.GetFileName(p)).ToHashSet(StringComparer.OrdinalIgnoreCase);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private void Scan(DateTimeOffset now)
    {
        IReadOnlyList<FileSnapshot> listing;
        try
        {
            listing = _folder.List(_source);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException
                                       or System.Security.SecurityException or ArgumentException)
        {
            var hint = ProcessorEngine.MissingDrive(_source)
                ? " The service does not see mapped drive letters: choose the folder again in DineroBook Manager, which saves its network path."
                : "";
            FolderDown(ex, hint);
            _folderAnswers = false;
            Opening = false;
            return;
        }
        _folderAnswers = true;
        Opening = false;
        if (Problem.StartsWith(CannotRead, StringComparison.Ordinal))
        {
            Clear("The register can be read again.");
            // A watcher on a share that dropped is dead even when it said
            // nothing: make a new one.
            if (_watcher is not null) StopWatcher();
        }
        var watching = _watcher is { Alive: true };
        var listed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        // Listed once: asking for each of 87,000 names would keep a new file waiting.
        var inbox = Inbox();
        foreach (var f in listing)
        {
            listed.Add(f.Name);
            if (f.Length == 0) continue;
            // New since the last listing, which itself came after this
            // watcher started, and the watcher has not said a word about it.
            if (watching && _watcherListed && !_listedBefore.Contains(f.Name) && !_watcherSaw.Contains(f.Name)
                && !_candidates.ContainsKey(f.Name) && !_taken.ContainsKey(f.Name))
            {
                _unreported.TryAdd(f.Name, now);
            }
            Notice(f.Name, now, inbox);
        }
        _listedBefore = listed;
        if (watching) _watcherListed = true;
    }

    /// <summary>A file a listing found and the watcher has still not reported
    /// after <see cref="WatcherGrace"/>: the watcher has died without a word
    /// (a Passport reboot, a stale share session, Wi-Fi dropping). The file is
    /// already copied; a new watcher is made (at most every
    /// <see cref="WatcherRetryEvery"/>).</summary>
    private void CheckWatcher(DateTimeOffset now)
    {
        var missed = _unreported.FirstOrDefault(kv => now - kv.Value >= WatcherGrace).Key;
        if (missed is null) return;
        _log.LogWarning("The watcher did not report {File}; making a new one.", missed);
        StopWatcher();
    }

    private void Collect(string name)
    {
        var candidate = _candidates[name];
        var source = Path.Combine(_source, name);
        var incoming = Path.Combine(_paths.Incoming, name);
        Outcome outcome;
        string error = "";
        try
        {
            Directory.CreateDirectory(_paths.Incoming);
            var before = candidate.Copy;
            (outcome, candidate.Copy) = PassportFolder.Wait(Task.Run(() => _othersMayWrite
                ? CopyBeside(source, incoming, before)
                : (CopyWhole(source, incoming, FileShare.Read), null)), _copyTimeout, name);
        }
        catch (FileNotFoundException)
        {
            outcome = Outcome.Gone;
        }
        catch (IOException ex) when (Faults.IsFolderGone(ex))
        {
            // The folder, or only this file? Listing it tells.
            if (!_askedAgain)
            {
                _askedAgain = true;
                Scan(Now);
            }
            if (_folderAnswers == false)
            {
                // Copied once the folder is back.
                candidate.NextTry = Now + RetryDownEvery;
                return;
            }
            outcome = Outcome.Failed;
            error = Faults.Describe(ex, _source);
        }
        catch (IOException ex) when (ProcessorEngine.IsSharingViolation(ex))
        {
            outcome = Outcome.Busy;
            error = Faults.Code(ex);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            outcome = Outcome.Failed;
            error = Faults.Describe(ex, _source);
        }

        var now = Now;
        switch (outcome)
        {
            case Outcome.Busy:
            case Outcome.Settling:
                if (now - candidate.FirstSeen >= BusyGiveUpAfter)
                {
                    // Still written to, or still empty: the next listing
                    // picks it up again.
                    _candidates.Remove(name);
                    if (_toldBusy.Add(name))
                    {
                        _log.LogWarning("{Problem}", error.Length > 0
                            ? Faults.WithCode($"{name}: another program has held it open for {BusyGiveUpAfter.TotalMinutes:N0} minutes; it is tried again at every look.", error)
                            : outcome == Outcome.Settling
                            ? $"{name}: still changing after {BusyGiveUpAfter.TotalMinutes:N0} minutes; it is copied once it stays the same."
                            : $"{name}: still empty after {BusyGiveUpAfter.TotalMinutes:N0} minutes; it is copied once it has something in it.");
                    }
                }
                else
                {
                    candidate.NextTry = now + (outcome == Outcome.Settling ? StillFor : RetryBusyEvery);
                }
                return;
            case Outcome.Gone:
                _candidates.Remove(name);
                if (candidate.Again) return; // nothing is missed
                MissedCount++;
                _log.LogWarning("{File} left the register before it could be copied (another program took it first).", name);
                return;
            case Outcome.Skip:
                _candidates.Remove(name);
                return;
            case Outcome.Failed:
                CannotCopy(name, candidate, $"Could not copy {name} from the register: {error} Trying again.");
                return;
        }

        try
        {
            Directory.CreateDirectory(_paths.Inbox);
            // Before the sender can see the copy.
            _taken[name] = candidate.Again;
            File.Move(incoming, Path.Combine(_paths.Inbox, name), overwrite: true);
            if (!candidate.Again) _collected!.Add(name, _time.GetUtcNow(), "copied");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _taken.TryRemove(name, out _);
            CannotCopy(name, candidate, $"Could not copy {name} into this computer's temp folder: {Faults.Describe(ex)} Trying again.");
            return;
        }
        _candidates.Remove(name);
        _toldBusy.Remove(name);
        CopiedCount++;
        _onCopied?.Invoke();
        // Asked now, not once a pass: turned off, not one more goes.
        var settings = _config.Current(out _).Settings;
        if (settings.DeletesOriginals && string.Equals(settings.WatchFolder, _source, StringComparison.OrdinalIgnoreCase))
        {
            DeleteOriginal(name, source);
        }
    }

    /// <summary>A file that cannot be copied: tried again in 5 seconds, shown
    /// on the status page, and logged when it starts, when the reason changes
    /// and now and then.</summary>
    private void CannotCopy(string name, Candidate candidate, string message)
    {
        var now = Now;
        if (candidate.Again)
        {
            // It was copied once: to the back of the line at the next listing.
            // 200 such files would leave no room for the rest.
            _candidates.Remove(name);
            if (_logged.TryGetValue("again", out var at) && now - at < RepeatProblemLogEvery) return;
            _logged["again"] = now;
            _log.LogWarning("{Message}", message);
            return;
        }
        candidate.NextTry = now + TimeSpan.FromSeconds(5);
        candidate.Copy = null;
        Problem = message;
        if (candidate.Error == message && now - candidate.LoggedAt < RepeatProblemLogEvery) return;
        var others = _candidates.Values.Count(c => c != candidate && c.Error.Length > 0);
        candidate.Error = message;
        candidate.LoggedAt = now;
        if (others < FailingFilesNamed) _log.LogError("{Message}", message);
        else if (others == FailingFilesNamed) _log.LogError("{Message}", message + " More files fail too; they are not listed one by one.");
    }

    /// <summary>Copies the source to <paramref name="target"/> once nobody
    /// is writing it. Refusing other writers is the "Passport has finished"
    /// test: while Passport still holds the file for writing, opening it this
    /// way fails with a sharing violation. Readers and deleters (Modisoft)
    /// are not in the way.</summary>
    private static Outcome CopyWhole(string source, string target, FileShare others)
    {
        // Throws Windows' own error: "the file is gone" and "the network is
        // down" are two different things (File.Exists says "no" to both).
        var attributes = File.GetAttributes(source);
        // Hidden / system files are usually half-written temp files.
        if ((attributes & (FileAttributes.Hidden | FileAttributes.System | FileAttributes.Directory)) != 0)
        {
            return Outcome.Skip;
        }
        using var from = new FileStream(source, new FileStreamOptions
        {
            Mode = FileMode.Open,
            Access = FileAccess.Read,
            Share = others | FileShare.Delete,
            Options = FileOptions.SequentialScan,
        });
        var length = from.Length;
        if (length == 0) return Outcome.Busy;
        using (var to = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            from.CopyTo(to);
            to.Flush(flushToDisk: true);
            if (to.Length != length) throw new IOException($"The copy has {to.Length:N0} of {length:N0} bytes.");
        }
        // The order they were written in is the order they are sent in.
        File.SetLastWriteTimeUtc(target, File.GetLastWriteTimeUtc(from.SafeFileHandle));
        return Outcome.Copied;
    }

    /// <summary>A copy that is in nobody's way: taken at once, and good when
    /// the file has not changed since <paramref name="before"/>, the look at
    /// it when the copy was taken.</summary>
    private static (Outcome, Look?) CopyBeside(string source, string target, Look? before)
    {
        Look now;
        try
        {
            // First: it says "the folder is gone" where FileInfo only says
            // "no file". A folder inside (the register keeps its own there)
            // cannot be opened as a file: Windows refuses it with 5.
            if (File.GetAttributes(source).HasFlag(FileAttributes.Directory)) return (Outcome.Skip, null);
            now = LookAt(source);
        }
        catch (FileNotFoundException) when (before is not null)
        {
            // The register has taken it, so it was finished.
            return (Outcome.Copied, null);
        }
        if (now == before) return (Outcome.Copied, null);
        var outcome = CopyWhole(source, target, FileShare.ReadWrite);
        return outcome == Outcome.Copied ? (Outcome.Settling, now) : (outcome, null);
    }

    private static Look LookAt(string path)
    {
        // Asked of the open file: about a path Windows may answer from what it
        // remembers of a share, up to ten seconds old.
        using var file = File.OpenHandle(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        return new Look(RandomAccess.GetLength(file), File.GetLastWriteTimeUtc(file));
    }

    private void DeleteOriginal(string name, string source)
    {
        try
        {
            PassportFolder.Wait(Task.Run(() =>
            {
                // A read-only original refuses to go; that is a "cannot".
                File.Delete(source);
                return true;
            }), DeleteTimeout, name);
            DeletedCount++;
            if (Problem.StartsWith("Could not delete", StringComparison.Ordinal))
            {
                Clear("Files are being deleted from the register again.");
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // The copy is safe and goes to DineroBook either way; only the
            // tidy-up failed. Not tried again: the original stays.
            Report($"Could not delete {name} from the register: {Faults.Describe(ex, _source)} It was copied and will be sent; "
                   + "check that this computer may change files there, or turn off \"Delete files from the register\" in Advanced settings.",
                LogLevel.Warning, "delete " + Faults.Code(ex));
        }
    }

    private void EnsureWatcher(DateTimeOffset now)
    {
        if (_watcherFor is null) return;
        if (_watcher is { Alive: true } && string.Equals(_watching, _source, StringComparison.OrdinalIgnoreCase)) return;
        if (_watcher is not null)
        {
            _log.LogWarning("The watcher stopped; making a new one (the register is listed every poll meanwhile).{Why}",
                _watcher.Failure.Length > 0 ? " " + _watcher.Failure : "");
            StopWatcher();
            // Whatever arrived while it was down is found by a listing now.
            _nextScanAt = DateTimeOffset.MinValue;
        }
        if (now < _nextWatcherTry) return;
        _nextWatcherTry = now + WatcherRetryEvery;
        var why = "";
        try
        {
            _watcher = _watcherFor(_source);
        }
        catch (Exception ex)
        {
            // Never fatal, whatever Windows says: the folder is still listed.
            why = " " + Faults.Describe(ex, _source);
        }
        _watching = _source;
        _watcherSaw.Clear();
        _unreported.Clear();
        _watcherListed = false;
        // List at once: that listing is what was there before this watcher.
        _nextScanAt = DateTimeOffset.MinValue;
        if (_watcher is null)
        {
            var message = $"Could not watch the register just now; listing it every poll and trying the watcher again in {WatcherRetryEvery.TotalSeconds:N0} seconds.{why}";
            if (_lastWatchProblem is { } last && last.Message == message && now - last.At < RepeatProblemLogEvery) return;
            _lastWatchProblem = (message, now);
            _log.LogWarning("{Message}", message);
        }
        else
        {
            _lastWatchProblem = null;
            _log.LogInformation("Watching the register: each file is copied to this computer the moment it is complete.");
        }
    }

    /// <summary>Not collecting now (this folder switched off, no key yet):
    /// nothing watches or complains about the folder meanwhile, and it is
    /// listed afresh when collecting starts again.</summary>
    private void StandDown()
    {
        StopWatcher();
        _source = "";
        Opening = false;
        _nextWatcherTry = DateTimeOffset.MinValue;
        Problem = "";
        _logged.Clear();
        _lastWatchProblem = null;
    }

    private void StopWatcher()
    {
        _watcher?.Dispose();
        _watcher = null;
        _watching = "";
    }

    private bool OpenLedger()
    {
        if (_collected is not null) return true;
        try
        {
            Directory.CreateDirectory(_paths.Inbox);
            _collected = DailyLedger.Open(_paths.CollectedLedgers, _time.LocalTimeZone);
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Report($"Cannot use the data folder {_paths.State}: {Faults.Describe(ex)} Open DineroBook Manager and choose Install / Update.",
                LogLevel.Error, "data folder " + Faults.Code(ex));
            return false;
        }
    }

    private void FolderDown(Exception ex, string hint) =>
        Report(CannotRead + $": {Faults.Describe(ex, _source)}" + hint, LogLevel.Error, "folder " + Faults.Code(ex));

    /// <param name="what">The problem without the file it was met on.</param>
    private void Report(string message, LogLevel level, string what)
    {
        Problem = message;
        var now = Now;
        // Log a problem when it starts or changes, then only now and then.
        if (_logged.TryGetValue(what, out var at) && now - at < RepeatProblemLogEvery) return;
        _logged[what] = now;
        _log.Log(level, "{Message}", message);
    }

    private void Clear(string message)
    {
        Problem = "";
        _logged.Clear();
        _log.LogInformation("{Message}", message);
    }

    public void Dispose() => StopWatcher();
}
