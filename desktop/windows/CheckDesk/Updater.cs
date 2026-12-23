using Velopack;

namespace DineroBook.CheckDesk;

/// <summary>
/// Keeps an installed Check Desk current. It looks when the window
/// opens and every few hours, downloads quietly, and never touches a
/// window in use: the new version goes in the next time Check Desk is
/// started. A copy that was not installed (a developer's build) never
/// updates.
/// </summary>
internal sealed class Updater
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
    private readonly AppLog _log;

    public Updater(string feed, AppLog log)
    {
        _manager = new UpdateManager(feed);
        _log = log;
    }

    public string Version =>
        _manager.CurrentVersion?.ToString() ?? $"{Application.ProductVersion.Split('+')[0]} (not installed)";

    /// <summary>Put a downloaded version in place and start it. Returns
    /// only when there is none, or it could not be done.</summary>
    public void ApplyWaiting(string[] args)
    {
        if (!_manager.IsInstalled || args.Contains(AfterUpdate)) return;
        try
        {
            var waiting = _manager.UpdatePendingRestart;
            if (waiting is null) return;
            _log.Write($"update: starting {waiting.Version}");
            _manager.ApplyUpdatesAndRestart(waiting, [.. args, AfterUpdate]);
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
