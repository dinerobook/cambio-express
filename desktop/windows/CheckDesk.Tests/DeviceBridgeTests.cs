using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using DineroBook.CheckDesk;
using Xunit;

namespace CheckDesk.Tests;

public sealed class DeviceBridgeTests
{
    private sealed class FakeKey : IMachineKey
    {
        private readonly ECDsa _key = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        public byte[] PublicKey => _key.ExportSubjectPublicKeyInfo();
        public byte[] Sign(byte[] data) =>
            _key.SignData(data, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
    }

    private static async Task<JsonObject> Ask(DeviceBridge bridge, string message) =>
        (JsonObject)JsonNode.Parse((await bridge.HandleAsync(message))!)!;

    [Fact]
    public async Task Signs_the_challenge_with_its_purpose_in_front()
    {
        var key = new FakeKey();
        var reply = await Ask(new DeviceBridge(() => key),
            """{"type":"device.sign","id":7,"challenge":"abc"}""");
        Assert.Equal("device.reply", (string)reply["type"]!);
        Assert.Equal(7, (long)reply["id"]!);
        Assert.True((bool)reply["ok"]!);

        using var check = ECDsa.Create();
        check.ImportSubjectPublicKeyInfo(Convert.FromBase64String((string)reply["public_key"]!), out _);
        var signature = Convert.FromBase64String((string)reply["signature"]!);
        bool Good(string text) => check.VerifyData(
            Encoding.UTF8.GetBytes(text), signature, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
        Assert.True(Good("dinerobook-check-desk:v1:abc"));
        Assert.False(Good("abc"));
    }

    [Theory]
    [InlineData("""{"type":"device.sign","id":1}""")]
    [InlineData("""{"type":"device.sign","id":1,"challenge":""}""")]
    [InlineData("""{"type":"device.sign","id":1,"challenge":5}""")]
    public async Task Refuses_without_a_challenge(string message)
    {
        var reply = await Ask(new DeviceBridge(() => new FakeKey()), message);
        Assert.False((bool)reply["ok"]!);
        Assert.Null(reply["signature"]);
    }

    [Fact]
    public async Task Says_no_when_there_is_no_key()
    {
        var reply = await Ask(new DeviceBridge(() => throw new CryptographicException()),
            """{"type":"device.sign","id":1,"challenge":"abc"}""");
        Assert.False((bool)reply["ok"]!);
    }

    [Theory]
    [InlineData("""{"type":"scanner.scan","id":1}""")]
    [InlineData("""{"type":"device.sign","challenge":"abc"}""")]
    [InlineData("[]")]
    [InlineData("not json")]
    public async Task Leaves_other_messages_alone(string message)
    {
        Assert.Null(await new DeviceBridge(() => new FakeKey()).HandleAsync(message));
    }
}
