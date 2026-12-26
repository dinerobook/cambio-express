using Velopack;

namespace DineroBook.CheckDesk;

/// <summary>
/// Keeps an installed Check Desk current. It looks when the window
/// opens and every few hours, downloads quietly, and never touches a
/// window in use: the new version goes in the next time Check Desk is
/// started, or when someone restarts it from the Devices page. A copy
/// that was not installed (a developer's build) never updates.
/// </summary>
internal sealed class Updater : IAppUpdates
{
    /// <summary>The release check-desk.yml publishes: always the
    /// current version (README "Releasing").</summary>
    public const string Feed =
        "https://github.com/dinerobook/cambio-express/releases/download/check-desk/";

    /// <summary>Passed to the restarted window, so an update that could
    /// not be put in place is not tried again in a loop.</summary>
    public const string AfterUpdate = "--after-update";

    private static readonly TimeSpan Every = TimeSpan.FromHours(4);

    private readonly UpdateManager _manager;
    private readonly string[] _args;
    private readonly AppLog _log;

    /// <param name="args">What this program was started with; the new
    /// version is started the same way.</param>
    public Updater(string feed, string[] args, AppLog log)
    {
        _manager = new UpdateManager(feed);
        _args = args;
        _log = log;
    }

    /// <summary>Ends the window, as if the cashier closed it.</summary>
    public Action? CloseWindow { get; set; }

    public string Version =>
        _manager.CurrentVersion?.ToString() ?? $"{Application.ProductVersion.Split('+')[0]} (not installed)";

    public string? Waiting =>
        _manager.IsInstalled ? _manager.UpdatePendingRestart?.Version.ToString() : null;

    private string[] Again => [.. _args.Where(a => a != AfterUpdate), AfterUpdate];

    /// <summary>The Devices page's "Restart now": the installer waits for
    /// this program to end, puts the new version in and starts it.</summary>
    public bool Restart()
    {
        if (!_manager.IsInstalled || _manager.UpdatePendingRestart is not { } waiting) return false;
        try
        {
            _log.Write($"update: restarting into {waiting.Version}");
            _manager.WaitExitThenApplyUpdates(waiting, silent: false, restart: true, restartArgs: Again);
        }
        catch (Exception e)
        {
            _log.Write($"update: could not restart: {e.Message}");
            return false;
        }
        CloseWindow?.Invoke();
        return true;
    }

    /// <summary>Put a downloaded version in place and start it. Returns
    /// only when there is none, or it could not be done.</summary>
    public void ApplyWaiting()
    {
        if (!_manager.IsInstalled || _args.Contains(AfterUpdate)) return;
        try
        {
            var waiting = _manager.UpdatePendingRestart;
            if (waiting is null) return;
            _log.Write($"update: starting {waiting.Version}");
            _manager.ApplyUpdatesAndRestart(waiting, Again);
        }
        catch (Exception e)
        {
            _log.Write($"update: could not start the new version: {e.Message}");
        }
    }

    public async Task RunAsync(CancellationToken stop)
    {
        if (!_manager.IsInstalled) return;
        while (!stop.IsCancellationRequested)
        {
            try
            {
                var found = await _manager.CheckForUpdatesAsync();
                if (found is not null)
                {
                    await _manager.DownloadUpdatesAsync(found, cancelToken: stop);
                    _log.Write($"update: {found.TargetFullRelease.Version} downloaded, used at the next start");
                }
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch (Exception e)
            {
                // No internet or GitHub is down: the next look tries again.
                _log.Write($"update: could not look: {e.Message}");
            }
            try
            {
                await Task.Delay(Every, stop);
            }
            catch (OperationCanceledException)
            {
                return;
            }
        }
    }
}
