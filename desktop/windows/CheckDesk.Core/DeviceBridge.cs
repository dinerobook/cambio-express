using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DineroBook.CheckDesk;

/// <summary>This computer's own key: it signs, and nothing can read it
/// out or copy it to another computer.</summary>
public interface IMachineKey
{
    /// <summary>The public half (SubjectPublicKeyInfo).</summary>
    byte[] PublicKey { get; }

    /// <summary>ECDSA P-256 over SHA-256, as a DER sequence.</summary>
    byte[] Sign(byte[] data);
}

/// <summary>
/// Shows the server that this is the store's check cashing computer
/// (api/Modules/CheckCashing/INVARIANTS.md "One computer"). The page
/// posts <c>{"type":"device.sign","id":n,"challenge":"…"}</c> with a
/// challenge the server just made, and gets
/// <c>{"type":"device.reply","id":n,"ok":true,"public_key":…,"signature":…}</c>.
/// </summary>
public sealed class DeviceBridge
{
    /// <summary>Goes in front of what is signed, so a signature made
    /// here can never stand for anything else.</summary>
    public const string Purpose = "dinerobook-check-desk:v1:";

    private const int MaxChallenge = 2000;

    private readonly Func<IMachineKey> _key;

    public DeviceBridge(Func<IMachineKey> key)
    {
        _key = key;
    }

    /// <summary>Answer one message; null when it is not ours.</summary>
    public async Task<string?> HandleAsync(string message)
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
        if (Text(request?["type"]) != "device.sign"
            || request!["id"] is not JsonValue v || !v.TryGetValue<long>(out var id))
        {
            return null;
        }
        var reply = new JsonObject { ["type"] = "device.reply", ["id"] = id, ["ok"] = false };
        var challenge = Text(request["challenge"]);
        if (string.IsNullOrEmpty(challenge) || challenge.Length > MaxChallenge)
        {
            return reply.ToJsonString();
        }
        try
        {
            // The security chip can take a second; never on the window's thread.
            var (publicKey, signature) = await Task.Run(() =>
            {
                var key = _key();
                return (key.PublicKey, key.Sign(Encoding.UTF8.GetBytes(Purpose + challenge)));
            });
            reply["public_key"] = Convert.ToBase64String(publicKey);
            reply["signature"] = Convert.ToBase64String(signature);
            reply["ok"] = true;
        }
        catch (Exception)
        {
            // No key: the page says this computer cannot be activated.
        }
        return reply.ToJsonString();
    }

    private static string? Text(JsonNode? node) =>
        node is JsonValue v && v.TryGetValue<string>(out var text) ? text : null;
}
