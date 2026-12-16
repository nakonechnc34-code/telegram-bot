# Windows PowerShell 5.1; run from the owner's trusted terminal.
[CmdletBinding()]
param(
    [string]$SdkRoot,
    [string]$JdkRoot,
    [string]$OutputRoot,
    [switch]$Sign,
    [string]$KeyStore,
    [string]$Alias,
    [string]$ExpectedCertificate
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$revision = '45b3b40fd188d9d98201f696a36c5618ae3df2a6'
$package = 'ru.wokker.nativepilot'
$origin = 'https://wokkeruser.ru'
function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Tool failed ($LASTEXITCODE): $Exe" }
}
function Capture([string]$Exe, [string[]]$Arguments) {
    $out = @(& $Exe @Arguments)
    if ($LASTEXITCODE -ne 0) { throw "Tool failed ($LASTEXITCODE): $Exe" }
    return $out -join "`n"
}
function Require([string]$File) {
    if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { throw "Missing required file: $File" }
    return (Get-Item -LiteralPath $File).FullName
}
if (-not $SdkRoot) {
    $SdkRoot = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } elseif ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
}
if (-not $JdkRoot) {
    $JdkRoot = $env:JAVA_HOME
    if (-not $JdkRoot) { $JdkRoot = Split-Path (Split-Path (Get-Command javac.exe -ErrorAction Stop).Source -Parent) -Parent }
}
$env:JAVA_HOME = (Get-Item -LiteralPath $JdkRoot).FullName
$env:Path = (Join-Path $env:JAVA_HOME 'bin') + ';' + $env:Path
$javac = Require (Join-Path $env:JAVA_HOME 'bin\javac.exe')
$jar = Require (Join-Path $env:JAVA_HOME 'bin\jar.exe')
if ((Capture $javac @('-version')) -notmatch '^javac 21(?:\.|\s|$)') { throw 'Set -JdkRoot to a JDK 21, not a JRE.' }
$platform = Require (Join-Path $SdkRoot 'platforms\android-35\android.jar')
$tools = Join-Path $SdkRoot 'build-tools\35.0.0'
$aapt2 = Require (Join-Path $tools 'aapt2.exe')
$aapt = Require (Join-Path $tools 'aapt.exe')
$d8 = Require (Join-Path $tools 'd8.bat')
$zipalign = Require (Join-Path $tools 'zipalign.exe')
if ($Sign) {
    if (-not $Alias -or $ExpectedCertificate -notmatch '^[a-fA-F0-9]{64}$') { throw 'Signing requires a literal key alias and the independently verified certificate SHA-256.' }
    $KeyStore = Require $KeyStore
    $apksigner = Require (Join-Path $tools 'apksigner.bat')
    if ([Console]::IsInputRedirected) { throw 'Run signing from a human-operated terminal. Password entry is interactive only.' }
}
if (-not $OutputRoot) { $OutputRoot = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Wokker-Android' }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
$bundle = Join-Path $OutputRoot (('candidate-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-' + [Guid]::NewGuid().ToString('N')))
[void](New-Item -ItemType Directory -Path $bundle)
$work = Join-Path $bundle '_build'
[void](New-Item -ItemType Directory -Path $work)
$archive = Join-Path $work 'source.zip'
$url = 'https://codeload.github.com/nakonechnc34-code/telegram-bot/zip/' + $revision
$previousProtocol = [Net.ServicePointManager]::SecurityProtocol
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $url -MaximumRedirection 0 -OutFile $archive
} finally {
    [Net.ServicePointManager]::SecurityProtocol = $previousProtocol
}
$sourceDigest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
Expand-Archive -LiteralPath $archive -DestinationPath $work
$native = Join-Path $work ("telegram-bot-$revision\android-native")
[void](Require (Join-Path $native 'build.sh'))
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$utf8 = New-Object Text.UTF8Encoding($false)
$report = @()
Push-Location -LiteralPath $native
try {
    foreach ($code in @(7,8)) {
        $version = if ($code -eq 7) { '0.1.6-leadership-candidate' } else { '0.1.7-leadership-candidate' }
        $b = "build-$code"
        [void](New-Item -ItemType Directory -Path "$b\classes","$b\dex" -Force)
        Run $aapt2 @('compile','--dir','res','-o',"$b/res.zip")
        $manifest = [IO.File]::ReadAllText((Join-Path $native 'AndroidManifest.xml'))
        $manifest = $manifest.Replace('<application ', "<uses-permission android:name=`"android.permission.REQUEST_INSTALL_PACKAGES`"/>`n<queries><intent><action android:name=`"android.intent.action.INSTALL_PACKAGE`"/><data android:scheme=`"content`"/></intent></queries>`n<application ")
        $manifest = $manifest.Replace('<activity ', "<meta-data android:name=`"wokker.updates.origin`" android:value=`"$origin`"/>`n<provider android:name=`".UpdateProvider`" android:authorities=`"$package.update`" android:exported=`"false`" android:grantUriPermissions=`"true`"/>`n<activity ")
        [void]([xml]$manifest)
        [IO.File]::WriteAllText((Join-Path $native "$b\AndroidManifest.xml"),$manifest,$utf8)
        Run $aapt2 @('link','--replace-version','--version-code',"$code",'--version-name',$version,'-I',$platform,'--manifest',"$b/AndroidManifest.xml",'--java',$b,'-o',"$b/base.apk","$b/res.zip")
        $sources = @(Get-ChildItem -LiteralPath @('src',"$b\ru") -File -Recurse -Filter '*.java')
        if (-not $sources.Count) { throw 'No Java sources found.' }
        $sourceArgs = (($sources | ForEach-Object { '"' + $_.FullName.Substring($native.Length + 1).Replace('\','/') + '"' }) -join "`r`n")
        [IO.File]::WriteAllText((Join-Path $native "$b\javac.args"),$sourceArgs,$utf8)
        Run $javac @('--release','8','-encoding','UTF-8','-classpath',$platform,'-d',"$b/classes","@$b/javac.args")
        Run $jar @('cf',"$b/classes.jar",'-C',"$b/classes",'.')
        Run $d8 @('--min-api','26','--lib',$platform,'--output',"$b/dex","$b/classes.jar")
        $dex = Require (Join-Path $native "$b\dex\classes.dex")
        if (@(Get-ChildItem -LiteralPath "$b\dex" -Filter '*.dex').Count -ne 1) { throw 'Expected exactly one DEX.' }
        $zip = [IO.Compression.ZipFile]::Open((Join-Path $native "$b\base.apk"),[IO.Compression.ZipArchiveMode]::Update)
        try { [void]([IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$dex,'classes.dex')) } finally { $zip.Dispose() }
        $unsigned = Join-Path $bundle "Wokker-$code-UNSIGNED.apk"
        Run $zipalign @('-P','16','-f','4',"$b/base.apk",$unsigned)
        Run $zipalign @('-c','-P','16','4',$unsigned)
        $badging = Capture $aapt @('dump','badging',$unsigned)
        if ($badging -notmatch "(?m)^package: name='ru\.wokker\.nativepilot' versionCode='$code' versionName='$version'") { throw 'Unexpected app ID or version.' }
        $permissions = Capture $aapt @('dump','permissions',$unsigned)
        if ($permissions -notmatch 'android\.permission\.REQUEST_INSTALL_PACKAGES') { throw 'Updater permission not found.' }
        $tree = Capture $aapt @('dump','xmltree',$unsigned,'AndroidManifest.xml')
        if ($tree -notmatch [regex]::Escape($origin) -or $tree -notmatch 'ru\.wokker\.nativepilot\.update') { throw 'Updater origin/provider not found.' }
        $rows = [ordered]@{VersionCode=$code; VersionName=$version; UnsignedPath=$unsigned; UnsignedSHA256=(Get-FileHash -LiteralPath $unsigned -Algorithm SHA256).Hash}
        if ($Sign) {
            $signed = Join-Path $bundle "Wokker-$code-SIGNED.apk"
            Run $apksigner @('sign','--ks',$KeyStore,'--ks-key-alias',$Alias,'--out',$signed,$unsigned)
            Run $zipalign @('-c','-P','16','4',$signed)
            $verified = Capture $apksigner @('verify','--verbose','--print-certs',$signed)
            $digests = [regex]::Matches($verified,'(?im)^Signer #\d+ certificate SHA-256 digest:\s*([a-f0-9]{64})\s*$')
            if ($digests.Count -ne 1 -or $digests[0].Groups[1].Value.ToUpperInvariant() -cne $ExpectedCertificate.ToUpperInvariant()) { throw 'Signer mismatch.' }
            $rows['SignedPath']=$signed
            $rows['SignedSHA256']=(Get-FileHash -LiteralPath $signed -Algorithm SHA256).Hash
        }
        $report += [pscustomobject]$rows
    }
} finally {
    Pop-Location
}
$result = [pscustomobject]@{SourceCommit=$revision; SourceArchiveSHA256=$sourceDigest; Package=$package; Origin=$origin; Signed=[bool]$Sign; Files=$report}
$result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $bundle 'verification.json') -Encoding UTF8
$result | ConvertTo-Json -Depth 6
Write-Host "Private local candidate files: $bundle. Nothing was published."
