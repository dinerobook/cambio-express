using DineroBook.Processor;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;

namespace DineroBook.Manager;

/// <summary>
/// What was done in this window and what failed, in
/// <c>state\logs\manager-YYYYMMDD.log</c> beside the service's own log, so
/// an install that went wrong can be read afterwards too. Written only with
/// administrator rights (or in a test folder): without them the window
/// changes nothing, and it may not write there.
/// </summary>
internal static class ManagerLog
{
    private static ILogger _log = NullLogger.Instance;

    public static void Open(DataPaths paths)
    {
        if (!paths.IsCustom && !Elevation.IsElevated) return;
        _log = new RollingFileLoggerProvider(paths.Logs, "manager").CreateLogger("manager");
    }

    public static void Did(string what) => _log.LogInformation("{What}", what);

    public static void Failed(string what) => _log.LogError("{What}", what);

    /// <summary>A failure nobody expected: with where in the code.</summary>
    public static void Crashed(Exception ex) => _log.LogCritical(ex, "DineroBook Manager: unexpected error.");
}
