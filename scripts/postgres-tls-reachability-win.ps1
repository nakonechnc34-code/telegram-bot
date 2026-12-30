#requires -Version 5.1
param(
    [switch]$NoAuthTlsOnly,
    [string]$SourceHost,
    [string]$CaPath,
    [switch]$LoadFixtureOnly
)
$ErrorActionPreference = 'Stop'
if ($LoadFixtureOnly -and ($NoAuthTlsOnly -or $SourceHost -or $CaPath)) {
    throw 'HOLD: FIXTURE_SCOPE_INVALID'
}
if (-not $LoadFixtureOnly -and (-not $NoAuthTlsOnly -or -not $SourceHost -or -not $CaPath)) {
    Write-Output 'HOLD: EXPLICIT_SCOPE_REQUIRED'
    exit 2
}

if (-not ('PgTlsOnly51' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Threading.Tasks;

public static class PgTlsOnly51 {
    const string CaSha = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7";
    const string RootSha = "807025AD50D4ED219D2C9C7D299C004F824EB00CF7F65AFEF607D07B72E6CAFA";
    static readonly byte[] Request = new byte[] {0,0,0,8,4,210,22,47};
    const int Port = 5432;
    const int TotalMs = 15000;

    static string Hash(byte[] bytes) {
        using (SHA256 h = SHA256.Create()) {
            return BitConverter.ToString(h.ComputeHash(bytes)).Replace("-", "");
        }
    }
    static int Remaining(Stopwatch sw) {
        long left = TotalMs - sw.ElapsedMilliseconds;
        if (left <= 0) throw new TimeoutException();
        return (int)left;
    }
    static bool PublicV4(IPAddress ip) {
        if (ip.AddressFamily != AddressFamily.InterNetwork) return false;
        byte[] b = ip.GetAddressBytes();
        if (b[0] == 0 || b[0] == 10 || b[0] == 127 || b[0] >= 224) return false;
        if (b[0] == 100 && b[1] >= 64 && b[1] <= 127) return false;
        if (b[0] == 169 && b[1] == 254) return false;
        if (b[0] == 172 && b[1] >= 16 && b[1] <= 31) return false;
        if (b[0] == 192 && (b[1] == 168 || (b[1] == 0 && (b[2] == 0 || b[2] == 2)))) return false;
        if (b[0] == 198 && (b[1] == 18 || b[1] == 19 || (b[1] == 51 && b[2] == 100))) return false;
        if (b[0] == 203 && b[1] == 0 && b[2] == 113) return false;
        return true;
    }
    static X509Certificate2 ReadPinnedRoot(string path) {
        byte[] bytes;
        using (FileStream f = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read)) {
            if (f.Length <= 0 || f.Length > 4096) throw new InvalidDataException();
            bytes = new byte[(int)f.Length];
            int offset = 0;
            while (offset < bytes.Length) {
                int n = f.Read(bytes, offset, bytes.Length-offset);
                if (n <= 0) throw new InvalidDataException();
                offset += n;
            }
        }
        if (!String.Equals(Hash(bytes), CaSha, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
        string pem = Encoding.ASCII.GetString(bytes);
        Match m = Regex.Match(pem, @"\A-----BEGIN CERTIFICATE-----\r?\n([A-Za-z0-9+/=\r\n]+)-----END CERTIFICATE-----\r?\n\z");
        if (!m.Success) throw new InvalidDataException();
        byte[] der = Convert.FromBase64String(m.Groups[1].Value);
        if (!String.Equals(Hash(der), RootSha, StringComparison.Ordinal)) throw new InvalidDataException();
        return new X509Certificate2(der);
    }
    static bool Validate(X509Certificate certificate, X509Chain supplied, SslPolicyErrors errors, X509Certificate2 pinned) {
        // SslStream validates the precise target hostname. Only a chain
        // trust error is eligible for independent exact-root verification.
        if (certificate == null || supplied == null ||
            (errors != SslPolicyErrors.None && errors != SslPolicyErrors.RemoteCertificateChainErrors)) return false;
        try {
            using (X509Certificate2 leaf = new X509Certificate2(certificate))
            using (X509Chain chain = new X509Chain()) {
                chain.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
                chain.ChainPolicy.UrlRetrievalTimeout = TimeSpan.FromSeconds(1);
                chain.ChainPolicy.VerificationFlags = X509VerificationFlags.AllowUnknownCertificateAuthority;
                chain.ChainPolicy.ApplicationPolicy.Add(new Oid("1.3.6.1.5.5.7.3.1"));
                chain.ChainPolicy.ExtraStore.Add(pinned);
                foreach (X509ChainElement element in supplied.ChainElements) {
                    if (!String.Equals(Hash(element.Certificate.RawData), Hash(leaf.RawData), StringComparison.Ordinal))
                        chain.ChainPolicy.ExtraStore.Add(element.Certificate);
                }
                if (!chain.Build(leaf) || chain.ChainElements.Count == 0) return false;
                X509Certificate2 last = chain.ChainElements[chain.ChainElements.Count-1].Certificate;
                if (!String.Equals(Hash(last.RawData), Hash(pinned.RawData), StringComparison.Ordinal)) return false;
                foreach (X509ChainStatus status in chain.ChainStatus)
                    if (status.Status != X509ChainStatusFlags.NoError && status.Status != X509ChainStatusFlags.UntrustedRoot) return false;
                foreach (X509ChainElement element in chain.ChainElements)
                    foreach (X509ChainStatus status in element.ChainElementStatus)
                        if (status.Status != X509ChainStatusFlags.NoError && status.Status != X509ChainStatusFlags.UntrustedRoot) return false;
                return true;
            }
        } catch { return false; }
    }
    static string Handshake(IPAddress ip, int port, string host, X509Certificate2 root, Stopwatch sw) {
        try {
            using (TcpClient tcp = new TcpClient(AddressFamily.InterNetwork)) {
                IAsyncResult pending = tcp.BeginConnect(ip, port, null, null);
                using (System.Threading.WaitHandle ready = pending.AsyncWaitHandle) {
                    if (!ready.WaitOne(Remaining(sw))) throw new TimeoutException();
                    tcp.EndConnect(pending);
                }
                tcp.ReceiveTimeout = Remaining(sw);
                tcp.SendTimeout = Remaining(sw);
                using (NetworkStream net = tcp.GetStream()) {
                    net.WriteTimeout = Remaining(sw);
                    net.Write(Request, 0, Request.Length);
                    net.Flush();
                    net.ReadTimeout = Remaining(sw);
                    if (net.ReadByte() != 83) return "HOLD: SSL_REQUEST_REJECTED";
                    RemoteCertificateValidationCallback cb = delegate(object sender, X509Certificate cert, X509Chain chain, SslPolicyErrors errors) {
                        return Validate(cert, chain, errors, root);
                    };
                    using (SslStream tls = new SslStream(net, false, cb)) {
                        IAsyncResult auth = tls.BeginAuthenticateAsClient(host, new X509CertificateCollection(), SslProtocols.Tls12, false, null, null);
                        using (System.Threading.WaitHandle ready = auth.AsyncWaitHandle) {
                            if (!ready.WaitOne(Remaining(sw))) throw new TimeoutException();
                            tls.EndAuthenticateAsClient(auth);
                        }
                        if (!tls.IsAuthenticated || !tls.IsEncrypted || tls.SslProtocol != SslProtocols.Tls12)
                            return "HOLD: TLS_NOT_VERIFIED";
                        // No application read/write, no PostgreSQL startup.
                        return "SOURCE_CLIENT_TLS_HOST_CA_OK_NO_AUTH_NO_QUERY";
                    }
                }
            }
        } catch (TimeoutException) { return "HOLD: TIMEOUT"; }
        catch (AuthenticationException) { return "HOLD: TLS_CERT_OR_HANDSHAKE_FAILED"; }
        catch (IOException) { return "HOLD: IO_FAILED"; }
        catch (SocketException) { return "HOLD: TCP_FAILED"; }
        catch { return "HOLD: UNVERIFIED"; }
    }
    public static bool PinnedPublicRootOk(string path) {
        try { using (X509Certificate2 c = ReadPinnedRoot(path)) { return c != null; } }
        catch { return false; }
    }
    public static string Run(string host, string caPath) {
        if (!Regex.IsMatch(host ?? "", @"\A[a-z0-9][a-z0-9-]{0,62}\.pooler\.supabase\.com\z"))
            return "HOLD: HOST_INVALID";
        X509Certificate2 root;
        try { root = ReadPinnedRoot(caPath); }
        catch { return "HOLD: CA_MISMATCH"; }
        using (root) {
            Stopwatch sw = Stopwatch.StartNew();
            IPAddress selected = null;
            try {
                Task<IPAddress[]> task = Dns.GetHostAddressesAsync(host);
                if (!task.Wait(Remaining(sw))) throw new TimeoutException();
                foreach (IPAddress ip in task.Result) {
                    if (ip.AddressFamily != AddressFamily.InterNetwork) continue;
                    if (!PublicV4(ip)) return "HOLD: DNS_ADDRESS_UNSAFE";
                    if (selected == null) selected = ip;
                }
                if (selected == null) return "HOLD: DNS_FAILED";
            } catch (TimeoutException) { return "HOLD: TIMEOUT"; }
            catch { return "HOLD: DNS_FAILED"; }
            Console.WriteLine("DNS_OK");
            return Handshake(selected, Port, host, root, sw);
        }
    }
    // Test entry point can only connect to a synthetic localhost fixture.
    public static string RunLocalFixture(int port, string name, X509Certificate2 syntheticRoot) {
        if (port < 1024 || syntheticRoot == null || (name != "fixture.invalid" && name != "wrong.invalid"))
            return "HOLD: FIXTURE_INVALID";
        return Handshake(IPAddress.Loopback, port, name, syntheticRoot, Stopwatch.StartNew());
    }
}
'@
}
if ($LoadFixtureOnly) { return }
$result = [PgTlsOnly51]::Run($SourceHost, $CaPath)
Write-Output $result
if ($result -cne 'SOURCE_CLIENT_TLS_HOST_CA_OK_NO_AUTH_NO_QUERY') { exit 1 }
