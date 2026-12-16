[CmdletBinding()]
param(
    [string]$FirebaseJson,
    [string]$SdkRoot,
    [string]$JdkRoot,
    [string]$OutputRoot,
    [switch]$SelfTest
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$sourceCommit = '96f2f776e64da61690fb0913c3fdf081ba50827f'
$sourceSha256 = 'ae0ce458166134169a6ad58073c4b974083c0b9b34a9c3700fbb4c940de17eea'
$converterCommit = 'f81b3fbfcbd5375cfec1df656538d984a104d586'
$converterSha256 = '2eb9a912595da860ad05580096ba7b5d3ead59bdc0c5c8380975a36eb9282e8f'
$gradleSha256 = 'd725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab'
function Require-File([string]$File, [string]$Failure) {
    if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { throw $Failure }
    return (Get-Item -LiteralPath $File -Force).FullName
}
function Capture-Tool([string]$Exe, [string[]]$Arguments) {
    $lines = @(& $Exe @Arguments)
    if ($LASTEXITCODE -ne 0) { throw "Tool failed: $([IO.Path]::GetFileName($Exe))" }
    return $lines -join "`n"
}
function Assert-Digest([string]$File,[string]$Expected,[string]$Label) {
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ine $Expected) {
        throw "SHA-256 mismatch for $Label. Nothing was run from that download."
    }
}
function Assert-Metadata([string]$Badging,[string]$Manifest,[string]$Permissions) {
    if ($Badging -cnotmatch "(?m)^package: name='ru[.]wokker[.]nativepilot' versionCode='9' versionName='0[.]1[.]9-pilot'" -or
        $Badging -cnotmatch "(?m)^application-label:'Wokker'\s*$" -or
        $Manifest -cnotmatch 'ru[.]wokker[.]nativepilot[.]update' -or
        $Manifest -cnotmatch '(?m)android:name[^\r\n]*"wokker[.]updates[.]origin"[^\r\n]*\r?\n[^\r\n]*android:value[^\r\n]*"https://wokkeruser[.]ru"' -or
        $Permissions -cnotmatch 'android[.]permission[.]REQUEST_INSTALL_PACKAGES' -or
        $Permissions -cnotmatch 'android[.]permission[.]POST_NOTIFICATIONS') {
        throw 'APK metadata differs from the pinned Wokker v9 candidate.'
    }
}
if ($SelfTest) {
    $badging = "package: name='ru.wokker.nativepilot' versionCode='9' versionName='0.1.9-pilot'`napplication-label:'Wokker'"
    $manifest = 'ru.wokker.nativepilot.update' + "`n" + 'A: android:name="wokker.updates.origin"' + "`n" +
        'A: android:value="https://wokkeruser.ru"'
    $perms='android.permission.REQUEST_INSTALL_PACKAGES android.permission.POST_NOTIFICATIONS'
    Assert-Metadata $badging $manifest $perms
    foreach ($bad in @(
        @($badging.Replace("versionCode='9'","versionCode='8'"),$manifest,$perms),
        @($badging.Replace('ru.wokker.nativepilot','ru.wokker.nativepilot.demo'),$manifest,$perms),
        @($badging,$manifest.Replace('https://wokkeruser.ru','https://invalid.example'),$perms),
        @($badging,$manifest,$perms.Replace('POST_NOTIFICATIONS','INTERNET'))
    )) {
        $rejected = $false
        try { Assert-Metadata $bad[0] $bad[1] $bad[2] } catch { $rejected = $true }
        if (-not $rejected) { throw 'Synthetic bad APK metadata was accepted.' }
    }
    Write-Output 'Synthetic PowerShell metadata checks passed (no build and no network).'
    return
}
if (-not $FirebaseJson) { $FirebaseJson = Join-Path $env:USERPROFILE 'Downloads\google-services.json' }
$FirebaseJson=Require-File $FirebaseJson 'No google-services.json in Downloads. Supply its exact local path with -FirebaseJson.'
if (-not $SdkRoot) {
    $SdkRoot = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } elseif ($env:ANDROID_HOME) {
        $env:ANDROID_HOME
    } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
}
$SdkRoot = [IO.Path]::GetFullPath($SdkRoot)
[void](Require-File (Join-Path $SdkRoot 'platforms\android-35\android.jar') 'SDK Android Platform 35 is missing. Install it through the existing Android SDK Manager, or pass -SdkRoot.')
$aapt = Require-File (Join-Path $SdkRoot 'build-tools\34.0.0\aapt.exe') 'Android SDK Build-Tools 34.0.0 is missing. This project requires it in addition to any newer Build-Tools.'
$apksigner = Require-File (Join-Path $SdkRoot 'build-tools\34.0.0\apksigner.bat') 'apksigner from Android SDK Build-Tools 34.0.0 is missing.'
if (-not $JdkRoot) {
    if ($env:JAVA_HOME -and (Test-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin\javac.exe'))) {
        $JdkRoot=$env:JAVA_HOME
    } else {
        $javaCommand=Get-Command javac.exe -CommandType Application -ErrorAction SilentlyContinue
        if ($javaCommand) { $JdkRoot=Split-Path (Split-Path $javaCommand.Source -Parent) -Parent }
        else { $JdkRoot=Join-Path $env:ProgramFiles 'Android\Android Studio\jbr' }
    }
}
$JdkRoot=[IO.Path]::GetFullPath($JdkRoot)
$javac = Require-File (Join-Path $JdkRoot 'bin\javac.exe') 'JDK 17 or 21 was not found. Point -JdkRoot to the existing JDK, not a JRE.'
$version=Capture-Tool $javac @('-version')
if ($version -notmatch '(?m)^javac (17|21)(?:[.\s]|$)') { throw 'This helper accepts JDK 17 (CI) or the previous Windows candidate JDK 21.' }
if (-not $OutputRoot) { $OutputRoot=Join-Path $env:LOCALAPPDATA 'Wokker-Android' }
$OutputRoot=[IO.Path]::GetFullPath($OutputRoot)
if ($OutputRoot.StartsWith('\\',[StringComparison]::Ordinal)) { throw 'Use a private local disk, not a network output path.' }
[void][IO.Directory]::CreateDirectory($OutputRoot)
$tag=[Guid]::NewGuid().ToString('N')
$temp=Join-Path $OutputRoot ('.wokker-v9-build-'+$tag)
[void][IO.Directory]::CreateDirectory($temp)
$previousTls=[Net.ServicePointManager]::SecurityProtocol
$previous=@{ JAVA_HOME=$env:JAVA_HOME; ANDROID_HOME=$env:ANDROID_HOME; ANDROID_SDK_ROOT=$env:ANDROID_SDK_ROOT;
    GRADLE_USER_HOME=$env:GRADLE_USER_HOME; Path=$env:Path }
try {
    [Net.ServicePointManager]::SecurityProtocol=$previousTls -bor [Net.SecurityProtocolType]::Tls12
    $env:JAVA_HOME=$JdkRoot
    $env:ANDROID_HOME=$SdkRoot
    $env:ANDROID_SDK_ROOT=$SdkRoot
    $env:GRADLE_USER_HOME=Join-Path $temp 'gradle-cache'
    $env:Path=(Join-Path $JdkRoot 'bin')+';'+$env:Path
    $converter=Join-Path $temp 'Convert-WokkerFirebaseConfig.ps1'
    $converterUrl='https://raw.githubusercontent.com/nakonechnc34-code/telegram-bot/'+$converterCommit+'/scripts/android-firebase/Convert-WokkerFirebaseConfig.ps1'
    Invoke-WebRequest -UseBasicParsing -Uri $converterUrl -MaximumRedirection 0 -OutFile $converter
    Assert-Digest $converter $converterSha256 'Firebase public config converter'
    $public=Join-Path $temp 'wokker-firebase-public.json'
    # Downloaded script is executed only after exact source-byte verification.
    Unblock-File -LiteralPath $converter
    & $converter -Source $FirebaseJson -Destination $public
    $zip=Join-Path $temp 'source.zip'
    Invoke-WebRequest -UseBasicParsing -Uri ('https://codeload.github.com/nakonechnc34-code/telegram-bot/zip/'+$sourceCommit) -MaximumRedirection 0 -OutFile $zip
    Assert-Digest $zip $sourceSha256 'Wokker #397 source archive'
    Expand-Archive -LiteralPath $zip -DestinationPath $temp
    $project=Join-Path $temp ('telegram-bot-'+$sourceCommit+'\android-native\fcm-production')
    [void](Require-File (Join-Path $project 'build.gradle') 'The pinned archive does not contain the Android build.')
    $gradle=$null
    $pathGradle=Get-Command gradle.bat -CommandType Application -ErrorAction SilentlyContinue
    if ($pathGradle) {
        try {
            if ((Capture-Tool $pathGradle.Source @('--version')) -match '(?m)^Gradle 8\.9\s*$') { $gradle=$pathGradle.Source }
        } catch { $gradle=$null }
    }
    if (-not $gradle) {
        $gradleZip=Join-Path $temp 'gradle-8.9-bin.zip'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://downloads.gradle.org/distributions/gradle-8.9-bin.zip' -MaximumRedirection 4 -OutFile $gradleZip
        Assert-Digest $gradleZip $gradleSha256 'official Gradle 8.9 binary distribution'
        Expand-Archive -LiteralPath $gradleZip -DestinationPath $temp
        $gradle=Require-File (Join-Path $temp 'gradle-8.9\bin\gradle.bat') 'Pinned Gradle 8.9 extraction failed.'
    }
    if ((Capture-Tool $gradle @('--version')) -notmatch '(?m)^Gradle 8\.9\s*$') { throw 'Expected Gradle 8.9.' }
    & $gradle '--no-daemon' '--console=plain' '-p' $project 'assembleRelease' "-PwokkerFirebasePublicConfig=$public" '-PwokkerAndroidVersionCode=9' '-PwokkerAndroidVersionName=0.1.9-pilot'
    if ($LASTEXITCODE -ne 0) { throw 'APK compilation did not finish. No APK copied.' }
    $produced=@(Get-ChildItem -LiteralPath (Join-Path $project 'build\outputs\apk\release') -File -Filter '*-unsigned.apk')
    if ($produced.Count -ne 1) { throw 'Expected exactly one unsigned release APK.' }
    $apk=$produced[0].FullName
    Assert-Metadata (Capture-Tool $aapt @('dump','badging',$apk)) (Capture-Tool $aapt @('dump','xmltree',$apk,'AndroidManifest.xml')) (Capture-Tool $aapt @('dump','permissions',$apk))
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $entries=[IO.Compression.ZipFile]::OpenRead($apk)
    try {
        if ($null -eq $entries.GetEntry('assets/wokker-firebase.json') -or
            $null -ne $entries.GetEntry('assets/google-services.json')) { throw 'APK public config packaging mismatch.' }
    } finally { $entries.Dispose() }
    $previousError=$ErrorActionPreference
    try {
        $ErrorActionPreference='Continue'
        & $apksigner 'verify' $apk *> $null
        $verifyExit=$LASTEXITCODE
    } finally { $ErrorActionPreference=$previousError }
    if ($verifyExit -eq 0) { throw 'Expected an unsigned APK; refusing to return a signed file.' }
    $result=Join-Path $OutputRoot ('candidate-'+[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')+'-'+$tag)
    [void][IO.Directory]::CreateDirectory($result)
    $saved=Join-Path $result 'Wokker-v9-UNSIGNED.apk'
    [IO.File]::Copy($apk,$saved,$false)
    Write-Output "Private unsigned candidate: $saved"
    Write-Output "SHA-256: $((Get-FileHash -LiteralPath $saved -Algorithm SHA256).Hash)"
    Write-Output 'No signing, installation, release, configuration publication, or push was attempted.'
} finally {
    [Net.ServicePointManager]::SecurityProtocol=$previousTls
    foreach ($name in $previous.Keys) { [Environment]::SetEnvironmentVariable($name,$previous[$name],'Process') }
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
