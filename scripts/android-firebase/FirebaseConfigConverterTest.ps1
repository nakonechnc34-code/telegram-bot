$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'Convert-WokkerFirebaseConfig.ps1'
$dir = Join-Path $env:TEMP ('wokker-config-ci-' + [Guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($dir) | Out-Null
try {
    $inputPath = Join-Path $dir 'google-services.json'
    $outputPath = Join-Path $dir 'public.json'
    $appId = '1:123456789012:android:0123456789abcdef'
    $key = 'AIza' + ('a' * 35)
    function AndroidClient($packageName,$id) {
        @{
            client_info=@{ mobilesdk_app_id=$id; android_client_info=@{package_name=$packageName} }
            api_key=@(@{current_key=$key})
        }
    }
    $fixture = @{
        project_info=@{ project_number='123456789012'; project_id='wokker-ci-project' }
        client=@((AndroidClient 'ru.wokker.nativepilot.beta' $appId), (AndroidClient 'ru.wokker.nativepilot' $appId))
        configuration_version='1'
    }
    function WriteInput($content) {
        $raw = $content | ConvertTo-Json -Depth 12
        [IO.File]::WriteAllText($inputPath,$raw)
    }
    function ExpectRejected($dest) {
        $failed = $false
        try { & $script -Source $inputPath -Destination $dest | Out-Null }
        catch { $failed=$true }
        if (-not $failed) { throw 'An unsafe config was unexpectedly accepted.' }
    }
    WriteInput $fixture
    if (@(& $script -Source $inputPath -Destination $outputPath).Count -ne 0) {
        throw 'The converter must not print config values.'
    }
    $found = Get-Content -LiteralPath $outputPath -Raw | ConvertFrom-Json
    if (@($found.PSObject.Properties).Count -ne 4 -or $found.appId -cne $appId -or
        $found.projectId -cne 'wokker-ci-project' -or $found.senderId -cne '123456789012' -or
        $found.publicApiKey -cne $key) { throw 'Incorrect public fields.' }
    $initial = (Get-FileHash -LiteralPath $outputPath).Hash
    ExpectRejected $outputPath
    if ((Get-FileHash -LiteralPath $outputPath).Hash -ne $initial) { throw 'Existing file was overwritten.' }
    $rejected = Join-Path $dir 'must-not-exist.json'
    WriteInput @{type='service_account'; private_key='TEST-NOT-A-KEY'; project_id='wokker-ci-project'}
    ExpectRejected $rejected
    $fixture.client=@((AndroidClient 'RU.wokker.nativepilot' $appId))
    WriteInput $fixture
    ExpectRejected $rejected
    $fixture.client=@((AndroidClient 'ru.wokker.nativepilot' $appId),(AndroidClient 'ru.wokker.nativepilot' $appId))
    WriteInput $fixture
    ExpectRejected $rejected
    $fixture.client=@((AndroidClient 'ru.wokker.nativepilot' '1:123456789011:android:0123456789abcdef'))
    WriteInput $fixture
    ExpectRejected $rejected
    $fixture.client=@((AndroidClient 'ru.wokker.nativepilot' $appId))
    $fixture.client[0].private_key='TEST-NOT-A-KEY'
    WriteInput $fixture
    ExpectRejected $rejected
    if (Test-Path -LiteralPath $rejected) { throw 'An invalid input created a destination file.' }
    Write-Output 'Wokker public Android config conversion: synthetic tests passed.'
} finally {
    Remove-Item -LiteralPath $dir -Recurse -Force
}
