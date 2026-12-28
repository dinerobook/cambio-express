using System.Text.Json;
using DineroBook.Processor;
using DineroBook.Processor.Connect;
using Xunit;

namespace Processor.Tests;

/// <summary>The superadmin's code for Advanced settings, in the server's
/// shapes (agent_advanced_code_route: 200 {"ok": true}, 401 with a detail).</summary>
public class AdvancedCodeTests
{
    private static readonly Uri Usual = new("https://dinerobook.com");
    private static readonly Uri Other = new("http://localhost:5002");
    private const string No = """{"detail":"This code does not open Advanced settings. Ask DineroBook support for the code."}""";

    private static (AdvancedCodeClient Client, FakeHandler Handler) Make(Func<Uri, HttpResponseMessage> answer, RateWindow? guard = null)
    {
        var handler = new FakeHandler((request, _) => answer(request.RequestUri!));
        return (new AdvancedCodeClient(Http.Create("dinerobook-manager/test", TimeSpan.FromSeconds(5), handler),
            guard ?? new RateWindow(8, TimeSpan.FromMinutes(1))), handler);
    }

    private static HttpResponseMessage Yes(Uri _) => FakeHandler.Json(200, """{"ok":true}""");

    [Theory]
    [InlineData("K7M4-Q2XP")]
    [InlineData(" k7m4 q2xp\r\n")]
    public async Task The_right_code_opens_and_only_the_code_is_sent(string typed)
    {
        var (client, handler) = Make(Yes);
        var r = await client.CheckAsync(typed, Usual, CancellationToken.None);
        Assert.True(r.Ok);
        Assert.Equal("", r.Message);
        var (request, body) = Assert.Single(handler.Requests);
        Assert.Equal(HttpMethod.Post, request.Method);
        Assert.Equal("https://dinerobook.com" + ServerContract.AdvancedCodePath, request.RequestUri!.ToString());
        using var doc = JsonDocument.Parse(body);
        Assert.Equal("K7M4Q2XP", Assert.Single(doc.RootElement.EnumerateObject()).Value.GetString());
        Assert.False(request.Headers.Contains(ServerContract.AgentKeyHeader));
    }

    [Fact]
    public async Task A_wrong_code_is_final_and_says_what_the_server_says()
    {
        var (client, handler) = Make(_ => FakeHandler.Json(401, No));
        var r = await client.CheckAsync("AAAAAAAA", Other, CancellationToken.None);
        Assert.False(r.Ok);
        Assert.StartsWith("This code does not open Advanced settings.", r.Message);
        // A "no" is not taken to another address for a second opinion, so it
        // says who was asked: each DineroBook has a code of its own.
        Assert.Single(handler.Requests);
        Assert.EndsWith("(asked at localhost)", r.Message);
        var (usual, _) = Make(_ => FakeHandler.Json(401, No));
        Assert.DoesNotContain("asked at", (await usual.CheckAsync("AAAAAAAA", Usual, CancellationToken.None)).Message);
    }

    /// <summary>A wrong DineroBook address is put right in Advanced settings.</summary>
    [Theory]
    [InlineData(404, """{"detail":"Not Found"}""")]
    [InlineData(200, "<html>some router's page</html>")]
    [InlineData(200, """{"ok":false}""")]
    [InlineData(200, "[]")]
    [InlineData(302, "")]
    [InlineData(401, "")]
    [InlineData(503, "")]
    public async Task An_address_that_cannot_say_does_not_keep_them_closed(int status, string body)
    {
        var (client, handler) = Make(u => u.Host == "localhost" ? FakeHandler.Json(status, body) : Yes(u));
        Assert.True((await client.CheckAsync("K7M4Q2XP", Other, CancellationToken.None)).Ok);
        Assert.Equal(["localhost", "dinerobook.com"], handler.Requests.Select(x => x.Request.RequestUri!.Host));
    }

    [Fact]
    public async Task No_address_at_all_asks_the_usual_one()
    {
        var (client, handler) = Make(Yes);
        Assert.True((await client.CheckAsync("K7M4Q2XP", null, CancellationToken.None)).Ok);
        Assert.Equal("dinerobook.com", Assert.Single(handler.Requests).Request.RequestUri!.Host);
    }

    [Theory]
    [InlineData(404, """{"detail":"Not Found"}""")]
    [InlineData(200, """{"ok":"true"}""")]
    [InlineData(500, "")]
    public async Task Nothing_but_a_clear_yes_opens(int status, string body)
    {
        var (client, handler) = Make(_ => FakeHandler.Json(status, body));
        var r = await client.CheckAsync("K7M4Q2XP", Usual, CancellationToken.None);
        Assert.False(r.Ok);
        Assert.Contains($"[HTTP {status}", r.Message);
        Assert.Single(handler.Requests); // the usual address, once
    }

    [Fact]
    public async Task Without_internet_it_stays_closed_and_says_so()
    {
        var (client, _) = Make(_ => throw new HttpRequestException("No such host is known."));
        var r = await client.CheckAsync("K7M4Q2XP", Usual, CancellationToken.None);
        Assert.False(r.Ok);
        Assert.StartsWith("Could not reach DineroBook", r.Message);
    }

    [Theory]
    [InlineData("")]
    [InlineData("K7M4")]
    [InlineData("K7M4-Q2XP-9HD3")] // a store's connect code
    public async Task A_code_of_another_length_is_not_sent(string typed)
    {
        var (client, handler) = Make(Yes);
        var r = await client.CheckAsync(typed, Usual, CancellationToken.None);
        Assert.False(r.Ok);
        Assert.Contains("8 letters and numbers", r.Message);
        Assert.Empty(handler.Requests);
    }

    [Fact]
    public async Task Too_many_tries_wait_here_and_there()
    {
        var (client, handler) = Make(_ => FakeHandler.Json(401, No), new RateWindow(1, TimeSpan.FromMinutes(1)));
        await client.CheckAsync("AAAAAAAA", Usual, CancellationToken.None);
        Assert.Contains("Too many tries", (await client.CheckAsync("K7M4Q2XP", Usual, CancellationToken.None)).Message);
        Assert.Single(handler.Requests);
        var (busy, asked) = Make(_ => FakeHandler.Json(429, "{}"));
        Assert.Contains("Too many tries", (await busy.CheckAsync("K7M4Q2XP", Other, CancellationToken.None)).Message);
        Assert.Single(asked.Requests);
    }
}
