#requires -Version 5.1
param(
    [switch]$TestOnly,[switch]$PrivateFilesReviewed,
    [switch]$CreateLocalRequest,[switch]$AcceptLocalResponse,
    [string]$Directory,[string]$RunId,[ValidateSet('writer','reader')][string]$Role,
    [string]$CsrSha256,[string]$CaSha256,[string]$IssuedSha256
)
$ErrorActionPreference='Stop'
if (-not $TestOnly -or -not $PrivateFilesReviewed -or ($CreateLocalRequest -eq $AcceptLocalResponse) -or
    -not $Directory -or $RunId -cnotmatch '\A[0-9a-f]{32}\z' -or -not $Role) { Write-Output 'OFF'; exit 2 }
try {
    . (Join-Path $PSScriptRoot 'client-win51.ps1') -LoadFixtureOnly
    $full=Test-SyntheticPrivateDirectory51 $Directory
    $subject="CN=wokker-synthetic-$RunId-$Role"
    $inf=Join-Path $full "$Role.inf"
    $csr=Join-Path $full "$Role.req"
    $cer=Join-Path $full "$Role.cer"
    $certreq=Join-Path $env:SystemRoot 'System32\certreq.exe'
    if ($CreateLocalRequest) {
        if ((Test-Path -LiteralPath $inf) -or (Test-Path -LiteralPath $csr) -or (Test-Path -LiteralPath $cer)) { throw 'HOLD: existing request' }
        $contents=@'
[Version]
Signature="$Windows NT$"
[NewRequest]
Subject = "__SUBJECT__"
KeyAlgorithm = RSA
KeyLength = 2048
HashAlgorithm = sha256
ProviderName = "Microsoft Software Key Storage Provider"
MachineKeySet = FALSE
Exportable = FALSE
RequestType = PKCS10
KeyUsage = 0xa0
Silent = TRUE
[EnhancedKeyUsageExtension]
OID = 1.3.6.1.5.5.7.3.2
'@
        [IO.File]::WriteAllText($inf,$contents.Replace('__SUBJECT__',$subject),[Text.Encoding]::ASCII)
        & $certreq -new -user -q $inf $csr | Out-Null
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $csr -PathType Leaf)) { throw 'HOLD: local CSR' }
        Test-SyntheticPrivateFile51 $csr
        $digest=(Get-FileHash -LiteralPath $csr -Algorithm SHA256).Hash.ToLowerInvariant()
        Write-Output "PUBLIC_CSR_SHA256=$digest"
    } else {
        if ($CsrSha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $CaSha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $IssuedSha256 -cnotmatch '\A[0-9a-f]{64}\z') { throw 'HOLD: exact public pins' }
        Test-SyntheticPrivateFile51 $csr
        Test-SyntheticPrivateFile51 $cer
        $ca=Join-Path $full 'ca.cer'
        Test-SyntheticPrivateFile51 $ca
        if ((Get-FileHash -LiteralPath $csr -Algorithm SHA256).Hash.ToLowerInvariant() -cne $CsrSha256 -or
            -not [SyntheticTransfer51]::VerifyIssued($ca,$CaSha256,$cer,$IssuedSha256,$subject)) { throw 'HOLD: issued cert chain' }
        # Only accept locally issued/pinned public response, never submit to a remote CA.
        $public=[Security.Cryptography.X509Certificates.X509Certificate2]::new($cer)
        $thumb=$public.Thumbprint.ToLowerInvariant()
        $public.Dispose()
        if (Test-Path -LiteralPath "Cert:\CurrentUser\My\$thumb") { throw 'HOLD: cert already installed' }
        & $certreq -accept -user -q $cer | Out-Null
        if ($LASTEXITCODE -ne 0 -or -not [SyntheticTransfer51]::VerifyInstalled($ca,$CaSha256,$thumb,$IssuedSha256,$subject)) { throw 'HOLD: local store/key policy' }
        Write-Output "PUBLIC_CERT_THUMBPRINT=$thumb"
    }
} catch { Write-Output 'HOLD: LOCAL_CERT_GATE'; exit 2 }
