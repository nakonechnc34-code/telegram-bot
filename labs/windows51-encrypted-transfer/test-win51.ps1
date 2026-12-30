#requires -Version 5.1
$ErrorActionPreference='Stop'
if ($PSVersionTable.PSVersion.Major -ne 5) { throw 'PS5.1 required' }
$dir=Join-Path $env:RUNNER_TEMP ("wokker-win51-fixture-"+[Guid]::NewGuid().ToString('N'))
$run=[Guid]::NewGuid().ToString('N')
$scriptRoot=$PSScriptRoot
$openssl=(Get-Command openssl.exe -ErrorAction SilentlyContinue).Source
if (-not $openssl) { $openssl=Join-Path $env:ProgramFiles 'Git\usr\bin\openssl.exe' }
if (-not (Test-Path -LiteralPath $openssl)) { throw 'CI OpenSSL missing' }
$python=(Get-Command python.exe).Source
$ps=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$procs=@()
$thumbs=@()
$roles=@('writer','reader')
$roleThumb=@{}
$ownedKeyNames=@{}
function TrustSnapshot { return (@('Cert:\CurrentUser\Root','Cert:\CurrentUser\CA','Cert:\LocalMachine\Root','Cert:\LocalMachine\CA','Cert:\CurrentUser\TrustedPeople','Cert:\LocalMachine\TrustedPeople') | ForEach-Object { $store=$_; Get-ChildItem $store | ForEach-Object { $store+'|'+$_.Thumbprint } } | Sort-Object) -join ';' }
$trustBefore=TrustSnapshot
function Assert([bool]$ok,[string]$message) { if (-not $ok) { throw $message } }
function New-Private([string]$path) {
    New-Item -ItemType Directory -Path $path | Out-Null
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl=New-Object Security.AccessControl.DirectorySecurity
    $acl.SetOwner($sid); $acl.SetAccessRuleProtection($true,$false)
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
    Set-Acl -LiteralPath $path -AclObject $acl
    return $path
}
function Hash([string]$path) { return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() }
function OpenSsl([string[]]$Arguments) {
    $old=$ErrorActionPreference
    try {
        $ErrorActionPreference='Continue'
        & $openssl @Arguments 2>$null
        if ($LASTEXITCODE -ne 0) { throw "synthetic OpenSSL failed: $($Arguments[0])" }
    } finally { $ErrorActionPreference=$old }
}
function Invoke-Child([string]$file,[string[]]$Arguments,[bool]$success) {
    $out=& $ps -NoProfile -NonInteractive -File $file @Arguments
    $code=$LASTEXITCODE
    if (($success -and $code -ne 0) -or (-not $success -and $code -eq 0)) { throw "child result unexpected: $code $out" }
    return ($out -join [Environment]::NewLine)
}
function Start-Fixture([string]$folder) {
    $fixture=Join-Path $scriptRoot 'fixture.py'
    $p=Start-Process -FilePath $python -ArgumentList @('-B',('"'+$fixture+'"'),('"'+$folder+'"')) -PassThru -WindowStyle Hidden
    $script:procs+=@($p)
    $ready=Join-Path $folder 'ready.json'
    for ($i=0;$i -lt 100;$i++) {
        if (Test-Path -LiteralPath $ready) { return (Get-Content -LiteralPath $ready -Raw | ConvertFrom-Json).port }
        if ($p.HasExited) { throw 'fixture exited before readiness' }
        Start-Sleep -Milliseconds 50
    }
    throw 'fixture readiness timeout'
}
function New-ClientDir([string]$name) {
    $path=New-Private (Join-Path $dir $name)
    Copy-Item -LiteralPath (Join-Path $caDir 'ca.cer') -Destination (Join-Path $path 'ca.cer')
    Copy-Item -LiteralPath (Join-Path $caDir 'archive.enc') -Destination (Join-Path $path 'archive.enc')
    return $path
}
function Call-Client([string]$path,[string]$action,[int]$port,[string]$serverPin,[string]$clientPin,[string]$thumb,[bool]$success) {
    $commandArgs=@('-TestOnly','-LocalFixture','-PrivateFilesReviewed',("-"+$action),'-Directory',$path,'-ServerIp','127.0.0.1','-Port',"$port",'-ExpiresUnix',"$([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()+100)",'-RunId',$run,'-ArtifactSize',"$size",'-ArtifactSha256',$digest,'-CaSha256',$caPin,'-ServerSha256',$serverPin,'-ClientSha256',$clientPin,'-ClientThumbprint',$thumb)
    return Invoke-Child (Join-Path $scriptRoot 'client-win51.ps1') $commandArgs $success
}
try {
    & (Join-Path $scriptRoot 'client-win51.ps1') -LoadFixtureOnly
    Assert ($null -ne ('SyntheticTransfer51' -as [type])) 'C# fixture type missing'
    New-Private $dir | Out-Null
    $caDir=New-Private (Join-Path $dir 'ca')
    Push-Location $caDir
    try {
        OpenSsl @('req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=synthetic-fixture-ca','-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,keyCertSign,cRLSign','-keyout','ca.key','-out','ca.pem')
        OpenSsl @('x509','-in','ca.pem','-outform','DER','-out','ca.cer')
        OpenSsl @('req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=synthetic-recipient','-keyout','recipient.key','-out','recipient.pem')
        [IO.File]::WriteAllText((Join-Path $caDir 'generated.txt'),('SYNTHETIC GENERATED DATA ONLY '+[Environment]::NewLine)*8000)
        OpenSsl @('cms','-encrypt','-aes-256-gcm','-binary','-in','generated.txt','-outform','DER','-out','archive.enc','recipient.pem')
        $digest=Hash (Join-Path $caDir 'archive.enc')
        $size=(Get-Item -LiteralPath (Join-Path $caDir 'archive.enc')).Length
        $caPin=Hash (Join-Path $caDir 'ca.cer')
        foreach ($name in @('server','wrong-san')) {
            OpenSsl @('req','-new','-newkey','rsa:2048','-nodes','-subj',("/CN="+$name),'-keyout',("$name.key"),'-out',("$name.csr"))
            $ip=if ($name -eq 'server') {'127.0.0.1'} else {'127.0.0.2'}
            [IO.File]::WriteAllLines((Join-Path $caDir 'server.ext'),@('basicConstraints=critical,CA:FALSE','extendedKeyUsage=serverAuth',("subjectAltName=IP:"+$ip),'keyUsage=critical,digitalSignature,keyEncipherment'))
            OpenSsl @('x509','-req','-in',("$name.csr"),'-CA','ca.pem','-CAkey','ca.key','-CAcreateserial','-days','1','-extfile','server.ext','-out',("$name.pem"))
            OpenSsl @('x509','-in',("$name.pem"),'-outform','DER','-out',("$name.cer"))
        }
        $serverPin=Hash (Join-Path $caDir 'server.cer')
        $wrongSanPin=Hash (Join-Path $caDir 'wrong-san.cer')
        $rolePins=@{}
        foreach ($role in $roles) {
            $local=New-ClientDir $role
            $common=@('-TestOnly','-PrivateFilesReviewed','-Directory',$local,'-RunId',$run,'-Role',$role)
            $out=Invoke-Child (Join-Path $scriptRoot 'certreq-win51.ps1') ($common+@('-CreateLocalRequest')) $true
            Assert ($out -match '^PUBLIC_CSR_SHA256=([0-9a-f]{64})$') "CSR result invalid $out"
            $csrPin=$Matches[1]
            $subject="CN=wokker-synthetic-$run-$role"
            $pending=@(Get-ChildItem 'Cert:\CurrentUser\Request' | Where-Object {$_.Subject -ceq $subject})
            Assert ($pending.Count -eq 1) 'exact pending request not found'
            $rsa=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($pending[0])
            try {
                Assert ($rsa -is [Security.Cryptography.RSACng]) 'pending key is not CNG'
                $ownedKeyNames[$role]=$rsa.Key.KeyName
                Assert (-not [string]::IsNullOrWhiteSpace($ownedKeyNames[$role])) 'pending key not persisted'
            } finally { if ($null -ne $rsa) { $rsa.Dispose() } }
            [IO.File]::WriteAllLines((Join-Path $caDir 'client.ext'),@('basicConstraints=critical,CA:FALSE','extendedKeyUsage=clientAuth','keyUsage=critical,digitalSignature,keyEncipherment'))
            $req=Join-Path $local "$role.req"; $cer=Join-Path $local "$role.cer"
            OpenSsl @('req','-in',$req,'-verify','-noout')
            OpenSsl @('x509','-req','-in',$req,'-CA','ca.pem','-CAkey','ca.key','-CAcreateserial','-days','1','-extfile','client.ext','-outform','DER','-out',$cer)
            $pin=Hash $cer
            $public=[Security.Cryptography.X509Certificates.X509Certificate2]::new($cer)
            $thumb=$public.Thumbprint.ToLowerInvariant(); $public.Dispose(); $thumbs+=@($thumb)
            # Wrong issued pin must HOLD before cert store installation.
            $bad=Invoke-Child (Join-Path $scriptRoot 'certreq-win51.ps1') ($common+@('-AssociateLocalResponse','-CsrSha256',$csrPin,'-CaSha256',$caPin,'-IssuedSha256',('0'*64))) $false
            Assert (-not (Test-Path -LiteralPath "Cert:\CurrentUser\My\$thumb")) 'wrong issued pin installed'
            # Independently signed but wrong public key with same subject is not the local CSR.
            $original=[IO.File]::ReadAllBytes($req)
            $wrong=Join-Path $caDir ("wrong-"+$role+".req")
            OpenSsl @('req','-new','-key','server.key','-subj',("/CN=wokker-synthetic-$run-$role"),'-out',$wrong)
            try {
                [IO.File]::WriteAllBytes($req,[IO.File]::ReadAllBytes($wrong))
                $bad=Invoke-Child (Join-Path $scriptRoot 'certreq-win51.ps1') ($common+@('-AssociateLocalResponse','-CsrSha256',(Hash $req),'-CaSha256',$caPin,'-IssuedSha256',$pin)) $false
                Assert ($bad -like 'HOLD: ASSOCIATION_signed-csr-key-match*') "wrong signed CSR did not reach exact key gate: $bad"
                Assert (-not (Test-Path -LiteralPath "Cert:\CurrentUser\My\$thumb")) 'wrong CSR installed'
            } finally { [IO.File]::WriteAllBytes($req,$original) }
            $out=Invoke-Child (Join-Path $scriptRoot 'certreq-win51.ps1') ($common+@('-AssociateLocalResponse','-CsrSha256',$csrPin,'-CaSha256',$caPin,'-IssuedSha256',$pin)) $true
            Assert ($out -ceq "PUBLIC_CERT_THUMBPRINT=$thumb") "cert result invalid $out"
            $rolePins[$role]=$pin; $roleThumb[$role]=$thumb
            Assert (-not (Test-Path -LiteralPath (Join-Path $local "$role.key"))) 'private key file unexpected'
        }
        Assert ($rolePins.writer -cne $rolePins.reader) 'distinct client certs required'
    } finally { Pop-Location }

    foreach ($name in @('server','wrong-san')) {
        $folder=New-Private (Join-Path $dir ("fixture-"+$name))
        Copy-Item -LiteralPath (Join-Path $caDir 'ca.pem') -Destination (Join-Path $folder 'ca.pem')
        Copy-Item -LiteralPath (Join-Path $caDir "$name.pem") -Destination (Join-Path $folder 'server.pem')
        Copy-Item -LiteralPath (Join-Path $caDir "$name.key") -Destination (Join-Path $folder 'server.key')
        @{run_id=$run;size=$size;sha256=$digest;writer=$rolePins.writer;reader=$rolePins.reader} | ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $folder 'fixture.json') -Encoding Ascii
        $port=Start-Fixture $folder
        if ($name -eq 'wrong-san') {
            $bad=New-ClientDir 'wrong-san-client'
            Call-Client $bad 'Upload' $port $wrongSanPin $rolePins.writer $roleThumb.writer $false | Out-Null
            $events=Get-Content -LiteralPath (Join-Path $folder 'events.json') -Raw | ConvertFrom-Json
            Assert ($events.requests -eq 0) 'wrong IP SAN sent HTTP'
        } else {
            $bad=New-ClientDir 'wrong-leaf'
            Call-Client $bad 'Upload' $port ('0'*64) $rolePins.writer $roleThumb.writer $false | Out-Null
            Assert (Test-Path -LiteralPath (Join-Path $bad 'upload.attempted')) 'unknown outcome marker missing'
            $bad=New-ClientDir 'missing-client'
            Call-Client $bad 'Upload' $port $serverPin $rolePins.writer ('0'*40) $false | Out-Null
            $bad=New-ClientDir 'wrong-client'
            Call-Client $bad 'Upload' $port $serverPin $rolePins.reader $roleThumb.reader $false | Out-Null
            $events=Get-Content -LiteralPath (Join-Path $folder 'events.json') -Raw | ConvertFrom-Json
            Assert ($events.requests -eq 0) 'unauthorized TLS sent HTTP'
            $writer=Join-Path $dir 'writer'; $reader=Join-Path $dir 'reader'
            Remove-Item -LiteralPath (Join-Path $reader 'archive.enc') -Force
            $result=Call-Client $writer 'Upload' $port $serverPin $rolePins.writer $roleThumb.writer $true
            Assert ($result -ceq 'SYNTHETIC_TLS13_MTLS_DIGEST_VERIFIED') 'writer failed'
            Call-Client $writer 'Upload' $port $serverPin $rolePins.writer $roleThumb.writer $false | Out-Null
            $result=Call-Client $reader 'Download' $port $serverPin $rolePins.reader $roleThumb.reader $true
            Assert ($result -ceq 'SYNTHETIC_TLS13_MTLS_DIGEST_VERIFIED') 'reader failed'
            Assert ((Hash (Join-Path $reader 'download.enc')) -ceq $digest) 'download digest mismatch'
            Assert ((Hash (Join-Path $reader 'download.receipt.json')) -ceq (Hash (Join-Path $writer 'upload.receipt.json'))) 'receipt mismatch'
            Call-Client $reader 'Download' $port $serverPin $rolePins.reader $roleThumb.reader $false | Out-Null
            Push-Location $caDir
            try {
                OpenSsl @('cms','-decrypt','-binary','-inform','DER','-in',(Join-Path $reader 'download.enc'),'-recip','recipient.pem','-inkey','recipient.key','-out','recovered.txt')
                Assert ((Hash (Join-Path $caDir 'recovered.txt')) -ceq (Hash (Join-Path $caDir 'generated.txt'))) 'recipient decrypt mismatch'
            } finally { Pop-Location }
            $events=Get-Content -LiteralPath (Join-Path $folder 'events.json') -Raw | ConvertFrom-Json
            Assert ($events.requests -eq 3 -and $events.uploads -eq 1 -and $events.downloads -eq 1 -and $events.tls13 -ge 3) 'server delivery counts wrong'
        }
    }
} finally {
    foreach ($p in $procs) { if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; $p.WaitForExit() } }
    foreach ($role in $roles) {
        $subject="CN=wokker-synthetic-$run-$role"
        $mine=@(Get-ChildItem 'Cert:\CurrentUser\My' | Where-Object {$_.Subject -ceq $subject -and $thumbs -contains $_.Thumbprint.ToLowerInvariant()})
        # The pending dummy and My leaf share the same persisted key. Remove dummy first
        # without deleting the shared key, then delete only the exact owned leaf/key.
        if (Test-Path 'Cert:\CurrentUser\Request') {
            $pending=@(Get-ChildItem 'Cert:\CurrentUser\Request' | Where-Object {$_.Subject -ceq $subject})
            foreach ($request in $pending) {
                if ($mine.Count -eq 0) { Remove-Item -LiteralPath $request.PSPath -DeleteKey -Force }
                else { Remove-Item -LiteralPath $request.PSPath -Force }
            }
            Assert (@(Get-ChildItem 'Cert:\CurrentUser\Request' | Where-Object {$_.Subject -ceq $subject}).Count -eq 0) 'owned pending cleanup incomplete'
        }
        foreach ($cert in $mine) { Remove-Item -LiteralPath $cert.PSPath -DeleteKey -Force }
        Assert (@(Get-ChildItem 'Cert:\CurrentUser\My' | Where-Object {$_.Subject -ceq $subject}).Count -eq 0) 'owned cert cleanup incomplete'
        if ($ownedKeyNames.ContainsKey($role)) {
            Assert (-not [Security.Cryptography.CngKey]::Exists($ownedKeyNames[$role],[Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider,[Security.Cryptography.CngKeyOpenOptions]0)) 'owned CNG key cleanup incomplete'
        }
    }
    Assert ((TrustSnapshot) -ceq $trustBefore) 'Root or CA stores changed'
    if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
    Assert (-not (Test-Path -LiteralPath $dir)) 'owned fixture cleanup incomplete'
}

Write-Output 'WINDOWS51_SYNTHETIC_TLS13_MTLS_CNG_ASSOCIATION_AND_RECEIPTS_OK'
Write-Output 'WINDOWS51_OWNED_KEYS_PROCESSES_FILES_CLEANED_ROOT_CA_TRUST_UNCHANGED'
exit 0
