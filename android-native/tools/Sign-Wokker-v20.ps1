[CmdletBinding()]
param(
    [string]$Apk,
    [string]$PreviousApk
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# CI replaces only this placeholder after building the exact PR head.
$ExpectedSha256 = '__UNSIGNED_SHA256__'
$ExpectedName = 'Wokker-1.0.9-20-UNSIGNED-NO-FCM-CONFIG.apk'
$PreviousName = 'Wokker-1.0.8-19-FIREBASE-SIGNED.apk'
$PreviousSha = 'A8C06EB006F156C35EACF51DB9494CE7371BF044BA3D65F0F0EF41E10D7B59DD'
$cert = '8299465D221B8277655DB8303EE89CD8BDB5D22F8484EF7A388FB4AC356B0838'
$asset = 'assets/wokker-firebase.json'
if ($ExpectedSha256 -notmatch '^[A-Fa-f0-9]{64}$') { throw 'Use the script from the verified v20 CI artifact, not the repository template.' }
function Select-Input([string]$Path,[string]$Name,[string]$Title) {
    if (-not $Path) {
        $Path = @((Join-Path $PSScriptRoot $Name),(Join-Path (Join-Path $env:USERPROFILE 'Downloads') $Name)) |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
    if (-not $Path) {
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = $Title
        $dialog.Filter = 'APK files (*.apk)|*.apk'
        $dialog.InitialDirectory = Join-Path $env:USERPROFILE 'Downloads'
        try {
            if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'No APK selected.' }
            $Path = $dialog.FileName
        } finally { $dialog.Dispose() }
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'APK not found.' }
    return (Get-Item -LiteralPath $Path).FullName
}
function Require-Hash([string]$Path,[string]$Hash) {
    if ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ine $Hash) { throw 'APK checksum mismatch. Nothing signed.' }
}
$Apk = Select-Input $Apk $ExpectedName 'Select verified unsigned Wokker v20'
$PreviousApk = Select-Input $PreviousApk $PreviousName 'Select the original signed Wokker v19 (same APK as before)'
Require-Hash $Apk $ExpectedSha256
Require-Hash $PreviousApk $PreviousSha
$sdkRoot = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } elseif ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
$sdk = Join-Path $sdkRoot 'build-tools\35.0.0'
if (-not (Test-Path -LiteralPath (Join-Path $sdk 'apksigner.bat') -PathType Leaf)) { $sdk = Join-Path $sdkRoot 'build-tools\34.0.0' }
$ks = Join-Path $env:LOCALAPPDATA 'wokker-release.p12'
$aapt = Join-Path $sdk 'aapt.exe'
$apksigner = Join-Path $sdk 'apksigner.bat'
$zipalign = Join-Path $sdk 'zipalign.exe'
foreach ($file in @($ks,$aapt,$apksigner,$zipalign)) { if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Required local file not found: $file" } }
function Verify-Certificate([string]$Path) {
    $details = @(& $apksigner verify --verbose --print-certs $Path) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $details -notmatch "(?im)^Number of signers:\s*1\s*$" -or
        $details -notmatch "(?im)^Signer #1 certificate SHA-256 digest:\s*$cert\s*$" -or
        $details -notmatch '(?im)^Verified using v2 scheme.*:\s*true\s*$' -or
        $details -notmatch '(?im)^Verified using v3 scheme.*:\s*true\s*$') { throw 'Original Wokker signing certificate or APK signature mismatch. Do not install.' }
}
function Verify-Metadata([string]$Path,[string]$Code,[string]$VersionPattern) {
    $badging = @(& $aapt 'dump' 'badging' $Path) -join "`n"
    if ($LASTEXITCODE -ne 0 -or $badging -notmatch "(?m)^package: name='ru[.]wokker[.]nativepilot' versionCode='$Code' versionName='$VersionPattern'") { throw 'Different APK identity or version.' }
    $manifest = @(& $aapt 'dump' 'xmltree' $Path 'AndroidManifest.xml') -join "`n"
    if ($LASTEXITCODE -ne 0 -or $manifest -notmatch 'ru[.]wokker[.]nativepilot[.]update' -or
        $manifest -notmatch 'ru[.]wokker[.]nativepilot[.]ReleaseNotificationActivity' -or
        $manifest -notmatch 'ru[.]wokker[.]nativepilot[.]WorkNotificationActivity' -or
        $manifest -notmatch 'ru[.]wokker[.]nativepilot[.]FcmReleaseService' -or
        $manifest -notmatch 'https://wokkeruser[.]ru' -or
        $manifest -notmatch 'android[.]permission[.]POST_NOTIFICATIONS' -or
        $manifest -notmatch 'android[.]permission[.]REQUEST_INSTALL_PACKAGES' -or
        $manifest -match 'android:debuggable.*0xffffffff|android:sharedUserId|com.google.firebase.provider.FirebaseInitProvider') { throw 'Unexpected OTA or Firebase capability or manifest.' }
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
function Zip-Hashes([string]$Path) {
    $result = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    $zip = [IO.Compression.ZipFile]::OpenRead($Path)
    try {
        foreach ($entry in $zip.Entries) {
            if ($result.ContainsKey($entry.FullName)) { throw 'Duplicate ZIP entry. Nothing signed.' }
            $stream = $entry.Open()
            $sha = [Security.Cryptography.SHA256]::Create()
            try { $result.Add($entry.FullName,([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-','')) } finally { $sha.Dispose(); $stream.Dispose() }
        }
        return ,$result
    } finally { $zip.Dispose() }
}
function Assert-Preserved([string]$Path,$Before,[string]$AssetHash) {
    $after = Zip-Hashes $Path
    if ($after.Count -ne ($Before.Count + 1) -or -not $after.ContainsKey($asset) -or $after[$asset] -cne $AssetHash) { throw 'The packaged Firebase asset or ZIP inventory differs. Nothing signed.' }
    foreach ($entry in $Before.Keys) {
        if (-not $after.ContainsKey($entry) -or $after[$entry] -cne $Before[$entry]) { throw 'Original APK entry changed. Nothing signed.' }
    }
}
$root = Join-Path $env:LOCALAPPDATA 'Wokker-Android'
$dir = Join-Path $root ('v20-sign-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($dir)
$staged = Join-Path $dir 'input.apk'
$previous = Join-Path $dir 'previous.apk'
$aligned = Join-Path $dir 'aligned.apk'
$signed = Join-Path $dir 'Wokker-1.0.9-20-FIREBASE-SIGNED.apk'
$verified = $false
try {
    [IO.File]::Copy($Apk,$staged,$false)
    [IO.File]::Copy($PreviousApk,$previous,$false)
    Require-Hash $staged $ExpectedSha256
    Require-Hash $previous $PreviousSha
    Verify-Metadata $staged '20' '1[.]0[.]9'
    Verify-Metadata $previous '19' '1[.]0[.]8'
    Verify-Certificate $previous
    $before = Zip-Hashes $staged
    $oldHashes = Zip-Hashes $previous
    if ($before.ContainsKey($asset) -or -not $oldHashes.ContainsKey($asset)) { throw 'Expected no FCM asset in v20 and exactly one in verified v19.' }
    $oldZip = [IO.Compression.ZipFile]::OpenRead($previous)
    try {
        $entry = $oldZip.GetEntry($asset)
        if ($entry.Length -lt 1 -or $entry.Length -gt 4096) { throw 'Unexpected Firebase asset length.' }
        $zip = [IO.Compression.ZipFile]::Open($staged,[IO.Compression.ZipArchiveMode]::Update)
        try {
            $newEntry = $zip.CreateEntry($asset,[IO.Compression.CompressionLevel]::Optimal)
            $sourceStream = $entry.Open()
            $destStream = $newEntry.Open()
            try { $sourceStream.CopyTo($destStream) } finally { $destStream.Dispose(); $sourceStream.Dispose() }
        } finally { $zip.Dispose() }
    } finally { $oldZip.Dispose() }
    Assert-Preserved $staged $before ($oldHashes[$asset])
    & $zipalign -f 4 $staged $aligned
    if ($LASTEXITCODE -ne 0) { throw 'ZIP alignment failed. Nothing signed.' }
    & $zipalign -c 4 $aligned
    if ($LASTEXITCODE -ne 0) { throw 'Invalid ZIP alignment. Nothing signed.' }
    Assert-Preserved $aligned $before ($oldHashes[$asset])
    Verify-Metadata $aligned '20' '1[.]0[.]9'
    Write-Host 'Signing locally. Enter the existing Wokker keystore password only when prompted.'
    & $apksigner sign --ks $ks --ks-key-alias wokker --out $signed $aligned
    if ($LASTEXITCODE -ne 0) { throw 'Signing failed.' }
    Verify-Certificate $signed
    Verify-Metadata $signed '20' '1[.]0[.]9'
    & $zipalign -c 4 $signed
    if ($LASTEXITCODE -ne 0) { throw 'Signed APK alignment invalid. Do not install.' }
    $signedHashes = Zip-Hashes $signed
    foreach ($entry in $before.Keys) {
        if (-not $signedHashes.ContainsKey($entry) -or $signedHashes[$entry] -cne $before[$entry]) { throw 'Signed APK original payload mismatch.' }
    }
    if (-not $signedHashes.ContainsKey($asset) -or $signedHashes[$asset] -cne $oldHashes[$asset]) { throw 'Signed APK Firebase asset mismatch.' }
    $size = (Get-Item -LiteralPath $signed).Length
    if ($size -gt 4MB) { Write-Host 'APK exceeds previous OTA size limit. Local test only.' }
    $verified = $true
    Write-Host "SIGNED BYTES: $size"
    Write-Host "SIGNED APK: $signed"
    Write-Host ('SIGNED SHA256: ' + (Get-FileHash -LiteralPath $signed -Algorithm SHA256).Hash)
    Write-Host 'Original payload and Firebase asset preserved; current signing certificate verified.'
    Write-Host 'Nothing was installed, uploaded or published. Wait for authorization before installing.'
} finally {
    Remove-Item -LiteralPath $staged,$previous,$aligned -Force -ErrorAction SilentlyContinue
    if (-not $verified) { Remove-Item -LiteralPath $signed -Force -ErrorAction SilentlyContinue }
}
