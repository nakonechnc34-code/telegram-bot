# Read-only source identity check. No DB dump, no records, no writes, no secrets accepted as arguments.
[CmdletBinding(DefaultParameterSetName='None')]
param(
    [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$OwnerIdentityOnly,
    [Parameter(ParameterSetName='Owner',Mandatory=$true)][string]$SourceHost,
    [Parameter(ParameterSetName='Owner',Mandatory=$true)][string]$SourceUser,
    [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][switch]$SyntheticIdentity,
    [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][string]$SyntheticRoot,
    [Parameter(ParameterSetName='Synthetic')][switch]$SyntheticWrongIdentity
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
function Assert($Condition,[string]$Code){if(-not $Condition){throw "HOLD $Code"}}
Assert ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -ge 1 -and [Environment]::Is64BitProcess) 'PS5.1_X64'
$fixture=$false
if($OwnerIdentityOnly){
    Assert ($env:GITHUB_ACTIONS -ne 'true') 'OWNER_MODE_ON_CI'
    Assert (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected -and $Host.Name -eq 'ConsoleHost') 'DIRECT_CONSOLE_REQUIRED'
    Assert ($SourceHost -cmatch '^aws-[0-9]+-[a-z]+-[a-z]+-[0-9]+\.pooler\.supabase\.com$') 'SOURCE_HOST_FORMAT'
    Assert ($SourceUser -cmatch '^postgres\.[a-z0-9]{20}$') 'SOURCE_USER_FORMAT'
    $root='D:\WOKKER-portable-17.12-age1.4.0'
    $ca=Join-Path $root 'supabase-prod-ca-2021.crt'
    Assert ((Get-FileHash -LiteralPath $ca -Algorithm SHA256).Hash -ceq '700723581420DD1AC98FD7E9AC529F0EF210EADCAF87FC868A3AD7D114C2F3B7') 'CA_HASH'
    $hostName=$SourceHost;$port='5432';$userName=$SourceUser;$dbName='postgres'
} elseif($SyntheticIdentity -and $env:GITHUB_ACTIONS -eq 'true' -and $env:WOKKER_WINDOWS_BACKUP_SYNTHETIC -eq '1'){
    $fixture=$true
    $temp=[IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')+'\'
    $root=[IO.Path]::GetFullPath($SyntheticRoot)
    Assert ($root.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetDirectoryName($root).TrimEnd('\')+'\' -eq $temp -and [IO.Path]::GetFileName($root) -match '^wokker-win-fixture-[a-f0-9]{32}$') 'SYNTHETIC_ROOT'
    $ca=Join-Path $root 'fixture-ca.crt'
    $hostName='localhost';$port='55432';$userName='postgres';$dbName=if($SyntheticWrongIdentity){'template1'}else{'postgres'}
} else { throw 'HOLD EXPLICIT_OPT_IN_REQUIRED' }
$psql=Join-Path $root 'pg\psql.exe'
Assert ((Get-AuthenticodeSignature -LiteralPath $psql).Status.ToString() -eq 'Valid') 'PSQL_SIGNATURE'
foreach($p in @($root,$psql,$ca)){
    $acl=Get-Acl -LiteralPath $p
    $allowed=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18')
    $rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
    Assert ($rules.Count -ge 1) 'PRIVATE_ACL_MISSING'
    foreach($rule in $rules){Assert ($allowed -contains $rule.IdentityReference.Value) 'PRIVATE_ACL_PRINCIPAL'}
}
Assert ((Get-Acl -LiteralPath $root).AreAccessRulesProtected) 'PRIVATE_ROOT_ACL'
$passfile=Join-Path $root 'must-not-exist.pgpass'
Assert (-not(Test-Path -LiteralPath $passfile)) 'PASSWORD_FILE_EXISTS'
# Fixed catalog-only SQL and fixed public status codes. Never expose source data or identity fields.
$sql=@'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='2s';
SELECT CASE
 WHEN current_database()<>'postgres' OR current_user<>'postgres' OR session_user<>'postgres'
   OR current_setting('server_version_num')::int/10000<>17
   OR NOT EXISTS (SELECT 1 FROM pg_database WHERE datname=current_database() AND pg_get_userbyid(datdba)=current_user)
   OR current_setting('transaction_read_only')<>'on'
 THEN 'HOLD_SOURCE_IDENTITY_READONLY'
 WHEN NOT COALESCE((SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()),false)
 THEN 'HOLD_SOURCE_BACKEND_TLS_FALSE'
 ELSE 'SOURCE_LOGIN_OWNER_PG17_BACKEND_TLS_READONLY_OK'
 END;
ROLLBACK;
'@
$previous=@{}
try{
    # Never accept a password or service file from ambient environment.
    foreach($item in @(Get-ChildItem Env: | Where-Object Name -Like 'PG*')){
        if($fixture){$previous[$item.Name]=$item.Value}
        Remove-Item -LiteralPath ('Env:'+$item.Name)
    }
    $env:PGHOST=$hostName;$env:PGPORT=$port;$env:PGDATABASE=$dbName;$env:PGUSER=$userName
    $env:PGSSLMODE='verify-full';$env:PGSSLROOTCERT=$ca;$env:PGSSLMINPROTOCOLVERSION='TLSv1.2'
    $env:PGGSSENCMODE='disable';$env:PGSSLCERTMODE='disable';$env:PGCONNECT_TIMEOUT='10'
    $env:PGAPPNAME='WOKKER_MIGRATION_IDENTITY_ONLY';$env:PGPASSFILE=$passfile
    if($fixture){
        $env:PGHOSTADDR='127.0.0.1'
        $env:PGPASSWORD='root' # public ephemeral GitHub runner fixture only
        & $psql -X -w -q -At -v 'ON_ERROR_STOP=1' -c $sql
    } else {
        # Native psql reads the password on the real Windows console, with echo
        # disabled. No PowerShell variable, capture, argv, stdin pipe, or password file.
        & $psql -X -W -q -At -v 'ON_ERROR_STOP=1' -c $sql
    }
    Assert ($LASTEXITCODE -eq 0) 'SOURCE_IDENTITY_CONNECTION'
} finally {
    foreach($item in @(Get-ChildItem Env: | Where-Object Name -Like 'PG*')){Remove-Item -LiteralPath ('Env:'+$item.Name)}
    if($fixture){foreach($k in $previous.Keys){Set-Item -LiteralPath ('Env:'+$k) -Value $previous[$k]}}
}
