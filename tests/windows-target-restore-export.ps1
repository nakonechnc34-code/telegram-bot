# DOT-SOURCED only after standalone #907 Windows synthetic backup tests.
Assert ($env:GITHUB_ACTIONS -eq 'true' -and $env:WOKKER_WINDOWS_BACKUP_SYNTHETIC -eq '1' -and $env:WOKKER_TARGET_RESTORE_CROSS_PLATFORM -eq '1') 'cross-platform synthetic intent'
Assert ($work.StartsWith([IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')+'\',[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetFileName($work) -match '^wokker-win-fixture-[a-f0-9]{32}$') 'cross-platform synthetic root'
$scopeRepo=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\scope-fixture'))
$scopeRef='e3e69181f2d83150debf58b59e640e60f2a39fb9'
$actualRef=& git -C $scopeRepo rev-parse HEAD
Assert ($LASTEXITCODE -eq 0 -and ($actualRef -join '').Trim() -ceq $scopeRef) 'exact #880 fixture source'
$scopeFixtures=Join-Path $scopeRepo 'tests\fixtures'
# All databases and roles below are newly-created names in the existing
# disposable Windows GitHub runner cluster, NEVER on the owner's source.
$null=Sql 'postgres' 'DROP DATABASE wokker_fixture_source'
$null=Sql 'postgres' 'DROP DATABASE wokker_fixture_restore'
$roleCreate=@(
 'CREATE ROLE wokker_app_owner NOLOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_push_news_definer NOLOGIN INHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_push_news_sender LOGIN INHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_stoplist_plan_owner NOLOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_stoplist_plan_writer NOLOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_yandex_runtime LOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_yandex_storage NOLOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE wokker_yandex_verifier NOLOGIN NOINHERIT NOBYPASSRLS',
 'CREATE ROLE anon NOLOGIN','CREATE ROLE authenticated NOLOGIN','CREATE ROLE service_role NOLOGIN'
)
foreach($sql in $roleCreate){$null=Sql 'postgres' $sql}
foreach($name in @('wokker_fixture_source','wokker_fixture_restore')){
 $null=Sql 'postgres' ("CREATE DATABASE $name WITH TEMPLATE template0 OWNER wokker_app_owner ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'en-US'")
 $null=Sql 'postgres' ("REVOKE ALL ON DATABASE $name FROM PUBLIC")
 $null=Sql $name 'CREATE SCHEMA extensions; CREATE EXTENSION pgcrypto WITH SCHEMA extensions; CREATE EXTENSION "uuid-ossp" WITH SCHEMA extensions; CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions; REVOKE ALL ON SCHEMA extensions FROM PUBLIC'
 Assert ((Sql $name "SELECT datlocprovider='i' AND datlocale='en-US' AND datcollversion IS NOT DISTINCT FROM pg_database_collation_actual_version(oid) FROM pg_database WHERE datname=current_database()") -ceq 't') 'Windows ICU fixture'
}
$null=Sql 'postgres' 'GRANT CREATE ON DATABASE wokker_fixture_source TO wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier'
function ScopeSqlFile([string]$File){
 $scopeEnv=$dbEnv.Clone();$scopeEnv['PGDATABASE']='wokker_fixture_source';$scopeEnv['PGCLIENTENCODING']='UTF8'
 (Invoke-Text $psql ('-X -w -q -At -v ON_ERROR_STOP=1 -f "'+$File+'"') $scopeEnv).Trim()
}
$null=ScopeSqlFile (Join-Path $scopeFixtures 'pg17_migration_source.sql')
$null=Sql 'postgres' 'REVOKE CREATE ON DATABASE wokker_fixture_source FROM wokker_stoplist_plan_owner,wokker_yandex_storage,wokker_yandex_verifier'
Assert ((ScopeSqlFile (Join-Path $scopeFixtures 'pg17_migration_acl_guard.sql')) -ceq '0') 'exact fixture ACL guard'
Assert ((ScopeSqlFile (Join-Path $scopeFixtures 'pg17_migration_dependency_check.sql')) -ceq '0') 'exact fixture dependency guard'
$artifact=Join-Path $env:RUNNER_TEMP 'wokker-target-restore-artifact'
New-PrivateDir $artifact
function Write-Manifest([string]$Name,[string]$Value){
 Assert ($Value.Length -gt 0) 'empty cross-platform manifest'
 $path=Join-Path $artifact $Name
 Assert (-not(Test-Path -LiteralPath $path)) 'cross-platform manifest exists'
 [IO.File]::WriteAllText($path,($Value -replace '\r\n',[string][char]10)+[char]10,[Text.UTF8Encoding]::new($false))
}
Write-Manifest 'source.acl' (ScopeSqlFile (Join-Path $scopeFixtures 'pg17_migration_acl_manifest.sql'))
Write-Manifest 'source.catalog' (ScopeSqlFile (Join-Path $scopeFixtures 'pg17_migration_catalog.sql'))
Write-Manifest 'source.data' (ScopeSqlFile (Join-Path $PSScriptRoot 'fixtures\target_passphrase_cross_platform_data.sql'))
$rolesQuery="SELECT rolname,rolcanlogin,rolinherit,rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls FROM pg_roles WHERE rolname IN ('wokker_push_news_definer','wokker_push_news_sender','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer','wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier') ORDER BY 1"
Write-Manifest 'source.roles' (Sql 'postgres' $rolesQuery)
Write-Manifest 'source.ext' (Sql 'wokker_fixture_source' 'SELECT extname,extversion FROM pg_extension ORDER BY 1')
Write-Manifest 'source.locale' (Sql 'wokker_fixture_source' "SELECT current_setting('server_version_num'),datlocprovider,datlocale,datcollversion,pg_database_collation_actual_version(oid) FROM pg_database WHERE datname=current_database()")
# A second invocation dumps the exact #880 app-shape fixture. Only the new
# synthetic ciphertext is published to the Linux test job, no key/raw dump.
$receiptPath=Join-Path $work 'passphrase-db-backup-receipt.txt'
Assert (Test-Path -LiteralPath $receiptPath -PathType Leaf) 'first receipt missing'
Remove-Item -LiteralPath $receiptPath -Force
$crossProc=$null
try{
 $crossErr=Join-Path $work 'cross-platform-native-stderr.txt'
 $argsCross='-NoProfile -File "'+$backupScript+'" -SyntheticDbBackup -SyntheticRoot "'+$work+'"'
 $crossProc=Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList $argsCross -WindowStyle Hidden -RedirectStandardError $crossErr -PassThru
 $null=$crossProc.Handle
 Assert ($crossProc.WaitForExit(360000)) 'cross-platform native backup timeout'
 $crossProc.WaitForExit()
 $crossFailure=Join-Path $work 'passphrase-db-backup-failure.txt'
 if(Test-Path -LiteralPath $crossFailure){Write-Output ([IO.File]::ReadAllText($crossFailure))}
 if($crossProc.ExitCode -ne 0 -and (Test-Path -LiteralPath $crossErr)){ $detail=[IO.File]::ReadAllText($crossErr).Replace($work,'<fixture>').Trim();if($detail.Length -gt 500){$detail=$detail.Substring(0,500)};Write-Output ("PUBLIC_FIXTURE_CROSS_ERROR "+$detail) }
 Assert ($crossProc.ExitCode -eq 0) 'cross-platform native backup exit'
 $fields=([IO.File]::ReadAllText($receiptPath)).Split('|')
 Assert ($fields.Count -eq 3 -and $fields[0] -ceq 'SYNTHETIC_DB_BACKUP_OK') 'cross-platform receipt'
 Assert ($fields[1].StartsWith($work+'\',[StringComparison]::OrdinalIgnoreCase) -and (Get-FileHash -LiteralPath $fields[1] -Algorithm SHA256).Hash -ceq $fields[2]) 'cross-platform ciphertext source'
 $dest=Join-Path $artifact 'scope.dump.age'
 [IO.File]::Copy($fields[1],$dest,$false)
 Assert ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ceq $fields[2]) 'cross-platform ciphertext copied'
} finally { Kill-Proc $crossProc }
# Known fixture metadata + ciphertext. No artifact SQL used in restore.
$names=@('scope.dump.age','source.acl','source.catalog','source.data','source.roles','source.ext','source.locale')
$hashes=foreach($name in $names){$h=(Get-FileHash -LiteralPath (Join-Path $artifact $name) -Algorithm SHA256).Hash.ToLowerInvariant();$h+'  '+$name}
Write-Manifest 'SHA256SUMS' ($hashes -join [char]10)
foreach($name in ($names+@('SHA256SUMS'))){Verify-PrivateAcl (Join-Path $artifact $name)}
Write-Output 'PASS Windows exact #880 app fixture age1.4 passphrase ciphertext and synthetic aggregate manifests exported'
