$ErrorActionPreference='Stop'
if($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1){throw 'NOT WINDOWS POWERSHELL 5.1'}
$openssl=(Get-Command openssl.exe -ErrorAction SilentlyContinue)
if($null -eq $openssl){$openssl=Get-ChildItem 'C:\Program Files\Git' -Filter openssl.exe -Recurse -ErrorAction SilentlyContinue|Select-Object -First 1}
if($null -eq $openssl){throw 'OpenSSL missing'}
$exe=if($openssl.Source){$openssl.Source}else{$openssl.FullName}
$tmp=Join-Path $env:TEMP ('wokker-sealed-fixture-'+[Guid]::NewGuid().ToString('N'));New-Item -ItemType Directory -Path $tmp|Out-Null
function Hex([byte[]]$b){[BitConverter]::ToString($b).Replace('-','').ToLowerInvariant()}
function FromHex([string]$h){[byte[]]$b=@(0..(($h.Length/2)-1)|ForEach-Object{[Convert]::ToByte($h.Substring(2*$_,2),16)});return ,$b}
function Hash([byte[]]$b){$h=[Security.Cryptography.SHA256]::Create();try{Hex ($h.ComputeHash($b))}finally{$h.Dispose()}}
$prior='ab'*32;$transfer='cd'*32;$app=[Guid]::NewGuid().ToString()
$api='ABCDefgh1234ijklQRSTuvwx5678YZab';$secret='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopq='
$expect='e06a80715f21b972088e679456281a4c990079bd418c96ac70d1b55cb313990d'
function Read-Host {param([string]$Prompt,[switch]$AsSecureString);if(-not $AsSecureString){throw 'MISSING SECURE STRING'};ConvertTo-SecureString ($global:wokkerFixtureQueue.Dequeue()) -AsPlainText -Force}
try {
    $priv=Join-Path $tmp 'key.pem';$cipher=Join-Path $tmp 'cipher.bin';$plain=Join-Path $tmp 'plain.bin'
    $savedPreference=$ErrorActionPreference;$ErrorActionPreference='Continue'
    try { & $exe genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -pkeyopt rsa_keygen_pubexp:65537 -out $priv 2>$null;$rc=$LASTEXITCODE } finally {$ErrorActionPreference=$savedPreference}
    if($rc -ne 0){throw 'OPENSSL GEN'}
    $line=& $exe rsa -in $priv -noout -modulus
    if($LASTEXITCODE -ne 0 -or -not $line.StartsWith('Modulus=')){throw 'OPENSSL MOD'}
    $mod=FromHex $line.Substring(8)
    [byte[]]$pub=[Text.Encoding]::ASCII.GetBytes("wokker-rsa-oaep256-v1`0")+$mod+@(1,0,1)
    $kid=Hash $pub;$mod64=[Convert]::ToBase64String($mod)
    $file=Join-Path $PSScriptRoot 'owner-sealed-transfer-diagnostic-win.ps1'
    $global:wokkerFixtureQueue=New-Object 'System.Collections.Generic.Queue[string]'
    $global:wokkerFixtureQueue.Enqueue('  '+$api+'  ');$global:wokkerFixtureQueue.Enqueue($secret)
    $expires=[DateTimeOffset]::UtcNow.AddMinutes(10).ToString('o')
    $order=Hash ([Text.Encoding]::ASCII.GetBytes("wokker-sealed-public-v2`0"+(@($transfer,$kid,$mod64,$prior,$expect,$app,$expires) -join "`n")))
    $packet=& $file -TransferNonce $transfer -KeyId $kid -PublicModulus $mod64 -PriorNonce $prior -PriorProof $expect -AppId $app -ExpiresUtc $expires -PublicOrderSha $order
    if($packet -notmatch '^SEALED_PACKET [a-f0-9]{64} [A-Za-z0-9+/]{683}=$'){throw 'NO SEALED PACKET'}
    $parts=$packet.Split(' ');$bytes=[Convert]::FromBase64String($parts[2])
    if((Hash $bytes) -cne $parts[1] -or $bytes.Length -ne 512){throw 'BAD PACKET DIGEST'}
    [IO.File]::WriteAllBytes($cipher,$bytes)
    & $exe pkeyutl -decrypt -inkey $priv -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -pkeyopt rsa_mgf1_md:sha256 -in $cipher -out $plain
    if($LASTEXITCODE -ne 0){throw 'OPENSSL OAEP DECRYPT'}
    [byte[]]$expected=[Text.Encoding]::ASCII.GetBytes("wokker-iiko-transfer-v1`0")+(FromHex $transfer)+(FromHex $kid)+[Text.Encoding]::ASCII.GetBytes($app)+[Text.Encoding]::ASCII.GetBytes($api)+@(0,$secret.Length)+[Text.Encoding]::ASCII.GetBytes($secret)
    if((Hex ([IO.File]::ReadAllBytes($plain))) -cne (Hex $expected)){throw 'OPENSSL INTEROP MISMATCH'}
    $beforeCount=$global:wokkerFixtureQueue.Count
    $bad=& $file -TransferNonce ("ef"*32) -KeyId $kid -PublicModulus $mod64 -PriorNonce $prior -PriorProof $expect -AppId $app -ExpiresUtc $expires -PublicOrderSha $order
    if($bad -cne 'SEALED_TRANSFER_HOLD_NO_CIPHERTEXT' -or $global:wokkerFixtureQueue.Count -ne $beforeCount){throw 'ORDER PIN MUST FAIL BEFORE HIDDEN INPUT'}
    if($env:GITHUB_ACTIONS -eq 'true'){
        $fixture=Join-Path $env:RUNNER_TEMP 'wokker-cross-fixture';New-Item -ItemType Directory -Path $fixture -Force|Out-Null
        Copy-Item $priv (Join-Path $fixture 'synthetic-recipient.pem');Copy-Item $cipher (Join-Path $fixture 'synthetic-cipher.bin')
        [IO.File]::WriteAllText((Join-Path $fixture 'synthetic-expected-sha.txt'),(Hash $expected))
    }
    $global:wokkerFixtureQueue.Enqueue('WRONGfixturevalue123456789012345')
    $result=& $file -TransferNonce $transfer -KeyId $kid -PublicModulus $mod64 -PriorNonce $prior -PriorProof $expect -AppId $app -ExpiresUtc $expires -PublicOrderSha $order
    if($result -cne 'SEALED_TRANSFER_HOLD_NO_CIPHERTEXT'){throw 'PRIOR PROOF GATE'}
    Write-Output 'WINDOWS_POWERSHELL51_RSACNG_OAEP256_OPENSSL_DECRYPT_MATCH_NO_RAW_OK'
}finally{
    Remove-Variable wokkerFixtureQueue -Scope Global -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $tmp -Recurse -Force
}
