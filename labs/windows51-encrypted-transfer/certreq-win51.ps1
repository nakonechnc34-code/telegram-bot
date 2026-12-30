#requires -Version 5.1
param(
    [switch]$TestOnly,[switch]$PrivateFilesReviewed,
    [switch]$CreateLocalRequest,[switch]$AcceptLocalResponse,
    [string]$Directory,[string]$RunId,[ValidateSet('writer','reader')][string]$Role,
    [string]$CsrSha256,[string]$CaSha256,[string]$IssuedSha256
)
$ErrorActionPreference='Stop'
function Test-SyntheticPrivateDirectory51([string]$Path) {
    $full=[IO.Path]::GetFullPath($Path)
    if ($Path -cnotmatch '\A[A-Za-z]:\\' -or -not [IO.Path]::IsPathRooted($Path) -or $full -cne $Path -or -not [IO.Directory]::Exists($full) -or ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($full))).DriveType -ne [IO.DriveType]::Fixed) { throw 'HOLD: directory' }
    $item=Get-Item -LiteralPath $full
    while ($null -ne $item) {
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'HOLD: reparse directory' }
        $item=$item.Parent
    }
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $allowed=@($sid,'S-1-5-18','S-1-5-32-544')
    $acl=Get-Acl -LiteralPath $full
    if (-not $acl.AreAccessRulesProtected -or $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid) { throw 'HOLD: directory ACL' }
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow -and $allowed -notcontains $rule.IdentityReference.Value) { throw 'HOLD: directory ACL' }
    }
    return $full
}
function Test-SyntheticPrivateFile51([string]$Path) {
    $item=Get-Item -LiteralPath $Path
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'HOLD: reparse file' }
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $allowed=@($sid,'S-1-5-18','S-1-5-32-544')
    $acl=Get-Acl -LiteralPath $Path
    if ($allowed -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value) { throw 'HOLD: file owner' }
    foreach ($rule in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq [Security.AccessControl.AccessControlType]::Allow -and $allowed -notcontains $rule.IdentityReference.Value) { throw 'HOLD: file ACL' }
    }
}

if (-not $TestOnly -or -not $PrivateFilesReviewed -or ($CreateLocalRequest -eq $AcceptLocalResponse) -or
    -not $Directory -or $RunId -cnotmatch '\A[0-9a-f]{32}\z' -or -not $Role) { Write-Output 'OFF'; exit 2 }
$stage='load'
try {
    & (Join-Path $PSScriptRoot 'client-win51.ps1') -LoadFixtureOnly
    $stage='acl'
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
        $stage='new-local-csr'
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
        $stage='issued-pin-chain'
        if ((Get-FileHash -LiteralPath $csr -Algorithm SHA256).Hash.ToLowerInvariant() -cne $CsrSha256 -or
            -not [SyntheticTransfer51]::VerifyIssued($ca,$CaSha256,$cer,$IssuedSha256,$subject)) { throw 'HOLD: issued cert chain' }
        # Only accept locally issued/pinned public response, never submit to a remote CA.
        $public=[Security.Cryptography.X509Certificates.X509Certificate2]::new($cer)
        $thumb=$public.Thumbprint.ToLowerInvariant()
        $public.Dispose()
        if (Test-Path -LiteralPath "Cert:\CurrentUser\My\$thumb") { throw 'HOLD: cert already installed' }
        $stage='accept-local-store'
        & $certreq -accept -user -q $cer | Out-Null
        $code=$LASTEXITCODE
        if ($code -ne 0) { $stage="certreq-accept-exit-$code"; throw 'HOLD: local accept' }
        $stage='installed-key-policy'
        if (-not [SyntheticTransfer51]::VerifyInstalled($ca,$CaSha256,$thumb,$IssuedSha256,$subject)) {
            $stage=[SyntheticTransfer51]::InstalledGate($ca,$CaSha256,$thumb,$IssuedSha256,$subject)
            throw 'HOLD: local store/key policy'
        }
        Write-Output "PUBLIC_CERT_THUMBPRINT=$thumb"
    }
} catch { Write-Output "HOLD: LOCAL_CERT_GATE_$stage"; exit 2 }
