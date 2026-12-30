# Synthetic Windows PowerShell 5.1 only. No owner PC, source endpoint, or live credential.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue' # PS5.1 download progress rendering is expensive
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:WOKKER_WINDOWS_BACKUP_SYNTHETIC -ne '1' -or
    $PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -lt 1 -or
    -not [Environment]::Is64BitProcess -or $args.Count -ne 0) { throw 'STOP synthetic PS5.1 runner required' }

function Assert($Condition, [string]$Code) { if (-not $Condition) { throw "STOP $Code" } }
function New-PrivateDir([string]$Path) {
    Assert (-not (Test-Path -LiteralPath $Path)) 'directory exists'
    [void][IO.Directory]::CreateDirectory($Path)
    $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
    $security=[Security.AccessControl.DirectorySecurity]::new()
    $security.SetOwner($identity.User)
    $security.SetAccessRuleProtection($true,$false)
    foreach ($sid in @($identity.User,([Security.Principal.SecurityIdentifier]::new('S-1-5-18')))) {
        $rule=[Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
        $security.AddAccessRule($rule)
    }
    [IO.Directory]::SetAccessControl($Path,$security)
    Assert ((Get-Acl -LiteralPath $Path).AreAccessRulesProtected) 'private directory ACL'
}
function Verify-PrivateAcl([string]$Path) {
    $allowed=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18')
    $rules=(Get-Acl -LiteralPath $Path).GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
    Assert ($rules.Count -ge 1) 'ACL missing'
    foreach ($rule in $rules) {
        Assert ($allowed -contains $rule.IdentityReference.Value) 'unexpected ACL principal'
    }
}
function Fetch-PublicArtifact([string]$Url,[string]$Path,[string]$Hash) {
    Assert (-not (Test-Path -LiteralPath $Path)) 'artifact exists'
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Path -MaximumRedirection 5
    Assert ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -eq $Hash) 'publisher archive hash'
}
function Find-Executable([string]$Root,[string]$Name) {
    $found=@(Get-ChildItem -LiteralPath $Root -Recurse -File -Filter $Name)
    Assert ($found.Count -eq 1) 'ambiguous portable executable'
    return $found[0].FullName
}
function Expand-PortableClients([string]$Archive,[string]$Destination,[string[]]$Executables,[bool]$IncludeDlls) {
    # Use only client binaries and their same-bin DLLs. No installer/server
    # extraction, no unreviewed download or path traversal.
    [void][IO.Directory]::CreateDirectory($Destination)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip=[IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        $first=@($zip.Entries | Where-Object { $_.Name -eq $Executables[0] })
        Assert ($first.Count -eq 1) 'portable archive layout'
        $prefix=$first[0].FullName.Substring(0,$first[0].FullName.Length-$first[0].Name.Length)
        foreach($entry in $zip.Entries) {
            if(-not $entry.FullName.StartsWith($prefix,[StringComparison]::Ordinal)){continue}
            $name=$entry.FullName.Substring($prefix.Length)
            if($name -notmatch '^[A-Za-z0-9_.-]+
    $signature=Get-AuthenticodeSignature -LiteralPath $Path
    # Vendor archive digest / age Sigsum proof are separate from PE signing.
    # Do not bypass Smart App Control or invalid signed binaries.
    $status=$signature.Status.ToString()
    Assert ($status -in @('Valid','NotSigned')) 'invalid Authenticode status'
    Write-Output ("PE_SIGNATURE " + [IO.Path]::GetFileName($Path) + " " + $status)
}
function New-PSI([string]$Exe,[string]$Arguments,[hashtable]$ExtraEnv,[bool]$InputPipe,[bool]$OutputPipe) {
    $x=New-Object Diagnostics.ProcessStartInfo
    $x.FileName=$Exe; $x.Arguments=$Arguments
    $x.UseShellExecute=$false; $x.CreateNoWindow=$true
    $x.RedirectStandardInput=$InputPipe; $x.RedirectStandardOutput=$OutputPipe
    if ($InputPipe -and $null -ne $x.PSObject.Properties['StandardInputEncoding']) { $x.StandardInputEncoding=[Text.UTF8Encoding]::new($false) }
    $x.RedirectStandardError=$true
    foreach($k in @($x.EnvironmentVariables.Keys)) {
        if ($k -match '^PG' -or $k -in @('OPENSSL_CONF','SSL_CERT_FILE','SSL_CERT_DIR')) {
            $x.EnvironmentVariables.Remove($k)
        }
    }
    foreach($k in $ExtraEnv.Keys) { $x.EnvironmentVariables[$k]=[string]$ExtraEnv[$k] }
    $x.WorkingDirectory=$script:work
    return $x
}
function Start-Proc($Info) {
    $p=New-Object Diagnostics.Process
    $p.StartInfo=$Info
    Assert ($p.Start()) 'process start'
    return $p
}
function Kill-Proc($p) {
    if ($null -ne $p) {
        try { if (-not $p.HasExited) { $p.Kill(); [void]$p.WaitForExit(5000) } } catch {}
        $p.Dispose()
    }
}
function Invoke-Text([string]$Exe,[string]$Arguments,[hashtable]$ExtraEnv=@{},[int]$TimeoutMs=30000) {
    $p=$null
    try {
        $p=Start-Proc (New-PSI $Exe $Arguments $ExtraEnv $false $true)
        $out=$p.StandardOutput.ReadToEndAsync()
        $err=$p.StandardError.ReadToEndAsync()
        Assert ($p.WaitForExit($TimeoutMs)) 'text process timeout'
        Assert ($out.Wait(2000) -and $err.Wait(2000)) 'text process pipe'
        Assert ($p.ExitCode -eq 0) 'text process failed'
        return $out.Result
    } finally { Kill-Proc $p }
}
function Invoke-BinaryPair($ProducerInfo,$ConsumerInfo,[IO.Stream]$Destination,[int]$TimeoutMs) {
    $a=$null; $b=$null; $watch=[Diagnostics.Stopwatch]::StartNew()
    try {
        $b=Start-Proc $ConsumerInfo
        $a=Start-Proc $ProducerInfo
        # Both directions copied concurrently to avoid pipe deadlock. No
        # StreamReader/text transformation of binary stdin/stdout.
        $e1=$a.StandardError.ReadToEndAsync(); $e2=$b.StandardError.ReadToEndAsync()
        $p1=$a.StandardOutput.BaseStream.CopyToAsync($b.StandardInput.BaseStream,65536)
        $p2=$b.StandardOutput.BaseStream.CopyToAsync($Destination,65536)
        $inputClosed=$false
        while ($true) {
            if ($watch.ElapsedMilliseconds -gt $TimeoutMs) { throw 'STOP binary timeout' }
            if ($p1.IsFaulted -or $p1.IsCanceled -or $p2.IsFaulted -or $p2.IsCanceled) { throw 'STOP binary pipe' }
            if (-not $inputClosed -and $p1.IsCompleted) {
                [void]$p1.GetAwaiter().GetResult()
                # Close raw stream, not text writer; no encoded material appended.
                $b.StandardInput.BaseStream.Close()
                $inputClosed=$true
            }
            if ($a.HasExited -and $a.ExitCode -ne 0) { throw 'STOP producer failed' }
            if ($b.HasExited -and $b.ExitCode -ne 0) { throw 'STOP consumer failed' }
            if ($a.HasExited -and $b.HasExited -and $inputClosed -and $p2.IsCompleted) { break }
            Start-Sleep -Milliseconds 50
        }
        [void]$p2.GetAwaiter().GetResult()
        Assert ($e1.Wait(2000) -and $e2.Wait(2000)) 'diagnostic drain'
        Assert ($a.ExitCode -eq 0 -and $b.ExitCode -eq 0) 'process exit'
    } finally {
        Kill-Proc $a; Kill-Proc $b
    }
}
function Encrypt-Archive($ProducerInfo,[string]$Recipient,[string]$Final,[int]$TimeoutMs=30000) {
    Assert (-not (Test-Path -LiteralPath $Final)) 'immutable archive exists'
    $partial=$Final+'.partial'
    $f=$null
    try {
        # CreateNew and FileShare.None prevent clobber or parallel reader/writer.
        $f=[IO.FileStream]::new($partial,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
        $enc=New-PSI $script:age ('-R "'+$Recipient+'"') @{} $true $true
        Invoke-BinaryPair $ProducerInfo $enc $f $TimeoutMs
        Assert ($f.Length -gt 0) 'empty ciphertext'
        $f.Flush($true); $f.Dispose(); $f=$null
        Verify-PrivateAcl $partial
        $digest=(Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLowerInvariant()
        $length=(Get-Item -LiteralPath $partial).Length
        [IO.File]::Move($partial,$Final)
        Verify-PrivateAcl $Final
        Assert ((Get-FileHash -LiteralPath $Final -Algorithm SHA256).Hash.ToLowerInvariant() -eq $digest) 'rename digest'
        return @{Length=$length;Sha256=$digest}
    } finally { if ($null -ne $f) { $f.Dispose() } }
}
function Assert-Failure([scriptblock]$Operation,[string]$Final) {
    $failed=$false
    try { & $Operation } catch { $failed=$true }
    Assert ($failed -and -not (Test-Path -LiteralPath $Final)) 'failed stream accepted'
}
function New-PowerShellProducer([string]$Code) {
    $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Code))
    New-PSI "$PSHOME\powershell.exe" ("-NoProfile -NonInteractive -EncodedCommand "+$encoded) @{} $false $true
}

$script:work=Join-Path $env:RUNNER_TEMP ('wokker-win-fixture-'+[guid]::NewGuid().ToString('N'))
New-PrivateDir $script:work
$serviceStarted=$false; $oldAuto=$null; $autoPath=$null; $service=$null
$restoreConfig=$false
$oldInputEncoding=[Console]::InputEncoding
try {
    [Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
    Assert ([Console]::InputEncoding.GetPreamble().Length -eq 0) 'native input encoding BOM'
    $pgZip=Join-Path $work 'postgresql-17.12-4-windows-x64-binaries.zip'
    Fetch-PublicArtifact 'https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip' $pgZip 'a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08'
    $ageZip=Join-Path $work 'age-v1.4.0-windows-amd64.zip'
    $proof=$ageZip+'.proof'
    Fetch-PublicArtifact 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip' $ageZip '127128b0b996b289f83515cf623665c720260cbfbb3546fbf5954e5f50b7b45f'
    Fetch-PublicArtifact 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip.proof' $proof 'b126e9c46afc129590843203abe6774d81a4e973fc4d46bc835a1b00f6a68737'
    $keys=Join-Path $work 'age-sigsum-key.pub'
    [IO.File]::WriteAllLines($keys,@(
      'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIM1WpnEswJLPzvXJDiswowy48U+G+G1kmgwUE2eaRHZG',
      'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAz2WM5CyPLqiNjk7CLl4roDXwKhQ0QExXLebukZEZFS'),[Text.Encoding]::ASCII)
    $go=(Get-Command go.exe -ErrorAction Stop).Source
    $goBin=Join-Path $work 'go'
    [void][IO.Directory]::CreateDirectory($goBin)
    $null=Invoke-Text $go 'install sigsum.org/sigsum-go/cmd/sigsum-verify@v0.13.1' @{GOBIN=$goBin;GOPROXY='https://proxy.golang.org';GOSUMDB='sum.golang.org';GONOSUMDB='';GOPRIVATE='';GOFLAGS=''} 180000
    $verifier=Join-Path $goBin 'sigsum-verify.exe'
    Assert (Test-Path -LiteralPath $verifier) 'Sigsum verifier missing'
    $module=Invoke-Text $go ('version -m "'+$verifier+'"')
    Assert ($module -match 'sigsum\.org/sigsum-go\s+v0\.13\.1') 'Sigsum module version'
    # On Windows v0.13.1's named embedded policy lookup uses a backslash
    # against embed.FS. Use the same versioned module's exact built-in file,
    # not a different policy or relaxed witness quorum.
    $modJson=Invoke-Text $go 'mod download -json sigsum.org/sigsum-go@v0.13.1' @{GOPROXY='https://proxy.golang.org';GOSUMDB='sum.golang.org';GONOSUMDB='';GOPRIVATE='';GOFLAGS=''} 60000
    $modInfo=ConvertFrom-Json $modJson
    Assert ($modInfo.Path -eq 'sigsum.org/sigsum-go' -and $modInfo.Version -eq 'v0.13.1' -and $modInfo.Sum -match '^h1:') 'Sigsum source module'
    $policy=Find-Executable $modInfo.Dir 'sigsum-generic-2025-1.builtin-policy'
    $policyHash=(Get-FileHash -LiteralPath $policy -Algorithm SHA256).Hash.ToLowerInvariant()
    Assert ($policyHash -eq '666d9d0b9ab2e4019769c42eaccd7d6d502a9abac45979bb9b08b7213e4f53e3') 'Sigsum exact policy'
    Write-Output ("SIGSUM_POLICY_SHA256 " + $policyHash)
    foreach ($hashMode in @($true,$false)) {
        $verifyProc=$null; $archive=$null
        try {
            $verifyArgs='-k "'+$keys+'" -p "'+$policy+'" "'+$proof+'"'
            if($hashMode){$verifyArgs='--raw-hash '+$verifyArgs}
            $verifyProc=Start-Proc (New-PSI $verifier $verifyArgs @{} $true $true)
            $verifyOut=$verifyProc.StandardOutput.ReadToEndAsync(); $verifyErr=$verifyProc.StandardError.ReadToEndAsync()
            if($hashMode){
                $digest=(Get-FileHash -LiteralPath $ageZip -Algorithm SHA256).Hash.ToLowerInvariant()
                $raw=[Text.Encoding]::ASCII.GetBytes($digest)
                $verifyProc.StandardInput.BaseStream.Write($raw,0,$raw.Length)
            } else {
                $archive=[IO.File]::OpenRead($ageZip)
                $copy=$archive.CopyToAsync($verifyProc.StandardInput.BaseStream,65536)
                Assert ($copy.Wait(30000)) 'Sigsum input timeout'
                [void]$copy.GetAwaiter().GetResult()
            }
            $verifyProc.StandardInput.BaseStream.Close()
            Assert ($verifyProc.WaitForExit(30000)) 'Sigsum verify timeout'
            Assert ($verifyOut.Wait(2000) -and $verifyErr.Wait(2000)) 'Sigsum diagnostics pipe'
            if ($verifyProc.ExitCode -ne 0) {
                $detail=$verifyErr.Result.Replace($work,'<fixture>').Trim()
                if($detail.Length -gt 512){$detail=$detail.Substring(0,512)}
                Write-Output ("PUBLIC_SIGSUM_EXIT " + $hashMode + " " + $verifyProc.ExitCode + " " + $detail)
                throw 'STOP Sigsum proof invalid'
            }
            Write-Output ("PASS age publisher Sigsum proof mode raw-hash=" + $hashMode)
        } finally { if($null -ne $archive){$archive.Dispose()}; Kill-Proc $verifyProc }
    }
    Write-Output 'PASS official PostgreSQL archive hash and age publisher Sigsum proof'
    $pgRoot=Join-Path $work 'pg';$ageRoot=Join-Path $work 'age'
    Expand-PortableClients $pgZip $pgRoot @('pg_dump.exe','psql.exe','pg_restore.exe') $true
    Expand-PortableClients $ageZip $ageRoot @('age.exe','age-keygen.exe') $false
    Write-Output 'PASS minimal portable client extraction, no server executable'
    $pgDump=Find-Executable $pgRoot 'pg_dump.exe'
    $psql=Find-Executable $pgRoot 'psql.exe'
    $pgRestore=Find-Executable $pgRoot 'pg_restore.exe'
    $script:age=Find-Executable $ageRoot 'age.exe'
    $ageKeygen=Find-Executable $ageRoot 'age-keygen.exe'
    foreach ($exe in @($pgDump,$psql,$pgRestore,$script:age,$ageKeygen)) { Check-Authenticode $exe }
    Assert ((Invoke-Text $pgDump '--version') -match '17\.12') 'pg_dump version'
    Assert ((Invoke-Text $psql '--version') -match '17\.12') 'psql version'
    Assert ((Invoke-Text $pgRestore '--version') -match '17\.12') 'pg_restore version'
    Assert ((Invoke-Text $script:age '--version').Trim() -eq 'v1.4.0') 'age version'
    $key=Join-Path $work 'fixture-private-key.txt';$recipient=Join-Path $work 'fixture-recipient.txt'
    $null=Invoke-Text $ageKeygen ('-o "'+$key+'"')
    $null=Invoke-Text $ageKeygen ('-y -o "'+$recipient+'" "'+$key+'"')
    Verify-PrivateAcl $key

    # Synthetic arbitrary binary test; no plaintext files generated.
    $binaryCode='$b=New-Object byte[] 262147;for($i=0;$i -lt $b.Length;$i++){$b[$i]=[byte]($i % 256)};$s=[Console]::OpenStandardOutput();$s.Write($b,0,$b.Length);$s.Flush()'
    $binFinal=Join-Path $work 'binary.age'
    $binReceipt=Encrypt-Archive (New-PowerShellProducer $binaryCode) $recipient $binFinal
    $dec=New-PSI $script:age ('-d -i "'+$key+'" "'+$binFinal+'"') @{} $false $true
    $decProc=$null;$memory=New-Object IO.MemoryStream
    try {
        $decProc=Start-Proc $dec
        $err=$decProc.StandardError.ReadToEndAsync()
        $copy=$decProc.StandardOutput.BaseStream.CopyToAsync($memory,65536)
        Assert ($copy.Wait(30000) -and $decProc.WaitForExit(30000) -and $decProc.ExitCode -eq 0 -and $err.Wait(2000)) 'binary decrypt'
        $expected=New-Object byte[] 262147;for($i=0;$i -lt $expected.Length;$i++){$expected[$i]=[byte]($i % 256)}
        $sha=[Security.Cryptography.SHA256]::Create()
        try {
            Assert ([Convert]::ToBase64String($sha.ComputeHash($memory.ToArray())) -eq [Convert]::ToBase64String($sha.ComputeHash($expected))) 'binary byte mismatch'
        } finally { $sha.Dispose() }
    } finally { $memory.Dispose();Kill-Proc $decProc }
    Assert ($binReceipt.Length -eq (Get-Item -LiteralPath $binFinal).Length) 'cipher receipt length'
    Write-Output 'PASS PowerShell 5.1 binary age stream, no plaintext file'

    $failedFinal=Join-Path $work 'producer-fail.age'
    Assert-Failure { Encrypt-Archive (New-PowerShellProducer ($binaryCode+';exit 7')) $recipient $failedFinal } $failedFinal
    $timeoutFinal=Join-Path $work 'timeout.age'
    Assert-Failure { Encrypt-Archive (New-PowerShellProducer 'Start-Sleep -Seconds 10') $recipient $timeoutFinal 1000 } $timeoutFinal
    # Consumer rejection and truncated ciphertext never accepted.
    $discard=New-Object IO.MemoryStream
    try {
        $badConsumer=New-PSI "$PSHOME\powershell.exe" '-NoProfile -NonInteractive -Command "exit 9"' @{} $true $true
        Assert-Failure { Invoke-BinaryPair (New-PowerShellProducer $binaryCode) $badConsumer $discard 5000 } (Join-Path $work 'never.age')
    } finally { $discard.Dispose() }
    $truncated=Join-Path $work 'truncated.age'
    $cipherBytes=[IO.File]::ReadAllBytes($binFinal)
    [IO.File]::WriteAllBytes($truncated,$cipherBytes[0..($cipherBytes.Length-33)])
    Assert ((Get-FileHash -LiteralPath $truncated -Algorithm SHA256).Hash.ToLowerInvariant() -ne $binReceipt.Sha256) 'truncated digest'
    Write-Output 'PASS producer failure, consumer failure and deadline; truncated digest rejected'

    $discard=New-Object IO.MemoryStream
    try {
        $drainCode='[Console]::OpenStandardInput().CopyTo([IO.Stream]::Null)'
        $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($drainCode))
        $drain=New-PSI "$PSHOME\powershell.exe" ("-NoProfile -NonInteractive -EncodedCommand "+$encoded) @{} $true $true
        $badDec=New-PSI $script:age ('-d -i "'+$key+'" "'+$truncated+'"') @{} $false $true
        Assert-Failure { Invoke-BinaryPair $badDec $drain $discard 10000 } (Join-Path $work 'never-truncated.age')
    } finally { $discard.Dispose() }
    Write-Output 'PASS actual age truncation failure, no accepted archive'

    # Only the preinstalled, stopped GitHub Windows 2025 runner database.
    Assert ($env:PGDATA -eq 'C:\PostgreSQL\17\data') 'unexpected fixture PGDATA'
    Assert (Test-Path -LiteralPath 'C:\Program Files\PostgreSQL\17\bin\postgres.exe') 'fixture server missing'
    $service=Get-Service -Name 'postgresql-x64-17' -ErrorAction Stop
    Assert ($service.Status -eq 'Stopped') 'fixture service already active'
    $pgData=$env:PGDATA
    $autoPath=Join-Path $pgData 'postgresql.auto.conf'
    $oldAuto=[IO.File]::ReadAllBytes($autoPath)
    $restoreConfig=$true
    $openssl=(Get-Command openssl.exe -ErrorAction Stop).Source
    $ca=Join-Path $work 'fixture-ca.crt';$caKey=Join-Path $work 'fixture-ca.key'
    $serverCsr=Join-Path $work 'fixture-server.csr';$serverCert=Join-Path $work 'fixture-server.crt';$serverKey=Join-Path $work 'fixture-server.key'
    $ext=Join-Path $work 'fixture-ext.cnf'
    [IO.File]::WriteAllLines($ext,@('subjectAltName=DNS:localhost','extendedKeyUsage=serverAuth'),[Text.Encoding]::ASCII)
    $null=Invoke-Text $openssl ('req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-ca -keyout "'+$caKey+'" -out "'+$ca+'"')
    $null=Invoke-Text $openssl ('req -new -newkey rsa:2048 -nodes -subj /CN=localhost -keyout "'+$serverKey+'" -out "'+$serverCsr+'"')
    $null=Invoke-Text $openssl ('x509 -req -in "'+$serverCsr+'" -CA "'+$ca+'" -CAkey "'+$caKey+'" -CAcreateserial -days 1 -extfile "'+$ext+'" -out "'+$serverCert+'"')
    $fixtureNames=@('wokker-fixture-server.crt','wokker-fixture-server.key','wokker-fixture-hba.conf')
    foreach($n in $fixtureNames){Assert (-not (Test-Path -LiteralPath (Join-Path $pgData $n))) 'fixture file already exists'}
    [IO.File]::Copy($serverCert,(Join-Path $pgData $fixtureNames[0]))
    [IO.File]::Copy($serverKey,(Join-Path $pgData $fixtureNames[1]))
    $hba=Join-Path $pgData $fixtureNames[2]
    [IO.File]::WriteAllLines($hba,@('hostnossl all all 127.0.0.1/32 reject','hostssl all all 127.0.0.1/32 scram-sha-256','host all all 0.0.0.0/0 reject','host all all ::0/0 reject'),[Text.Encoding]::ASCII)
    $hbaEsc=$hba.Replace('\','/')
    $override=[string]::Join([Environment]::NewLine,@('',"listen_addresses = '127.0.0.1'",'port = 55432','ssl = on',"ssl_cert_file = 'wokker-fixture-server.crt'","ssl_key_file = 'wokker-fixture-server.key'","ssl_min_protocol_version = 'TLSv1.2'","hba_file = '$hbaEsc'","log_statement = 'none'",''))
    [IO.File]::AppendAllText($autoPath,$override,[Text.Encoding]::ASCII)
    Set-Service -Name 'postgresql-x64-17' -StartupType Manual
    Start-Service -Name 'postgresql-x64-17'
    $serviceStarted=$true
    # Publicly documented ephemeral runner fixture password only, never real auth.
    $dbEnv=@{PGHOST='localhost';PGHOSTADDR='127.0.0.1';PGPORT='55432';PGDATABASE='postgres';PGUSER='postgres';
      PGPASSWORD='root';PGSSLMODE='verify-full';PGSSLROOTCERT=$ca;PGSSLMINPROTOCOLVERSION='TLSv1.2';
      PGGSSENCMODE='disable';PGSSLCERTMODE='disable';PGCONNECT_TIMEOUT='3'}
    function Sql([string]$Db,[string]$Query) {
        $copyEnv=$dbEnv.Clone();$copyEnv['PGDATABASE']=$Db
        # SQL fixture commands only; all quotes escaped for native Windows argv.
        $quoted=$Query.Replace('"','\"')
        (Invoke-Text $psql ('-X -w -v ON_ERROR_STOP=1 -At -c "'+$quoted+'"') $copyEnv).Trim()
    }
    $identity=Sql 'postgres' "SELECT current_setting('server_version_num')::int/10000, current_setting('listen_addresses'), (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid())"
    Assert ($identity -eq '17|127.0.0.1|t') 'fixture PostgreSQL identity/TLS'
    $wrongName=$dbEnv.Clone();$wrongName['PGHOST']='wrong.invalid'
    $plain=$dbEnv.Clone();$plain['PGSSLMODE']='disable'
    Assert-Failure { Invoke-Text $psql '-X -w -Atc "SELECT 1"' $wrongName } (Join-Path $work 'never-wrong-host.age')
    Assert-Failure { Invoke-Text $psql '-X -w -Atc "SELECT 1"' $plain } (Join-Path $work 'never-plain.age')
    Write-Output 'PASS Windows portable strict TLS identity, wrong hostname and plaintext rejected'
    Assert ((Sql 'postgres' "SELECT count(*) FROM pg_database WHERE datname IN ('wokker_fixture_source','wokker_fixture_restore')") -eq '0') 'source fixture exists'
    $null=Sql 'postgres' 'CREATE DATABASE wokker_fixture_source TEMPLATE template0'
    $null=Sql 'postgres' 'CREATE DATABASE wokker_fixture_restore TEMPLATE template0'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_owner NOLOGIN'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_reader NOLOGIN'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_denied NOLOGIN'
    $schemas=@('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
    foreach ($schema in $schemas[1..8]) { $null=Sql 'wokker_fixture_source' ("CREATE SCHEMA $schema AUTHORIZATION wokker_fixture_owner") }
    $null=Sql 'wokker_fixture_source' 'CREATE SCHEMA fixture_managed; CREATE TABLE fixture_managed.excluded(id int); INSERT INTO fixture_managed.excluded VALUES (7)'
    $null=Sql 'wokker_fixture_source' "CREATE TABLE wokker_stoplists_plan.fixture_rows(id int PRIMARY KEY, payload text); INSERT INTO wokker_stoplists_plan.fixture_rows SELECT i,md5(i::text) FROM generate_series(1,10000)i; ALTER TABLE wokker_stoplists_plan.fixture_rows OWNER TO wokker_fixture_owner; REVOKE ALL ON wokker_stoplists_plan.fixture_rows FROM PUBLIC; GRANT USAGE ON SCHEMA wokker_stoplists_plan TO wokker_fixture_reader; GRANT SELECT ON wokker_stoplists_plan.fixture_rows TO wokker_fixture_reader; ALTER TABLE wokker_stoplists_plan.fixture_rows ENABLE ROW LEVEL SECURITY; ALTER TABLE wokker_stoplists_plan.fixture_rows FORCE ROW LEVEL SECURITY; CREATE POLICY fixture_read ON wokker_stoplists_plan.fixture_rows FOR SELECT TO wokker_fixture_reader USING (id<5)"
    $null=Sql 'wokker_fixture_source' 'CREATE SEQUENCE wokker_stoplists_plan.fixture_seq; SELECT setval(''wokker_stoplists_plan.fixture_seq'',42,true)'
    $sourceEnv=$dbEnv.Clone();$sourceEnv['PGDATABASE']='wokker_fixture_source'
    $dumpArgs='-Fc -w --strict-names --lock-wait-timeout=5s '+(($schemas|ForEach-Object {'--schema='+$_}) -join ' ')
    $dump=New-PSI $pgDump $dumpArgs $sourceEnv $false $true
    $final=Join-Path $work 'fixture-pg17.age'
    $receipt=Encrypt-Archive $dump $recipient $final 60000
    Assert ($receipt.Length -gt 65536 -and (Get-FileHash -LiteralPath $final -Algorithm SHA256).Hash.ToLowerInvariant() -eq $receipt.Sha256) 'PG archive receipt'
    $restoreEnv=$dbEnv.Clone();$restoreEnv['PGDATABASE']='wokker_fixture_restore'
    $dec=New-PSI $script:age ('-d -i "'+$key+'" "'+$final+'"') @{} $false $true
    $restore=New-PSI $pgRestore '-w --dbname=wokker_fixture_restore --exit-on-error --clean --if-exists' $restoreEnv $true $true
    Invoke-BinaryPair $dec $restore ([IO.Stream]::Null) 60000
    $check="SELECT count(*),md5(string_agg(payload,',' ORDER BY id)) FROM wokker_stoplists_plan.fixture_rows"
    Assert ((Sql 'wokker_fixture_source' $check) -eq (Sql 'wokker_fixture_restore' $check)) 'restored data parity'
    $acl="SELECT pg_get_userbyid(c.relowner),c.relrowsecurity,c.relforcerowsecurity,has_table_privilege('wokker_fixture_reader',c.oid,'SELECT'),has_table_privilege('wokker_fixture_denied',c.oid,'SELECT'),(SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='wokker_stoplists_plan' AND c.relname='fixture_rows'"
    $srcAcl=Sql 'wokker_fixture_source' $acl;$dstAcl=Sql 'wokker_fixture_restore' $acl
    Assert ($srcAcl -eq 'wokker_fixture_owner|t|t|t|f|1' -and $dstAcl -eq $srcAcl) 'owner/ACL/RLS parity'
    Assert ((Sql 'wokker_fixture_restore' "SET ROLE wokker_fixture_reader; SELECT count(*) FROM wokker_stoplists_plan.fixture_rows; RESET ROLE") -match '(?m)^4\r?$') 'RLS behavior'
    Assert ((Sql 'wokker_fixture_restore' "SELECT last_value,is_called FROM wokker_stoplists_plan.fixture_seq") -eq '42|t') 'sequence parity'
    Assert ((Sql 'wokker_fixture_restore' "SELECT count(*) FROM pg_namespace WHERE nspname='fixture_managed'") -eq '0') 'managed schema copied'
    Verify-PrivateAcl $final
    Write-Output 'PASS actual portable Windows PG17 TLS custom dump -> age -> byte-safe independent database restore, owner/ACL/RLS/sequence/data'
} finally {
    # Runner-only cleanup; no source credentials or real data ever present.
    if($serviceStarted) { try { Stop-Service -Name 'postgresql-x64-17' -Force -ErrorAction Stop } catch {} }
    if($null -ne $service) { try { Set-Service -Name 'postgresql-x64-17' -StartupType Disabled } catch {} }
    if($restoreConfig -and $null -ne $oldAuto) {
        try {
            [IO.File]::WriteAllBytes($autoPath,$oldAuto)
            foreach($n in $fixtureNames) { $p=Join-Path $pgData $n;if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p -Force} }
        } catch {}
    }
    [Console]::InputEncoding=$oldInputEncoding
    if(Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
 -or
                (-not ($Executables -contains $name) -and -not ($IncludeDlls -and $name.EndsWith('.dll',[StringComparison]::OrdinalIgnoreCase)))){continue}
            $outPath=Join-Path $Destination $name
            $input=$null;$output=$null
            try {
                $input=$entry.Open()
                $output=[IO.FileStream]::new($outPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
                $input.CopyTo($output,65536)
                Assert ($output.Length -eq $entry.Length) 'portable extraction length'
            } finally { if($null -ne $output){$output.Dispose()};if($null -ne $input){$input.Dispose()} }
        }
        foreach($exe in $Executables){Assert (Test-Path -LiteralPath (Join-Path $Destination $exe)) 'portable client missing'}
    } finally { $zip.Dispose() }
}
function Check-Authenticode([string]$Path) {
    $signature=Get-AuthenticodeSignature -LiteralPath $Path
    # Vendor archive digest / age Sigsum proof are separate from PE signing.
    # Do not bypass Smart App Control or invalid signed binaries.
    $status=$signature.Status.ToString()
    Assert ($status -in @('Valid','NotSigned')) 'invalid Authenticode status'
    Write-Output ("PE_SIGNATURE " + [IO.Path]::GetFileName($Path) + " " + $status)
}
function New-PSI([string]$Exe,[string]$Arguments,[hashtable]$ExtraEnv,[bool]$InputPipe,[bool]$OutputPipe) {
    $x=New-Object Diagnostics.ProcessStartInfo
    $x.FileName=$Exe; $x.Arguments=$Arguments
    $x.UseShellExecute=$false; $x.CreateNoWindow=$true
    $x.RedirectStandardInput=$InputPipe; $x.RedirectStandardOutput=$OutputPipe
    if ($InputPipe -and $null -ne $x.PSObject.Properties['StandardInputEncoding']) { $x.StandardInputEncoding=[Text.UTF8Encoding]::new($false) }
    $x.RedirectStandardError=$true
    foreach($k in @($x.EnvironmentVariables.Keys)) {
        if ($k -match '^PG' -or $k -in @('OPENSSL_CONF','SSL_CERT_FILE','SSL_CERT_DIR')) {
            $x.EnvironmentVariables.Remove($k)
        }
    }
    foreach($k in $ExtraEnv.Keys) { $x.EnvironmentVariables[$k]=[string]$ExtraEnv[$k] }
    $x.WorkingDirectory=$script:work
    return $x
}
function Start-Proc($Info) {
    $p=New-Object Diagnostics.Process
    $p.StartInfo=$Info
    Assert ($p.Start()) 'process start'
    return $p
}
function Kill-Proc($p) {
    if ($null -ne $p) {
        try { if (-not $p.HasExited) { $p.Kill(); [void]$p.WaitForExit(5000) } } catch {}
        $p.Dispose()
    }
}
function Invoke-Text([string]$Exe,[string]$Arguments,[hashtable]$ExtraEnv=@{},[int]$TimeoutMs=30000) {
    $p=$null
    try {
        $p=Start-Proc (New-PSI $Exe $Arguments $ExtraEnv $false $true)
        $out=$p.StandardOutput.ReadToEndAsync()
        $err=$p.StandardError.ReadToEndAsync()
        Assert ($p.WaitForExit($TimeoutMs)) 'text process timeout'
        Assert ($out.Wait(2000) -and $err.Wait(2000)) 'text process pipe'
        Assert ($p.ExitCode -eq 0) 'text process failed'
        return $out.Result
    } finally { Kill-Proc $p }
}
function Invoke-BinaryPair($ProducerInfo,$ConsumerInfo,[IO.Stream]$Destination,[int]$TimeoutMs) {
    $a=$null; $b=$null; $watch=[Diagnostics.Stopwatch]::StartNew()
    try {
        $b=Start-Proc $ConsumerInfo
        $a=Start-Proc $ProducerInfo
        # Both directions copied concurrently to avoid pipe deadlock. No
        # StreamReader/text transformation of binary stdin/stdout.
        $e1=$a.StandardError.ReadToEndAsync(); $e2=$b.StandardError.ReadToEndAsync()
        $p1=$a.StandardOutput.BaseStream.CopyToAsync($b.StandardInput.BaseStream,65536)
        $p2=$b.StandardOutput.BaseStream.CopyToAsync($Destination,65536)
        $inputClosed=$false
        while ($true) {
            if ($watch.ElapsedMilliseconds -gt $TimeoutMs) { throw 'STOP binary timeout' }
            if ($p1.IsFaulted -or $p1.IsCanceled -or $p2.IsFaulted -or $p2.IsCanceled) { throw 'STOP binary pipe' }
            if (-not $inputClosed -and $p1.IsCompleted) {
                [void]$p1.GetAwaiter().GetResult()
                # Close raw stream, not text writer; no encoded material appended.
                $b.StandardInput.BaseStream.Close()
                $inputClosed=$true
            }
            if ($a.HasExited -and $a.ExitCode -ne 0) { throw 'STOP producer failed' }
            if ($b.HasExited -and $b.ExitCode -ne 0) { throw 'STOP consumer failed' }
            if ($a.HasExited -and $b.HasExited -and $inputClosed -and $p2.IsCompleted) { break }
            Start-Sleep -Milliseconds 50
        }
        [void]$p2.GetAwaiter().GetResult()
        Assert ($e1.Wait(2000) -and $e2.Wait(2000)) 'diagnostic drain'
        Assert ($a.ExitCode -eq 0 -and $b.ExitCode -eq 0) 'process exit'
    } finally {
        Kill-Proc $a; Kill-Proc $b
    }
}
function Encrypt-Archive($ProducerInfo,[string]$Recipient,[string]$Final,[int]$TimeoutMs=30000) {
    Assert (-not (Test-Path -LiteralPath $Final)) 'immutable archive exists'
    $partial=$Final+'.partial'
    $f=$null
    try {
        # CreateNew and FileShare.None prevent clobber or parallel reader/writer.
        $f=[IO.FileStream]::new($partial,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
        $enc=New-PSI $script:age ('-R "'+$Recipient+'"') @{} $true $true
        Invoke-BinaryPair $ProducerInfo $enc $f $TimeoutMs
        Assert ($f.Length -gt 0) 'empty ciphertext'
        $f.Flush($true); $f.Dispose(); $f=$null
        Verify-PrivateAcl $partial
        $digest=(Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLowerInvariant()
        $length=(Get-Item -LiteralPath $partial).Length
        [IO.File]::Move($partial,$Final)
        Verify-PrivateAcl $Final
        Assert ((Get-FileHash -LiteralPath $Final -Algorithm SHA256).Hash.ToLowerInvariant() -eq $digest) 'rename digest'
        return @{Length=$length;Sha256=$digest}
    } finally { if ($null -ne $f) { $f.Dispose() } }
}
function Assert-Failure([scriptblock]$Operation,[string]$Final) {
    $failed=$false
    try { & $Operation } catch { $failed=$true }
    Assert ($failed -and -not (Test-Path -LiteralPath $Final)) 'failed stream accepted'
}
function New-PowerShellProducer([string]$Code) {
    $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Code))
    New-PSI "$PSHOME\powershell.exe" ("-NoProfile -NonInteractive -EncodedCommand "+$encoded) @{} $false $true
}

$script:work=Join-Path $env:RUNNER_TEMP ('wokker-win-fixture-'+[guid]::NewGuid().ToString('N'))
New-PrivateDir $script:work
$serviceStarted=$false; $oldAuto=$null; $autoPath=$null; $service=$null
$restoreConfig=$false
$oldInputEncoding=[Console]::InputEncoding
try {
    [Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
    Assert ([Console]::InputEncoding.GetPreamble().Length -eq 0) 'native input encoding BOM'
    $pgZip=Join-Path $work 'postgresql-17.12-4-windows-x64-binaries.zip'
    Fetch-PublicArtifact 'https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip' $pgZip 'a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08'
    $ageZip=Join-Path $work 'age-v1.4.0-windows-amd64.zip'
    $proof=$ageZip+'.proof'
    Fetch-PublicArtifact 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip' $ageZip '127128b0b996b289f83515cf623665c720260cbfbb3546fbf5954e5f50b7b45f'
    Fetch-PublicArtifact 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip.proof' $proof 'b126e9c46afc129590843203abe6774d81a4e973fc4d46bc835a1b00f6a68737'
    $keys=Join-Path $work 'age-sigsum-key.pub'
    [IO.File]::WriteAllLines($keys,@(
      'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIM1WpnEswJLPzvXJDiswowy48U+G+G1kmgwUE2eaRHZG',
      'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAz2WM5CyPLqiNjk7CLl4roDXwKhQ0QExXLebukZEZFS'),[Text.Encoding]::ASCII)
    $go=(Get-Command go.exe -ErrorAction Stop).Source
    $goBin=Join-Path $work 'go'
    [void][IO.Directory]::CreateDirectory($goBin)
    $null=Invoke-Text $go 'install sigsum.org/sigsum-go/cmd/sigsum-verify@v0.13.1' @{GOBIN=$goBin;GOPROXY='https://proxy.golang.org';GOSUMDB='sum.golang.org';GONOSUMDB='';GOPRIVATE='';GOFLAGS=''} 180000
    $verifier=Join-Path $goBin 'sigsum-verify.exe'
    Assert (Test-Path -LiteralPath $verifier) 'Sigsum verifier missing'
    $module=Invoke-Text $go ('version -m "'+$verifier+'"')
    Assert ($module -match 'sigsum\.org/sigsum-go\s+v0\.13\.1') 'Sigsum module version'
    # On Windows v0.13.1's named embedded policy lookup uses a backslash
    # against embed.FS. Use the same versioned module's exact built-in file,
    # not a different policy or relaxed witness quorum.
    $modJson=Invoke-Text $go 'mod download -json sigsum.org/sigsum-go@v0.13.1' @{GOPROXY='https://proxy.golang.org';GOSUMDB='sum.golang.org';GONOSUMDB='';GOPRIVATE='';GOFLAGS=''} 60000
    $modInfo=ConvertFrom-Json $modJson
    Assert ($modInfo.Path -eq 'sigsum.org/sigsum-go' -and $modInfo.Version -eq 'v0.13.1' -and $modInfo.Sum -match '^h1:') 'Sigsum source module'
    $policy=Find-Executable $modInfo.Dir 'sigsum-generic-2025-1.builtin-policy'
    $policyHash=(Get-FileHash -LiteralPath $policy -Algorithm SHA256).Hash.ToLowerInvariant()
    Assert ($policyHash -eq '666d9d0b9ab2e4019769c42eaccd7d6d502a9abac45979bb9b08b7213e4f53e3') 'Sigsum exact policy'
    Write-Output ("SIGSUM_POLICY_SHA256 " + $policyHash)
    foreach ($hashMode in @($true,$false)) {
        $verifyProc=$null; $archive=$null
        try {
            $verifyArgs='-k "'+$keys+'" -p "'+$policy+'" "'+$proof+'"'
            if($hashMode){$verifyArgs='--raw-hash '+$verifyArgs}
            $verifyProc=Start-Proc (New-PSI $verifier $verifyArgs @{} $true $true)
            $verifyOut=$verifyProc.StandardOutput.ReadToEndAsync(); $verifyErr=$verifyProc.StandardError.ReadToEndAsync()
            if($hashMode){
                $digest=(Get-FileHash -LiteralPath $ageZip -Algorithm SHA256).Hash.ToLowerInvariant()
                $raw=[Text.Encoding]::ASCII.GetBytes($digest)
                $verifyProc.StandardInput.BaseStream.Write($raw,0,$raw.Length)
            } else {
                $archive=[IO.File]::OpenRead($ageZip)
                $copy=$archive.CopyToAsync($verifyProc.StandardInput.BaseStream,65536)
                Assert ($copy.Wait(30000)) 'Sigsum input timeout'
                [void]$copy.GetAwaiter().GetResult()
            }
            $verifyProc.StandardInput.BaseStream.Close()
            Assert ($verifyProc.WaitForExit(30000)) 'Sigsum verify timeout'
            Assert ($verifyOut.Wait(2000) -and $verifyErr.Wait(2000)) 'Sigsum diagnostics pipe'
            if ($verifyProc.ExitCode -ne 0) {
                $detail=$verifyErr.Result.Replace($work,'<fixture>').Trim()
                if($detail.Length -gt 512){$detail=$detail.Substring(0,512)}
                Write-Output ("PUBLIC_SIGSUM_EXIT " + $hashMode + " " + $verifyProc.ExitCode + " " + $detail)
                throw 'STOP Sigsum proof invalid'
            }
            Write-Output ("PASS age publisher Sigsum proof mode raw-hash=" + $hashMode)
        } finally { if($null -ne $archive){$archive.Dispose()}; Kill-Proc $verifyProc }
    }
    Write-Output 'PASS official PostgreSQL archive hash and age publisher Sigsum proof'
    $pgRoot=Join-Path $work 'pg';$ageRoot=Join-Path $work 'age'
    Expand-Archive -LiteralPath $pgZip -DestinationPath $pgRoot
    Expand-Archive -LiteralPath $ageZip -DestinationPath $ageRoot
    $pgDump=Find-Executable $pgRoot 'pg_dump.exe'
    $psql=Find-Executable $pgRoot 'psql.exe'
    $pgRestore=Find-Executable $pgRoot 'pg_restore.exe'
    $script:age=Find-Executable $ageRoot 'age.exe'
    $ageKeygen=Find-Executable $ageRoot 'age-keygen.exe'
    foreach ($exe in @($pgDump,$psql,$pgRestore,$script:age,$ageKeygen)) { Check-Authenticode $exe }
    Assert ((Invoke-Text $pgDump '--version') -match '17\.12') 'pg_dump version'
    Assert ((Invoke-Text $psql '--version') -match '17\.12') 'psql version'
    Assert ((Invoke-Text $pgRestore '--version') -match '17\.12') 'pg_restore version'
    Assert ((Invoke-Text $script:age '--version').Trim() -eq 'v1.4.0') 'age version'
    $key=Join-Path $work 'fixture-private-key.txt';$recipient=Join-Path $work 'fixture-recipient.txt'
    $null=Invoke-Text $ageKeygen ('-o "'+$key+'"')
    $null=Invoke-Text $ageKeygen ('-y -o "'+$recipient+'" "'+$key+'"')
    Verify-PrivateAcl $key

    # Synthetic arbitrary binary test; no plaintext files generated.
    $binaryCode='$b=New-Object byte[] 262147;for($i=0;$i -lt $b.Length;$i++){$b[$i]=[byte]($i % 256)};$s=[Console]::OpenStandardOutput();$s.Write($b,0,$b.Length);$s.Flush()'
    $binFinal=Join-Path $work 'binary.age'
    $binReceipt=Encrypt-Archive (New-PowerShellProducer $binaryCode) $recipient $binFinal
    $dec=New-PSI $script:age ('-d -i "'+$key+'" "'+$binFinal+'"') @{} $false $true
    $decProc=$null;$memory=New-Object IO.MemoryStream
    try {
        $decProc=Start-Proc $dec
        $err=$decProc.StandardError.ReadToEndAsync()
        $copy=$decProc.StandardOutput.BaseStream.CopyToAsync($memory,65536)
        Assert ($copy.Wait(30000) -and $decProc.WaitForExit(30000) -and $decProc.ExitCode -eq 0 -and $err.Wait(2000)) 'binary decrypt'
        $expected=New-Object byte[] 262147;for($i=0;$i -lt $expected.Length;$i++){$expected[$i]=[byte]($i % 256)}
        $sha=[Security.Cryptography.SHA256]::Create()
        try {
            Assert ([Convert]::ToBase64String($sha.ComputeHash($memory.ToArray())) -eq [Convert]::ToBase64String($sha.ComputeHash($expected))) 'binary byte mismatch'
        } finally { $sha.Dispose() }
    } finally { $memory.Dispose();Kill-Proc $decProc }
    Assert ($binReceipt.Length -eq (Get-Item -LiteralPath $binFinal).Length) 'cipher receipt length'
    Write-Output 'PASS PowerShell 5.1 binary age stream, no plaintext file'

    $failedFinal=Join-Path $work 'producer-fail.age'
    Assert-Failure { Encrypt-Archive (New-PowerShellProducer ($binaryCode+';exit 7')) $recipient $failedFinal } $failedFinal
    $timeoutFinal=Join-Path $work 'timeout.age'
    Assert-Failure { Encrypt-Archive (New-PowerShellProducer 'Start-Sleep -Seconds 10') $recipient $timeoutFinal 1000 } $timeoutFinal
    # Consumer rejection and truncated ciphertext never accepted.
    $discard=New-Object IO.MemoryStream
    try {
        $badConsumer=New-PSI "$PSHOME\powershell.exe" '-NoProfile -NonInteractive -Command "exit 9"' @{} $true $true
        Assert-Failure { Invoke-BinaryPair (New-PowerShellProducer $binaryCode) $badConsumer $discard 5000 } (Join-Path $work 'never.age')
    } finally { $discard.Dispose() }
    $truncated=Join-Path $work 'truncated.age'
    $cipherBytes=[IO.File]::ReadAllBytes($binFinal)
    [IO.File]::WriteAllBytes($truncated,$cipherBytes[0..($cipherBytes.Length-33)])
    Assert ((Get-FileHash -LiteralPath $truncated -Algorithm SHA256).Hash.ToLowerInvariant() -ne $binReceipt.Sha256) 'truncated digest'
    Write-Output 'PASS producer failure, consumer failure and deadline; truncated digest rejected'

    $discard=New-Object IO.MemoryStream
    try {
        $drainCode='[Console]::OpenStandardInput().CopyTo([IO.Stream]::Null)'
        $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($drainCode))
        $drain=New-PSI "$PSHOME\powershell.exe" ("-NoProfile -NonInteractive -EncodedCommand "+$encoded) @{} $true $true
        $badDec=New-PSI $script:age ('-d -i "'+$key+'" "'+$truncated+'"') @{} $false $true
        Assert-Failure { Invoke-BinaryPair $badDec $drain $discard 10000 } (Join-Path $work 'never-truncated.age')
    } finally { $discard.Dispose() }
    Write-Output 'PASS actual age truncation failure, no accepted archive'

    # Only the preinstalled, stopped GitHub Windows 2025 runner database.
    Assert ($env:PGDATA -eq 'C:\PostgreSQL\17\data') 'unexpected fixture PGDATA'
    Assert (Test-Path -LiteralPath 'C:\Program Files\PostgreSQL\17\bin\postgres.exe') 'fixture server missing'
    $service=Get-Service -Name 'postgresql-x64-17' -ErrorAction Stop
    Assert ($service.Status -eq 'Stopped') 'fixture service already active'
    $pgData=$env:PGDATA
    $autoPath=Join-Path $pgData 'postgresql.auto.conf'
    $oldAuto=[IO.File]::ReadAllBytes($autoPath)
    $restoreConfig=$true
    $openssl=(Get-Command openssl.exe -ErrorAction Stop).Source
    $ca=Join-Path $work 'fixture-ca.crt';$caKey=Join-Path $work 'fixture-ca.key'
    $serverCsr=Join-Path $work 'fixture-server.csr';$serverCert=Join-Path $work 'fixture-server.crt';$serverKey=Join-Path $work 'fixture-server.key'
    $ext=Join-Path $work 'fixture-ext.cnf'
    [IO.File]::WriteAllLines($ext,@('subjectAltName=DNS:localhost','extendedKeyUsage=serverAuth'),[Text.Encoding]::ASCII)
    $null=Invoke-Text $openssl ('req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-ca -keyout "'+$caKey+'" -out "'+$ca+'"')
    $null=Invoke-Text $openssl ('req -new -newkey rsa:2048 -nodes -subj /CN=localhost -keyout "'+$serverKey+'" -out "'+$serverCsr+'"')
    $null=Invoke-Text $openssl ('x509 -req -in "'+$serverCsr+'" -CA "'+$ca+'" -CAkey "'+$caKey+'" -CAcreateserial -days 1 -extfile "'+$ext+'" -out "'+$serverCert+'"')
    $fixtureNames=@('wokker-fixture-server.crt','wokker-fixture-server.key','wokker-fixture-hba.conf')
    foreach($n in $fixtureNames){Assert (-not (Test-Path -LiteralPath (Join-Path $pgData $n))) 'fixture file already exists'}
    [IO.File]::Copy($serverCert,(Join-Path $pgData $fixtureNames[0]))
    [IO.File]::Copy($serverKey,(Join-Path $pgData $fixtureNames[1]))
    $hba=Join-Path $pgData $fixtureNames[2]
    [IO.File]::WriteAllLines($hba,@('hostnossl all all 127.0.0.1/32 reject','hostssl all all 127.0.0.1/32 scram-sha-256','host all all 0.0.0.0/0 reject','host all all ::0/0 reject'),[Text.Encoding]::ASCII)
    $hbaEsc=$hba.Replace('\','/')
    $override=[string]::Join([Environment]::NewLine,@('',"listen_addresses = '127.0.0.1'",'port = 55432','ssl = on',"ssl_cert_file = 'wokker-fixture-server.crt'","ssl_key_file = 'wokker-fixture-server.key'","ssl_min_protocol_version = 'TLSv1.2'","hba_file = '$hbaEsc'","log_statement = 'none'",''))
    [IO.File]::AppendAllText($autoPath,$override,[Text.Encoding]::ASCII)
    Set-Service -Name 'postgresql-x64-17' -StartupType Manual
    Start-Service -Name 'postgresql-x64-17'
    $serviceStarted=$true
    # Publicly documented ephemeral runner fixture password only, never real auth.
    $dbEnv=@{PGHOST='localhost';PGHOSTADDR='127.0.0.1';PGPORT='55432';PGDATABASE='postgres';PGUSER='postgres';
      PGPASSWORD='root';PGSSLMODE='verify-full';PGSSLROOTCERT=$ca;PGSSLMINPROTOCOLVERSION='TLSv1.2';
      PGGSSENCMODE='disable';PGSSLCERTMODE='disable';PGCONNECT_TIMEOUT='3'}
    function Sql([string]$Db,[string]$Query) {
        $copyEnv=$dbEnv.Clone();$copyEnv['PGDATABASE']=$Db
        # SQL fixture commands only; all quotes escaped for native Windows argv.
        $quoted=$Query.Replace('"','\"')
        (Invoke-Text $psql ('-X -w -v ON_ERROR_STOP=1 -At -c "'+$quoted+'"') $copyEnv).Trim()
    }
    $identity=Sql 'postgres' "SELECT current_setting('server_version_num')::int/10000, current_setting('listen_addresses'), (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid())"
    Assert ($identity -eq '17|127.0.0.1|t') 'fixture PostgreSQL identity/TLS'
    $wrongName=$dbEnv.Clone();$wrongName['PGHOST']='wrong.invalid'
    $plain=$dbEnv.Clone();$plain['PGSSLMODE']='disable'
    Assert-Failure { Invoke-Text $psql '-X -w -Atc "SELECT 1"' $wrongName } (Join-Path $work 'never-wrong-host.age')
    Assert-Failure { Invoke-Text $psql '-X -w -Atc "SELECT 1"' $plain } (Join-Path $work 'never-plain.age')
    Write-Output 'PASS Windows portable strict TLS identity, wrong hostname and plaintext rejected'
    Assert ((Sql 'postgres' "SELECT count(*) FROM pg_database WHERE datname IN ('wokker_fixture_source','wokker_fixture_restore')") -eq '0') 'source fixture exists'
    $null=Sql 'postgres' 'CREATE DATABASE wokker_fixture_source TEMPLATE template0'
    $null=Sql 'postgres' 'CREATE DATABASE wokker_fixture_restore TEMPLATE template0'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_owner NOLOGIN'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_reader NOLOGIN'
    $null=Sql 'postgres' 'CREATE ROLE wokker_fixture_denied NOLOGIN'
    $schemas=@('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
    foreach ($schema in $schemas[1..8]) { $null=Sql 'wokker_fixture_source' ("CREATE SCHEMA $schema AUTHORIZATION wokker_fixture_owner") }
    $null=Sql 'wokker_fixture_source' 'CREATE SCHEMA fixture_managed; CREATE TABLE fixture_managed.excluded(id int); INSERT INTO fixture_managed.excluded VALUES (7)'
    $null=Sql 'wokker_fixture_source' "CREATE TABLE wokker_stoplists_plan.fixture_rows(id int PRIMARY KEY, payload text); INSERT INTO wokker_stoplists_plan.fixture_rows SELECT i,md5(i::text) FROM generate_series(1,10000)i; ALTER TABLE wokker_stoplists_plan.fixture_rows OWNER TO wokker_fixture_owner; REVOKE ALL ON wokker_stoplists_plan.fixture_rows FROM PUBLIC; GRANT USAGE ON SCHEMA wokker_stoplists_plan TO wokker_fixture_reader; GRANT SELECT ON wokker_stoplists_plan.fixture_rows TO wokker_fixture_reader; ALTER TABLE wokker_stoplists_plan.fixture_rows ENABLE ROW LEVEL SECURITY; ALTER TABLE wokker_stoplists_plan.fixture_rows FORCE ROW LEVEL SECURITY; CREATE POLICY fixture_read ON wokker_stoplists_plan.fixture_rows FOR SELECT TO wokker_fixture_reader USING (id<5)"
    $null=Sql 'wokker_fixture_source' 'CREATE SEQUENCE wokker_stoplists_plan.fixture_seq; SELECT setval(''wokker_stoplists_plan.fixture_seq'',42,true)'
    $sourceEnv=$dbEnv.Clone();$sourceEnv['PGDATABASE']='wokker_fixture_source'
    $dumpArgs='-Fc -w --strict-names --lock-wait-timeout=5s '+(($schemas|ForEach-Object {'--schema='+$_}) -join ' ')
    $dump=New-PSI $pgDump $dumpArgs $sourceEnv $false $true
    $final=Join-Path $work 'fixture-pg17.age'
    $receipt=Encrypt-Archive $dump $recipient $final 60000
    Assert ($receipt.Length -gt 65536 -and (Get-FileHash -LiteralPath $final -Algorithm SHA256).Hash.ToLowerInvariant() -eq $receipt.Sha256) 'PG archive receipt'
    $restoreEnv=$dbEnv.Clone();$restoreEnv['PGDATABASE']='wokker_fixture_restore'
    $dec=New-PSI $script:age ('-d -i "'+$key+'" "'+$final+'"') @{} $false $true
    $restore=New-PSI $pgRestore '-w --dbname=wokker_fixture_restore --exit-on-error --clean --if-exists' $restoreEnv $true $true
    Invoke-BinaryPair $dec $restore ([IO.Stream]::Null) 60000
    $check="SELECT count(*),md5(string_agg(payload,',' ORDER BY id)) FROM wokker_stoplists_plan.fixture_rows"
    Assert ((Sql 'wokker_fixture_source' $check) -eq (Sql 'wokker_fixture_restore' $check)) 'restored data parity'
    $acl="SELECT pg_get_userbyid(c.relowner),c.relrowsecurity,c.relforcerowsecurity,has_table_privilege('wokker_fixture_reader',c.oid,'SELECT'),has_table_privilege('wokker_fixture_denied',c.oid,'SELECT'),(SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='wokker_stoplists_plan' AND c.relname='fixture_rows'"
    $srcAcl=Sql 'wokker_fixture_source' $acl;$dstAcl=Sql 'wokker_fixture_restore' $acl
    Assert ($srcAcl -eq 'wokker_fixture_owner|t|t|t|f|1' -and $dstAcl -eq $srcAcl) 'owner/ACL/RLS parity'
    Assert ((Sql 'wokker_fixture_restore' "SET ROLE wokker_fixture_reader; SELECT count(*) FROM wokker_stoplists_plan.fixture_rows; RESET ROLE") -match '(?m)^4\r?$') 'RLS behavior'
    Assert ((Sql 'wokker_fixture_restore' "SELECT last_value,is_called FROM wokker_stoplists_plan.fixture_seq") -eq '42|t') 'sequence parity'
    Assert ((Sql 'wokker_fixture_restore' "SELECT count(*) FROM pg_namespace WHERE nspname='fixture_managed'") -eq '0') 'managed schema copied'
    Verify-PrivateAcl $final
    Write-Output 'PASS actual portable Windows PG17 TLS custom dump -> age -> byte-safe independent database restore, owner/ACL/RLS/sequence/data'
} finally {
    # Runner-only cleanup; no source credentials or real data ever present.
    if($serviceStarted) { try { Stop-Service -Name 'postgresql-x64-17' -Force -ErrorAction Stop } catch {} }
    if($null -ne $service) { try { Set-Service -Name 'postgresql-x64-17' -StartupType Disabled } catch {} }
    if($restoreConfig -and $null -ne $oldAuto) {
        try {
            [IO.File]::WriteAllBytes($autoPath,$oldAuto)
            foreach($n in $fixtureNames) { $p=Join-Path $pgData $n;if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p -Force} }
        } catch {}
    }
    [Console]::InputEncoding=$oldInputEncoding
    if(Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
