using System.Text.Json;

namespace DineroBook.Processor.Connect;

/// <summary>
/// The code that opens Advanced settings (owner, 2026-12-27): one for every
/// store computer, shown only to the superadmin (Account → Devices). It is
/// not in this program or on this computer: DineroBook is asked whether it is
/// right, <c>POST /api/v2/posimport/agent/advanced-code</c>.
/// </summary>
public sealed class AdvancedCodeClient(HttpClient http, RateWindow guard, TimeProvider? time = null)
{
    /// <summary>api/Modules/PosImport/Services/advanced_code.py :: ADVANCED_CODE_LENGTH.</summary>
    public const int Length = 8;

    private readonly TimeProvider _time = time ?? TimeProvider.System;

    public sealed record Result(bool Ok, string Message);

    /// <summary>Asks at <paramref name="apiBase"/>, and at DineroBook's usual
    /// address when nobody there can say: a wrong address is put right in
    /// Advanced settings, so it must not keep them closed.</summary>
    public async Task<Result> CheckAsync(string typed, Uri? apiBase, CancellationToken ct)
    {
        var code = ConnectCode.Normalize(typed);
        if (code.Length != Length)
        {
            return new Result(false, $"This code has {Length} letters and numbers. Type it as DineroBook support reads it to you.");
        }
        var now = _time.GetUtcNow();
        if (guard.WaitBeforeNext(now) > TimeSpan.Zero) return new Result(false, TooMany);
        guard.Record(now);

        var usual = new Uri(ServerContract.DefaultApiUrl);
        var problem = "";
        foreach (var address in new[] { apiBase ?? usual, usual }.Distinct())
        {
            var (answer, message) = await AskAsync(address, code, ct).ConfigureAwait(false);
            if (answer is { } ok)
            {
                // Each DineroBook has a code of its own: say who was asked.
                return new Result(ok, ok || address.Host == usual.Host ? message : $"{message} (asked at {address.Host})");
            }
            if (problem.Length == 0) problem = message;
        }
        return new Result(false, problem);
    }

    private const string TooMany = "Too many tries. Wait a minute and try again.";

    /// <summary>Yes, no, or null when this address could not say.</summary>
    private async Task<(bool? Answer, string Message)> AskAsync(Uri apiBase, string code, CancellationToken ct)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, ApiAddress.Combine(apiBase, ServerContract.AdvancedCodePath));
            request.Content = ConnectClient.Body(("code", code));
            using var response = await http.SendAsync(request, ct).ConfigureAwait(false);
            var status = (int)response.StatusCode;
            var text = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            if (status == 200 && SaysYes(text)) return (true, "");
            if (status == 429) return (false, TooMany);
            if (status == 401 && ErrorDetail.Text(text) is { Length: > 0 } detail) return (false, detail);
            return (null, Faults.WithCode("DineroBook could not check the code. Try again in a minute.", Http.Code(response)));
        }
        catch (Exception ex) when (ex is HttpRequestException or IOException || ex is TaskCanceledException && !ct.IsCancellationRequested)
        {
            return (null, "Could not reach DineroBook: " + Faults.Describe(ex));
        }
    }

    private static bool SaysYes(string body)
    {
        try
        {
            using var doc = JsonDocument.Parse(body);
            return doc.RootElement.ValueKind == JsonValueKind.Object
                   && doc.RootElement.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.True;
        }
        catch (JsonException)
        {
            return false;
        }
    }
}
