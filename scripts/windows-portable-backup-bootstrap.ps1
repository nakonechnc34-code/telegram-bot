# Public portable tools only. No DB connection, backup, credentials, install or services.
[CmdletBinding(DefaultParameterSetName='None')]
param(
    [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$OwnerPortableOnly,
    [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][switch]$SyntheticBootstrap,
    [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][string]$SyntheticRoot
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -lt 1 -or
    -not [Environment]::Is64BitProcess) { throw 'STOP PS5.1 x64 required' }
if ($OwnerPortableOnly) {
    if ($env:GITHUB_ACTIONS -eq 'true') { throw 'STOP owner mode on CI' }
    $script:work='D:\WOKKER-portable-17.12-age1.4.0'
} elseif ($SyntheticBootstrap -and $env:GITHUB_ACTIONS -eq 'true' -and
          $env:WOKKER_WINDOWS_BOOTSTRAP_SYNTHETIC -eq '1') {
    $temp=[IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')+'\'
    $script:work=[IO.Path]::GetFullPath($SyntheticRoot)
    if (-not $script:work.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetDirectoryName($script:work).TrimEnd('\')+'\' -ne $temp) { throw 'STOP synthetic temp root' }
} else { throw 'STOP explicit opt-in required' }
$drive=[IO.Path]::GetPathRoot($script:work).Substring(0,1)
if ((Get-Volume -DriveLetter $drive).FileSystem -ne 'NTFS') { throw 'STOP NTFS required' }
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
        # EDB includes other bundled PostgreSQL clients, e.g. pgAdmin.
        # Select the actual top-level PostgreSQL bin only, never by recursive basename.
        $prefixes=if($IncludeDlls){@('pgsql/bin/','bin/')}else{@('age/','')}
        $first=@($zip.Entries | Where-Object {
            $candidate=$_.FullName.Replace('\','/')
            ($prefixes | ForEach-Object { $_ + $Executables[0] }) -ccontains $candidate
        })
        if($first.Count -ne 1){
            foreach($known in @($zip.Entries | Where-Object { $_.Name -eq $Executables[0] })){
                Write-Output ("OFFICIAL_ARCHIVE_CLIENT_LAYOUT " + $known.FullName)
            }
        }
        Assert ($first.Count -eq 1) 'portable archive layout'
        $firstPath=$first[0].FullName.Replace('\','/')
        $prefix=$firstPath.Substring(0,$firstPath.Length-$first[0].Name.Length)
        foreach($entry in $zip.Entries) {
            $entryPath=$entry.FullName.Replace('\','/')
            if(-not $entryPath.StartsWith($prefix,[StringComparison]::Ordinal)){continue}
            $name=$entryPath.Substring($prefix.Length)
            if($name -notmatch '^[A-Za-z0-9_.-]+$'){continue}
            $allowed = ($Executables -contains $name) -or ($IncludeDlls -and $name.EndsWith('.dll',[StringComparison]::OrdinalIgnoreCase))
            if(-not $allowed){continue}
            $outPath=Join-Path $Destination $name
            $entryInput=$null;$entryOutput=$null
            try {
                $entryInput=$entry.Open()
                $entryOutput=[IO.FileStream]::new($outPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
                $entryInput.CopyTo($entryOutput,65536)
                Assert ($entryOutput.Length -eq $entry.Length) 'portable extraction length'
            } finally { if($null -ne $entryOutput){$entryOutput.Dispose()};if($null -ne $entryInput){$entryInput.Dispose()} }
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

New-PrivateDir $script:work
Verify-PrivateAcl $script:work
$pgZip=Join-Path $script:work 'pg.zip'
$ageZip=Join-Path $script:work 'age.zip'
# The exact age archive digest was verified against its publisher Sigsum proof
# independently in Linux and in Windows PS5.1 CI #907 at 897e09db.
Fetch-PublicArtifact 'https://get.enterprisedb.com/postgresql/postgresql-17.12-4-windows-x64-binaries.zip' $pgZip 'a8cc32b7b87f849fe02f53a07a08f5f3fea1941bd607d347f1454e0502806a08'
Fetch-PublicArtifact 'https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-windows-amd64.zip' $ageZip '127128b0b996b289f83515cf623665c720260cbfbb3546fbf5954e5f50b7b45f'
$pgRoot=Join-Path $script:work 'pg';$ageRoot=Join-Path $script:work 'age'
Expand-PortableClients $pgZip $pgRoot @('pg_dump.exe','psql.exe','pg_restore.exe') $true
Expand-PortableClients $ageZip $ageRoot @('age.exe','age-keygen.exe') $false
foreach($name in @('pg_dump.exe','psql.exe','pg_restore.exe')) {
    $exe=Join-Path $pgRoot $name
    Assert ((Get-AuthenticodeSignature -LiteralPath $exe).Status.ToString() -eq 'Valid') 'EDB Authenticode'
    $version=Invoke-Text $exe '--version'
    Assert ($version -match '17\.12') 'EDB version'
    Write-Output ("PASS " + $version.Trim())
}
foreach($name in @('age.exe','age-keygen.exe')) { Check-Authenticode (Join-Path $ageRoot $name) }
Assert ((Invoke-Text (Join-Path $ageRoot 'age.exe') '--version').Trim() -eq 'v1.4.0') 'age version'
# Exact already-reviewed public CA bytes; never changes the Windows trust store.
$ca=Join-Path $script:work 'supabase-prod-ca-2021.crt'
$caBytes=[Convert]::FromBase64String('LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCk1JSUR4RENDQXF5Z0F3SUJBZ0lVYkx4TW9kNjJQMmt0Q2lBa3huS0p3dEU5VlBZd0RRWUpLb1pJaHZjTkFRRUwKQlFBd2F6RUxNQWtHQTFVRUJoTUNWVk14RURBT0JnTlZCQWdNQjBSbGJIZGhjbVV4RXpBUkJnTlZCQWNNQ2s1bApkeUJEWVhOMGJHVXhGVEFUQmdOVkJBb01ERk4xY0dGaVlYTmxJRWx1WXpFZU1Cd0dBMVVFQXd3VlUzVndZV0poCmMyVWdVbTl2ZENBeU1ESXhJRU5CTUI0WERUSXhNRFF5T0RFd05UWTFNMW9YRFRNeE1EUXlOakV3TlRZMU0xb3cKYXpFTE1Ba0dBMVVFQmhNQ1ZWTXhFREFPQmdOVkJBZ01CMFJsYkhkaGNtVXhFekFSQmdOVkJBY01DazVsZHlCRApZWE4wYkdVeEZUQVRCZ05WQkFvTURGTjFjR0ZpWVhObElFbHVZekVlTUJ3R0ExVUVBd3dWVTNWd1lXSmhjMlVnClVtOXZkQ0F5TURJeElFTkJNSUlCSWpBTkJna3Foa2lHOXcwQkFRRUZBQU9DQVE4QU1JSUJDZ0tDQVFFQXFRWFcKUXlIT0IrcVIyR0pvYkNxL0NCbVE0MEcwb0RtQ0MzbXpWbm44c3Y0WE5lV3RFNVhjRUwwdVZpaDdKbzREa3gxUQpEbUdIQkgxekRmZ3MycVhpTGI2eHB3L0NLUVB5cFpXMUpzc09UTUlmUXBwTlE4N0s3NVlhMHAyNVkzZVBTMnQyCkd0dkh4TmpVVjZrak9aakVuMnlXRWNCZHBPVkNVWUJWRkJOTUI0WUJIa05SRGEvK1M0dXl3QW9hVFduQ0pMVWkKY3ZUbEhtTXc2eFNRUW4xVWZSUUhrNTBETUNFSjdDeTFSeHJaSnJrWFhSUDNMcVFMMmlqSjZGNHlNZmgrR3liNApPNFhham9Wai8rUjRHd3l3S1lyclM4UHJTTnR3eHI1U3RsUU84eklRVVNNaXEyNndNOG1nRUxGbFMvMzJVY2x0Ck5hUTF4QlJpemt6cFpjdDlEd0lEQVFBQm8yQXdYakFMQmdOVkhROEVCQU1DQVFZd0hRWURWUjBPQkJZRUZLalgKdVhZMzJDenRraEltbmc0eUpOVXRhVVlzTUI4R0ExVWRJd1FZTUJhQUZLalh1WFkzMkN6dGtoSW1uZzR5Sk5VdAphVVlzTUE4R0ExVWRFd0VCL3dRRk1BTUJBZjh3RFFZSktvWklodmNOQVFFTEJRQURnZ0VCQUI4c3B6Tm4rNFZVCnRWeGJkTWFYKzM5WjUwc2M3dUFUbXVzMTZqbW1IamhJSHorbC85R2xKNUtxQU1PeDI2bVBaZ2Z6RzdvbmVMMmIKVlcrV2dZVWtUVDNYRVBGV25UcDJSSndRYW84L3RZUFhXRUpEYzBXVlFIcnBtbldPRktVL2QzTXFCZ0JtNXkrNgpqQjgxVFUvUkcyclZlclBEV1ArMU1NY05OeTA0OTFDVEw1WFFaN0pmREpKOUNDbVhTZHRUbDR1VVFuU3V2L1F4CkNlYTEzQlgyWmdKYzdBdTMwdmloTGh1YjUyRGU0UC80Z29uS3NOSFlkYldqZzdPV0t3TnYveml0R0RWREI5WTIKQ01UeVpLRzNYRXU1R2hsMUxFbkkzUW1FS3NxYUNMdjEyQm5WamJrU2Vac01uZXZKUHMxWWU2VGpqSndkaWs1UApvL2JLaUl6K0ZxOD0KLS0tLS1FTkQgQ0VSVElGSUNBVEUtLS0tLQo=')
$f=[IO.FileStream]::new($ca,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
try { $f.Write($caBytes,0,$caBytes.Length);$f.Flush() } finally { $f.Dispose() }
Assert ((Get-FileHash -LiteralPath $ca -Algorithm SHA256).Hash.ToLowerInvariant() -eq '700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7') 'exact CA hash'
foreach($p in @($script:work,$pgRoot,$ageRoot,$pgZip,$ageZip,$ca)) { Verify-PrivateAcl $p }
Assert (-not(Test-Path (Join-Path $pgRoot 'postgres.exe'))) 'server executable excluded'
Write-Output 'PORTABLE_CLIENTS_VERIFIED_ONLY_NO_DB'
