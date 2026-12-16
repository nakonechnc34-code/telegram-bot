[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Destination
)
$ErrorActionPreference = 'Stop'
$package = 'ru.wokker.nativepilot'
try {
    $info = Get-Item -LiteralPath $Source -Force
    if ($info.PSIsContainer -or $info.Length -lt 2 -or $info.Length -gt 524288) {
        throw 'bad numeric size'
    }
    $raw = [IO.File]::ReadAllText($info.FullName)
    if ($raw -match '(?i)"(?:private_key|private_key_id|client_secret|client_email|refresh_token|access_token|service_account_impersonation_url|subject_token_type|credential_source|workforce_pool_user_project|token_uri)"\s*:') {
        throw 'not public android config'
    }
    $document = ConvertFrom-Json -InputObject $raw -ErrorAction Stop
    if ($document -isnot [PSCustomObject] -or $null -ne $document.PSObject.Properties['type']) {
        throw 'unsupported root'
    }
    $clients = @($document.client | Where-Object {
        $_.client_info.android_client_info.package_name -is [string] -and
        [string]::Equals($_.client_info.android_client_info.package_name, $package, [StringComparison]::Ordinal)
    })
    if ($clients.Count -ne 1) { throw 'wrong package or multiple Android clients' }
    $client = $clients[0]
    $keys = @($client.api_key | Where-Object {
        $_.current_key -is [string] -and $_.current_key -cmatch '^AIza[A-Za-z0-9_-]{35}$'
    })
    if ($keys.Count -ne 1) { throw 'ambiguous public API key' }
    $sender = $document.project_info.project_number
    $project = $document.project_info.project_id
    $app = $client.client_info.mobilesdk_app_id
    if ($sender -isnot [string] -or $sender -cnotmatch '^[0-9]{6,20}$' -or
        $project -isnot [string] -or $project -cnotmatch '^[a-z][a-z0-9-]{4,28}[a-z0-9]$' -or
        $app -isnot [string] -or $app -cnotmatch '^1:[0-9]{6,20}:android:[a-fA-F0-9]{8,64}$' -or
        -not $app.StartsWith("1:${sender}:android:", [StringComparison]::Ordinal)) {
        throw 'invalid public format'
    }
    $output = [ordered]@{
        appId = $app
        projectId = $project
        senderId = $sender
        publicApiKey = $keys[0].current_key
    } | ConvertTo-Json -Compress
    $outPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
    $data = ([Text.UTF8Encoding]::new($false)).GetBytes($output)
    $stream = [IO.File]::Open($outPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $stream.Write($data, 0, $data.Length)
    } finally {
        $stream.Dispose()
    }
} catch {
    throw 'Не удалось создать публичный конфиг Wokker. Нужен обычный Android google-services.json для ru.wokker.nativepilot и новый выходной файл. Учётные данные сервера не принимаются.'
}
