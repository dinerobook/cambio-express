using System.Security.Cryptography;

namespace DineroBook.CheckDesk;

/// <summary>
/// The key in this computer's security chip (TPM), made the first time
/// and marked so Windows never exports it. A PC without a usable chip
/// keeps it in Windows' own key store, also not exportable. It belongs
/// to the Windows account that made it, and stays when Check Desk is
/// updated or removed.
/// </summary>
internal sealed class MachineKey : IMachineKey
{
    private const string Name = "DineroBookCheckDesk";

    private static readonly (string Label, CngProvider Provider)[] Stores =
    [
        ("security chip", CngProvider.MicrosoftPlatformCryptoProvider),
        ("Windows key store", CngProvider.MicrosoftSoftwareKeyStorageProvider),
    ];

    private readonly ECDsaCng _key;

    private MachineKey(CngKey key)
    {
        _key = new ECDsaCng(key);
        PublicKey = _key.ExportSubjectPublicKeyInfo();
    }

    public byte[] PublicKey { get; }

    public byte[] Sign(byte[] data) =>
        _key.SignData(data, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);

    public static MachineKey OpenOrCreate(AppLog log)
    {
        // An existing key first, wherever it is: a new one would make
        // this a different computer to DineroBook.
        foreach (var (label, provider) in Stores)
        {
            try
            {
                if (!CngKey.Exists(Name, provider)) continue;
                return Opened(new MachineKey(CngKey.Open(Name, provider)), label, log);
            }
            catch (CryptographicException e) when (provider == CngProvider.MicrosoftPlatformCryptoProvider)
            {
                log.Write($"key: {label} not usable ({e.Message})");
            }
        }
        foreach (var (label, provider) in Stores)
        {
            try
            {
                var key = CngKey.Create(CngAlgorithm.ECDsaP256, Name, new CngKeyCreationParameters
                {
                    Provider = provider,
                    ExportPolicy = CngExportPolicies.None,
                    KeyUsage = CngKeyUsages.Signing,
                });
                return Opened(new MachineKey(key), $"{label}, new", log);
            }
            catch (CryptographicException e) when (provider == CngProvider.MicrosoftPlatformCryptoProvider)
            {
                log.Write($"key: {label} not usable ({e.Message})");
            }
        }
        throw new CryptographicException("No key store on this computer.");
    }

    private static MachineKey Opened(MachineKey key, string where, AppLog log)
    {
        // Enough of the public half to tell two computers apart.
        var print = Convert.ToHexString(SHA256.HashData(key.PublicKey))[..12];
        log.Write($"key: {print} ({where})");
        return key;
    }
}
