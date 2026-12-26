using System.Text.Json;
using System.Text.Json.Nodes;

namespace DineroBook.CheckDesk;

/// <summary>The program itself: its version, and a newer one waiting
/// to be used.</summary>
public interface IAppUpdates
{
    string Version { get; }

    /// <summary>The version already downloaded, or null.</summary>
    string? Waiting { get; }

    /// <summary>Close, put the waiting version in and open again.
    /// False when there is none.</summary>
    bool Restart();
}

/// <summary>
/// The page's messages about the program
/// (api/Modules/CheckCashing/INVARIANTS.md "Scanner"):
/// <c>{"type":"app.info","id":n}</c> gets
/// <c>{"type":"app.reply","id":n,"ok":true,"version":…,"update":…}</c>,
/// and <c>{"type":"app.restart","id":n}</c> starts the waiting version.
/// </summary>
public sealed class AppBridge
{
    private readonly IAppUpdates _updates;

    public AppBridge(IAppUpdates updates)
    {
        _updates = updates;
    }

    /// <summary>Answer one message; null when it is not ours.</summary>
    public string? Handle(string message)
    {
        JsonObject? request;
        try
        {
            request = JsonNode.Parse(message) as JsonObject;
        }
        catch (JsonException)
        {
            return null;
        }
        var type = request?["type"] is JsonValue t && t.TryGetValue<string>(out var name) ? name : null;
        if (type is not ("app.info" or "app.restart")
            || request!["id"] is not JsonValue v || !v.TryGetValue<long>(out var id))
        {
            return null;
        }
        var reply = new JsonObject { ["type"] = "app.reply", ["id"] = id, ["ok"] = true };
        if (type == "app.restart")
        {
            reply["ok"] = _updates.Restart();
        }
        else
        {
            reply["version"] = _updates.Version;
            reply["update"] = _updates.Waiting;
        }
        return reply.ToJsonString();
    }
}
