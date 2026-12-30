#requires -Version 5.1
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop') { throw 'Windows PowerShell 5.1 required' }
$rootDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $rootDir 'scripts/postgres-tls-reachability-win.ps1') -LoadFixtureOnly

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;
using System.Threading.Tasks;

public sealed class PgTlsFixture51 : IDisposable {
    readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    readonly Task<string> worker;
    public int Port {get; private set;}
    public PgTlsFixture51(X509Certificate2 certificate, bool accept) {
        listener.Start(1);
        Port = ((IPEndPoint)listener.LocalEndpoint).Port;
        worker = Task.Factory.StartNew(delegate {
            using (TcpClient tcp = listener.AcceptTcpClient()) {
                tcp.ReceiveTimeout = 5000; tcp.SendTimeout = 5000;
                using (NetworkStream net = tcp.GetStream()) {
                    byte[] expected = new byte[] {0,0,0,8,4,210,22,47};
                    for (int i=0;i<expected.Length;i++) if (net.ReadByte()!=expected[i]) return "BAD_REQUEST";
                    net.WriteByte(accept ? (byte)83 : (byte)78); net.Flush();
                    if (!accept) return net.ReadByte()==-1 ? "EMPTY_EOF" : "UNEXPECTED_PAYLOAD";
                    using (SslStream tls = new SslStream(net, false)) {
                        try {
                            tls.AuthenticateAsServer(certificate, false, SslProtocols.Tls12, false);
                            tls.ReadTimeout = 5000;
                            int b = tls.ReadByte();
                            return b == -1 ? "EMPTY_EOF" : "UNEXPECTED_PAYLOAD";
                        } catch (AuthenticationException) { return "TLS_REJECTED"; }
                        catch (IOException) { return "EMPTY_CLOSE"; }
                    }
                }
            }
        });
    }
    public string Finish() {
        if (!worker.Wait(20000)) throw new TimeoutException("fixture timeout");
        return worker.Result;
    }
    public void Dispose() { listener.Stop(); }
}
'@
function Require([bool]$Condition, [string]$Label) {
    if (-not $Condition) { throw "FAIL $Label" }
    Write-Output "PASS $Label"
}
$pin = Join-Path $rootDir 'certs/supabase-prod-ca-2021.crt'
Require ([PgTlsOnly51]::PinnedPublicRootOk($pin)) 'official public root bytes and DER pin'
Require (-not [PgTlsOnly51]::PinnedPublicRootOk((Join-Path $rootDir 'scripts/postgres-tls-reachability-win.ps1'))) 'reject wrong CA bytes'
Require ([PgTlsOnly51]::Run('127.0.0.1',$pin) -ceq 'HOLD: HOST_INVALID') 'reject non-provider host without network'
$certs = @()
try {
    $root = New-SelfSignedCertificate -Type Custom -Subject 'CN=PG TLS test root' -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyUsage CertSign,CRLSign -TextExtension @('2.5.29.19={critical}{text}ca=1&pathlength=1') -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddDays(1)
    $certs += $root
    $wrongRoot = New-SelfSignedCertificate -Type Custom -Subject 'CN=PG TLS wrong root' -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyUsage CertSign,CRLSign -TextExtension @('2.5.29.19={critical}{text}ca=1&pathlength=1') -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddDays(1)
    $certs += $wrongRoot
    $leaf = New-SelfSignedCertificate -Type SSLServerAuthentication -DnsName 'fixture.invalid' -Signer $root -KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddHours(12)
    $certs += $leaf
    foreach($case in @(
        @{name='exact-root-name-no-payload'; target='fixture.invalid'; ca=$root; accept=$true; result='SOURCE_CLIENT_TLS_HOST_CA_OK_NO_AUTH_NO_QUERY'},
        @{name='wrong-hostname'; target='wrong.invalid'; ca=$root; accept=$true; result='HOLD: TLS_CERT_OR_HANDSHAKE_FAILED'},
        @{name='wrong-root'; target='fixture.invalid'; ca=$wrongRoot; accept=$true; result='HOLD: TLS_CERT_OR_HANDSHAKE_FAILED'},
        @{name='plaintext-refusal'; target='fixture.invalid'; ca=$root; accept=$false; result='HOLD: SSL_REQUEST_REJECTED'}
    )) {
        $fixture = [PgTlsFixture51]::new($leaf, $case.accept)
        try {
            $result = [PgTlsOnly51]::RunLocalFixture($fixture.Port, $case.target, $case.ca)
            $peer = $fixture.Finish()
            Require ($result -ceq $case.result) ($case.name + ' client')
            if ($case.name -eq 'exact-root-name-no-payload') {
                Require ($peer -in @('EMPTY_EOF','EMPTY_CLOSE')) 'valid TLS peer received exact SSLRequest and zero application bytes'
            } elseif ($case.name -eq 'plaintext-refusal') {
                Require ($peer -ceq 'EMPTY_EOF') 'plaintext peer sees no startup bytes'
            } else {
                Require ($peer -in @('TLS_REJECTED','EMPTY_EOF','EMPTY_CLOSE')) ($case.name + ' peer received no application bytes')
            }
        } finally { $fixture.Dispose() }
    }
} finally {
    # Delete only the three locally generated disposable test certificates.
    foreach($cert in $certs){ Remove-Item -LiteralPath ('Cert:\CurrentUser\My\' + $cert.Thumbprint) -ErrorAction Stop }
}
Write-Output 'WINDOWS_PS51_TLS_ONLY_SYNTHETIC_OK'
