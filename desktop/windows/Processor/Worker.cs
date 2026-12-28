namespace DineroBook.Processor.Service;

/// <summary>
/// Runs Passport's two folders side by side until the service stops, each a
/// <see cref="FolderLane"/> of its own:
/// <list type="number">
/// <item>BOOutBox, what the register writes for the back office;</item>
/// <item>BOInBox, what a back office writes for the register, only read, and
/// only while "Send back office changes too" is on.</item>
/// </list>
/// </summary>
internal sealed class Worker(DataPaths paths, ILogger<Worker> hostLog) : BackgroundService
{
    private readonly ILogger log = new SafeLogger(hostLog);

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        try
        {
            await RunAsync(stoppingToken);
        }
        catch (Exception ex) when (ex is not OperationCanceledException || !stoppingToken.IsCancellationRequested)
        {
            // Left to the host it would end the service as a normal stop,
            // and Windows only restarts one that ended with an error.
            log.LogCritical(ex, "DineroBook Processor had to stop; Windows starts it again.");
            Environment.Exit(1);
        }
    }

    private async Task RunAsync(CancellationToken stoppingToken)
    {
        // A call to a share that went away keeps its thread until Windows
        // gives up. Enough threads at hand that the other folder's work
        // never waits for one, on a two-core store PC too.
        ThreadPool.GetMinThreads(out var workers, out var io);
        ThreadPool.SetMinThreads(Math.Max(workers, 32), io);

        var version = typeof(Worker).Assembly.GetName().Version?.ToString(3) ?? "0.0.0";
        // One client for the life of the service, shared by every upload:
        // one connection pool (it opens as many connections as are needed),
        // and a long timeout for a 4 MB file on a slow store connection.
        using var http = Http.Create(Http.UserAgent("dinerobook-processor", typeof(Worker).Assembly), TimeSpan.FromMinutes(2));

        using var outbox = Lane(PlaceNames.Register, paths, () => new FileConfigSource(paths), ServerContract.UploadPath);
        using var inbox = Lane(PlaceNames.BackOffice, paths.ForBoInBox(),
            () => new BoInBoxConfigSource(new FileConfigSource(paths)), ServerContract.BoInBoxUploadPath, othersMayWrite: true);

        log.LogInformation("DineroBook Processor {Version} started on {Computer} ({Windows}) as {Account}; its files are in {Folder}.",
            version, Environment.MachineName, Environment.OSVersion.VersionString, Environment.UserDomainName + @"\" + Environment.UserName, paths.Root);
        var marker = new RunMarker(paths);
        MarkRun(() =>
        {
            var startedWindows = DateTimeOffset.Now - TimeSpan.FromMilliseconds(Environment.TickCount64);
            if (marker.Begin(DateTimeOffset.Now, startedWindows) is { } lastRun) log.LogError("{LastRun}", lastRun);
        });
        try
        {
            await Task.WhenAll(outbox.RunAsync(stoppingToken), inbox.RunAsync(stoppingToken));
        }
        finally
        {
            MarkRun(marker.End);
            log.LogInformation("DineroBook Processor stopped.");
        }

        // Only says how the last run ended: never a reason not to run.
        void MarkRun(Action act)
        {
            try
            {
                act();
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                log.LogWarning("Could not write the running mark in {Folder}: {Error}", paths.State, Faults.Describe(ex));
            }
        }

        FolderLane Lane(string name, DataPaths files, Func<IConfigSource> config, string uploadPath, bool othersMayWrite = false) => new(
            name, files, config, () => new PassportFolder(),
            (api, key) => new AgentUploader(http, api, key, uploadPath),
            TimeProvider.System, log, version,
            watcherFor: folder => OutboxWatcher.Start(folder), othersMayWrite);
    }
}
