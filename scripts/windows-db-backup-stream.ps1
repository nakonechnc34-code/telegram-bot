# Explicitly gated database-only baseline backup. No deployment/cutover, no /data.
# Owner mode is never run by CI. It accepts no password or private key.
[CmdletBinding(DefaultParameterSetName='None')]
param(
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$OwnerDbBackupOnly,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][string]$SourceHost,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][string]$SourceUser,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$IdentityPreflightAccepted,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$CatalogScopeAccepted,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$PassphraseChallengeAccepted,
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$ProviderInternalTlsRiskAccepted,
 [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][switch]$SyntheticDbBackup,
 [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][string]$SyntheticRoot
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
function Assert($Condition,[string]$Code){if(-not $Condition){throw "HOLD $Code"}}
Assert ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -ge 1 -and [Environment]::Is64BitProcess) 'PS5.1_X64'
$fixture=$false
if($OwnerDbBackupOnly){
 Assert ($env:GITHUB_ACTIONS -ne 'true') 'OWNER_ON_CI'
 Assert ($IdentityPreflightAccepted -and $CatalogScopeAccepted -and $PassphraseChallengeAccepted -and $ProviderInternalTlsRiskAccepted) 'SEPARATE_APPROVALS_REQUIRED'
 Assert (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected -and $Host.Name -eq 'ConsoleHost') 'DIRECT_CONSOLE_REQUIRED'
 Assert ($SourceHost -cmatch '^aws-[0-9]+-[a-z]+-[a-z]+-[0-9]+\.pooler\.supabase\.com$') 'SOURCE_HOST_FORMAT'
 Assert ($SourceUser -cmatch '^postgres\.[a-z0-9]{20}$') 'SOURCE_USER_FORMAT'
 $root='D:\WOKKER-portable-17.12-age1.4.0';$ca=Join-Path $root 'supabase-prod-ca-2021.crt'
 Assert ((Get-FileHash -LiteralPath $ca -Algorithm SHA256).Hash -ceq '700723581420DD1AC98FD7E9AC529F0EF210EADCAF87FC868A3AD7D114C2F3B7') 'CA_HASH'
 $hostName=$SourceHost;$port='5432';$userName=$SourceUser;$dbName='postgres'
 $ageZip=Join-Path $root 'age.zip';$pgZip=Join-Path $root 'pg.zip'
} elseif($SyntheticDbBackup -and $env:GITHUB_ACTIONS -eq 'true' -and $env:WOKKER_WINDOWS_BACKUP_SYNTHETIC -eq '1'){
 $fixture=$true
 $temp=[IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')+'\';$root=[IO.Path]::GetFullPath($SyntheticRoot)
 Assert ($root.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetDirectoryName($root).TrimEnd('\')+'\' -eq $temp -and [IO.Path]::GetFileName($root) -match '^wokker-win-fixture-[a-f0-9]{32}$') 'SYNTHETIC_ROOT'
 $ca=Join-Path $root 'fixture-ca.crt';$hostName='localhost';$port='55432';$userName='postgres';$dbName='wokker_fixture_source'
 $ageZip=Join-Path $root 'age-v1.4.0-windows-amd64.zip';$pgZip=Join-Path $root 'postgresql-17.12-4-windows-x64-binaries.zip'
} else { throw 'HOLD EXPLICIT_OPT_IN_REQUIRED' }
trap {
 if($fixture){
  $detail=$_.Exception.Message.Replace($root,'<fixture>').Replace('FixtureOnlyPassphrase2026','<dummy>')
  if($detail.Length -gt 500){$detail=$detail.Substring(0,500)}
  $detail=$detail -replace '[^ -~]',' '
  try{[IO.File]::WriteAllText((Join-Path $root 'passphrase-db-backup-failure.txt'),('HOLD line '+$_.InvocationInfo.ScriptLineNumber+' '+$detail),[Text.Encoding]::ASCII)}catch{}
 }
 throw
}
function Verify-PrivateAcl([string]$Path){
 $acl=Get-Acl -LiteralPath $Path
 $allowed=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18')
 $rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
 Assert ($rules.Count -ge 1) 'PRIVATE_ACL_MISSING'
 foreach($rule in $rules){Assert ($allowed -contains $rule.IdentityReference.Value) 'PRIVATE_ACL_PRINCIPAL'}
}
$pgRoot=Join-Path $root 'pg';$ageRoot=Join-Path $root 'age';$age=Join-Path $ageRoot 'age.exe'
$pgDump=Join-Path $pgRoot 'pg_dump.exe';$pgRestore=Join-Path $pgRoot 'pg_restore.exe'
foreach($p in @($root,$pgRoot,$ageRoot,$ageZip,$pgZip,$ca)){Verify-PrivateAcl $p}
Assert ((Get-Acl -LiteralPath $root).AreAccessRulesProtected) 'PRIVATE_ROOT_ACL'
Assert ((Get-FileHash -LiteralPath $ageZip -Algorithm SHA256).Hash -ceq '127128B0B996B289F83515CF623665C720260CBFBB3546FBF5954E5F50B7B45F') 'AGE_ARCHIVE_HASH'
Assert ((Get-FileHash -LiteralPath $pgZip -Algorithm SHA256).Hash -ceq 'A8CC32B7B87F849FE02F53A07A08F5F3FEA1941BD607D347F1454E0502806A08') 'EDB_ARCHIVE_HASH'
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Verify-Extracted([string]$Archive,[string]$Directory,[string[]]$Names,[bool]$Dlls){
 $z=[IO.Compression.ZipFile]::OpenRead($Archive)
 try{
  $prefixes=if($Dlls){@('pgsql/bin/','bin/')}else{@('age/','')}
  $first=@($z.Entries|Where-Object{$candidate=$_.FullName.Replace('\','/');($prefixes|ForEach-Object{$_+$Names[0]}) -ccontains $candidate})
  Assert ($first.Count -eq 1) 'VENDOR_ARCHIVE_LAYOUT'
  $fp=$first[0].FullName.Replace('\','/');$prefix=$fp.Substring(0,$fp.Length-$first[0].Name.Length)
  $seen=@{}
  foreach($entry in $z.Entries){
   $ep=$entry.FullName.Replace('\','/');if(-not $ep.StartsWith($prefix,[StringComparison]::Ordinal)){continue}
   $name=$ep.Substring($prefix.Length);if($name -notmatch '^[A-Za-z0-9_.-]+$'){continue}
   if(($Names -notcontains $name) -and -not($Dlls -and $name.EndsWith('.dll',[StringComparison]::OrdinalIgnoreCase))){continue}
   Assert (-not $seen.ContainsKey($name)) 'VENDOR_DUPLICATE'
   $p=Join-Path $Directory $name;Verify-PrivateAcl $p
   $sha=[Security.Cryptography.SHA256]::Create();$entryStream=$entry.Open()
   try{$expected=([BitConverter]::ToString($sha.ComputeHash($entryStream))).Replace('-','')}finally{$entryStream.Dispose();$sha.Dispose()}
   Assert ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ceq $expected) 'VENDOR_EXTRACTED_HASH'
   $seen[$name]=$true
  }
  foreach($n in $Names){Assert ($seen.ContainsKey($n)) 'VENDOR_CLIENT_MISSING'}
  foreach($item in (Get-ChildItem -LiteralPath $Directory -Force)){Assert (-not $item.PSIsContainer -and $seen.ContainsKey($item.Name)) 'UNEXPECTED_CLIENT_FILE'}
 } finally {$z.Dispose()}
}
Verify-Extracted $pgZip $pgRoot @('pg_dump.exe','psql.exe','pg_restore.exe') $true
Verify-Extracted $ageZip $ageRoot @('age.exe','age-keygen.exe') $false
Assert ((Get-AuthenticodeSignature -LiteralPath $pgDump).Status.ToString() -eq 'Valid') 'EDB_SIGNATURE'
Assert ((Get-AuthenticodeSignature -LiteralPath $age).Status.ToString() -in @('Valid','NotSigned')) 'AGE_PE_SIGNATURE'
$v=& $pgDump --version;Assert ($LASTEXITCODE -eq 0 -and ($v -join '') -match '17\.12') 'PG_VERSION'
$v=& $age --version;Assert ($LASTEXITCODE -eq 0 -and ($v -join '').Trim() -ceq 'v1.4.0') 'AGE_VERSION'
$passfile=Join-Path $root 'must-not-exist.pgpass';Assert (-not(Test-Path -LiteralPath $passfile)) 'PASSWORD_FILE_EXISTS'
$schemas=@('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
$dumpArgs='-Fc -W --strict-names --lock-wait-timeout=5s '+(($schemas|ForEach-Object {'--schema='+$_}) -join ' ')
function Start-Dump {
 $x=New-Object Diagnostics.ProcessStartInfo
 $x.FileName=$pgDump;$x.Arguments=$dumpArgs;$x.WorkingDirectory=$root
 $x.UseShellExecute=$false;$x.CreateNoWindow=$false
 $x.RedirectStandardOutput=$true;$x.RedirectStandardError=$true
 foreach($k in @($x.EnvironmentVariables.Keys)){if($k -match '^PG' -or $k -in @('OPENSSL_CONF','SSL_CERT_FILE','SSL_CERT_DIR')){$x.EnvironmentVariables.Remove($k)}}
 $cfg=@{PGHOST=$hostName;PGPORT=$port;PGDATABASE=$dbName;PGUSER=$userName;PGSSLMODE='verify-full';PGSSLROOTCERT=$ca;PGSSLMINPROTOCOLVERSION='TLSv1.2';PGGSSENCMODE='disable';PGSSLCERTMODE='disable';PGCONNECT_TIMEOUT='10';PGPASSFILE=$passfile;PGAPPNAME=('WOKKER_DB_BASELINE_'+[guid]::NewGuid().ToString('N'));PGOPTIONS='-c default_transaction_read_only=on'}
 if($fixture){$cfg['PGHOSTADDR']='127.0.0.1'}
 foreach($k in $cfg.Keys){$x.EnvironmentVariables[$k]=[string]$cfg[$k]}
 $p=New-Object Diagnostics.Process;$p.StartInfo=$x;Assert ($p.Start()) 'PG_DUMP_START';return $p
}
if($fixture){
 # The isolated CI console receives only a hardcoded PUBLIC dummy phrase.
 # Never executes in owner mode or accepts actual secrets.
 Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class WokkerFixtureConsole {
 [StructLayout(LayoutKind.Explicit, Size=20)]
 struct Record {
  [FieldOffset(0)] public ushort Type;
  [FieldOffset(4)] public int Down;
  [FieldOffset(8)] public ushort Repeat;
  [FieldOffset(10)] public ushort VK;
  [FieldOffset(12)] public ushort Scan;
  [FieldOffset(14)] public ushort Unicode;
  [FieldOffset(16)] public uint State;
 }
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
 static extern SafeFileHandle CreateFile(string s,uint access,uint share,IntPtr sec,uint creation,uint flags,IntPtr template);
 [DllImport("kernel32.dll",SetLastError=true)]
 static extern bool GetConsoleMode(SafeFileHandle h,out uint mode);
 [DllImport("kernel32.dll",SetLastError=true)]
 static extern uint GetConsoleProcessList(uint[] ids,uint count);
 [DllImport("kernel32.dll",SetLastError=true)]
 static extern bool FreeConsole();
 [DllImport("kernel32.dll",SetLastError=true)]
 static extern bool AllocConsole();
 [DllImport("kernel32.dll",EntryPoint="WriteConsoleInputW",SetLastError=true)]
 static extern bool WriteConsoleInput(SafeFileHandle h,Record[] records,uint count,out uint written);
 static SafeFileHandle Input(){var h=CreateFile("CONIN$",0xc0000000,3,IntPtr.Zero,3,0,IntPtr.Zero);if(h.IsInvalid)throw new Exception("fixture console open");return h;}
 public static void EnsureIsolatedConsole(){
  uint[] ids=new uint[8];uint n=GetConsoleProcessList(ids,(uint)ids.Length);
  if(n!=1){if(n>0)FreeConsole();if(!AllocConsole())throw new Exception("fixture console allocation");}
  n=GetConsoleProcessList(ids,(uint)ids.Length);
  if(n!=1 || ids[0]!=(uint)System.Diagnostics.Process.GetCurrentProcess().Id)throw new Exception("fixture console not isolated");
  using(var h=Input()){uint m;if(!GetConsoleMode(h,out m)||(m&4)==0)throw new Exception("fixture console initial echo");}
 }
 public static bool EchoOff(){using(var h=Input()){uint m;if(!GetConsoleMode(h,out m))throw new Exception("fixture console mode");return (m&4)==0;}}
 public static void Push(int lines){
  if(lines!=1 && lines!=2)throw new Exception("fixture lines");
  string text="";for(int i=0;i<lines;i++)text+="FixtureOnlyPassphrase2026\r";PushText(text);
 }
 public static void PushDb(){PushText("root\r");}
 static void PushText(string text){
  var records=new Record[text.Length];
  for(int i=0;i<text.Length;i++){char c=text[i];records[i]=new Record{Type=1,Down=1,Repeat=1,VK=(ushort)Char.ToUpperInvariant(c),Unicode=(ushort)c};}
  using(var h=Input()){uint n;if(!WriteConsoleInput(h,records,(uint)records.Length,out n)||n!=records.Length)throw new Exception("fixture console input");}
 }
}
'@
 [WokkerFixtureConsole]::EnsureIsolatedConsole()
}
function Start-Age([string]$Arguments){
 $x=New-Object Diagnostics.ProcessStartInfo
 $x.FileName=$age;$x.Arguments=$Arguments;$x.WorkingDirectory=$root
 $x.UseShellExecute=$false;$x.CreateNoWindow=$false
 $x.RedirectStandardInput=$true;$x.RedirectStandardOutput=$true;$x.RedirectStandardError=$true
 if($null -ne $x.PSObject.Properties['StandardInputEncoding']){$x.StandardInputEncoding=[Text.UTF8Encoding]::new($false)}
 foreach($k in @($x.EnvironmentVariables.Keys)){if($k -match '^(PG|AGE_)' -or $k -in @('OPENSSL_CONF','SSL_CERT_FILE','SSL_CERT_DIR')){$x.EnvironmentVariables.Remove($k)}}
 $p=New-Object Diagnostics.Process;$p.StartInfo=$x
 Assert ($p.Start()) 'AGE_START';return $p
}
function Kill-Proc($p){if($null -ne $p){try{if(-not $p.HasExited){$p.Kill();[void]$p.WaitForExit(5000)}}catch{};$p.Dispose()}}
function Wait-FixturePrompt($Process,[int]$Lines){
 if(-not $fixture){return}
 $w=[Diagnostics.Stopwatch]::StartNew()
 while(-not [WokkerFixtureConsole]::EchoOff()){
  Assert (-not $Process.HasExited -and $w.ElapsedMilliseconds -lt 15000) 'FIXTURE_NO_ECHO_TIMEOUT'
  Start-Sleep -Milliseconds 30
 }
 [WokkerFixtureConsole]::Push($Lines)
}
function Read-Header($Process,[IO.Stream]$Destination){
 # Binary header arrives after passphrase/KDF, before reading producer bytes.
 $expected=[Text.Encoding]::ASCII.GetBytes('age-encryption.org/v1'+[char]10)
 $buf=New-Object byte[] $expected.Length
 $offset=0;$w=[Diagnostics.Stopwatch]::StartNew()
 while($offset -lt $buf.Length){
  $task=$Process.StandardOutput.BaseStream.ReadAsync($buf,$offset,$buf.Length-$offset)
  while(-not $task.IsCompleted){
   Assert (-not $Process.HasExited -and $w.ElapsedMilliseconds -lt 180000) 'AGE_HEADER_TIMEOUT'
   Start-Sleep -Milliseconds 25
  }
  $count=$task.GetAwaiter().GetResult()
  Assert ($count -gt 0) 'AGE_HEADER_EOF';$offset+=$count
 }
 Assert ([Convert]::ToBase64String($buf) -ceq [Convert]::ToBase64String($expected)) 'AGE_HEADER'
 $Destination.Write($buf,0,$buf.Length)
}

function Wait-FixtureDbPrompt($Process){
 if(-not $fixture){return}
 $w=[Diagnostics.Stopwatch]::StartNew()
 while(-not [WokkerFixtureConsole]::EchoOff()){Assert (-not $Process.HasExited -and $w.ElapsedMilliseconds -lt 15000) 'FIXTURE_DB_PROMPT';Start-Sleep -Milliseconds 30}
 [WokkerFixtureConsole]::PushDb()
}
function Read-PgDumpPrefix($Process){
 $expected=[Text.Encoding]::ASCII.GetBytes('PGDMP');$buf=New-Object byte[] $expected.Length;$offset=0
 $w=[Diagnostics.Stopwatch]::StartNew()
 while($offset -lt $buf.Length){
  $task=$Process.StandardOutput.BaseStream.ReadAsync($buf,$offset,$buf.Length-$offset)
  while(-not $task.IsCompleted){Assert (-not $Process.HasExited -and $w.ElapsedMilliseconds -lt 180000) 'VERIFY_HEADER_TIMEOUT';Start-Sleep -Milliseconds 25}
  $n=$task.GetAwaiter().GetResult();Assert ($n -gt 0) 'VERIFY_HEADER_EOF';$offset+=$n
 }
 Assert ([Convert]::ToBase64String($buf) -ceq [Convert]::ToBase64String($expected)) 'VERIFY_PGDMP_HEADER'
}
$backupDir=Join-Path $root ('backup-'+[guid]::NewGuid().ToString('N'))
Assert (-not(Test-Path -LiteralPath $backupDir)) 'BACKUP_DIR_EXISTS'
[void][IO.Directory]::CreateDirectory($backupDir);Verify-PrivateAcl $backupDir
$partial=Join-Path $backupDir 'wokker-db-baseline.age.partial';$final=Join-Path $backupDir 'wokker-db-baseline.age'
$a=$null;$b=$null;$out=$null;$committed=$false
try{
 $out=[IO.FileStream]::new($partial,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
 if(-not $fixture){Write-Host 'Enter your strong nonempty backup passphrase twice. Never press Enter on an empty prompt. Keep it offline; no screenshots, chat or transcript.'}
 $b=Start-Age '-p';$e2=$b.StandardError.ReadToEndAsync()
 Wait-FixturePrompt $b 2
 Read-Header $b $out
 # Only after the encryption header exists may the source client start.
 if(-not $fixture){Write-Host 'Encryption ready. Now enter the database password at native Password: prompt.'}
 $a=Start-Dump;$e1=$a.StandardError.ReadToEndAsync()
 Wait-FixtureDbPrompt $a
 $p1=$a.StandardOutput.BaseStream.CopyToAsync($b.StandardInput.BaseStream,65536)
 $p2=$b.StandardOutput.BaseStream.CopyToAsync($out,65536)
 $closed=$false;$w=[Diagnostics.Stopwatch]::StartNew()
 while($true){
  Assert ($w.ElapsedMilliseconds -lt 1200000) 'BACKUP_TIMEOUT'
  Assert (-not($p1.IsFaulted -or $p1.IsCanceled -or $p2.IsFaulted -or $p2.IsCanceled)) 'BACKUP_PIPE'
  if(-not $closed -and $p1.IsCompleted){[void]$p1.GetAwaiter().GetResult();$b.StandardInput.BaseStream.Close();$closed=$true}
  if($a.HasExited){Assert ($a.ExitCode -eq 0) 'PG_DUMP_EXIT'}
  if($b.HasExited){Assert ($b.ExitCode -eq 0) 'AGE_EXIT'}
  if($closed -and $p2.IsCompleted -and $a.HasExited -and $b.HasExited){[void]$p2.GetAwaiter().GetResult();break}
  Start-Sleep -Milliseconds 30
 }
 Assert ($e1.Wait(2000) -and $e2.Wait(2000)) 'BACKUP_DIAGNOSTICS'
 $out.Flush($true);Assert ($out.Length -gt 64) 'BACKUP_LENGTH';$out.Dispose();$out=$null
 Kill-Proc $a;$a=$null;Kill-Proc $b;$b=$null
 # Verify the full ciphertext with native passphrase decrypt to a null sink.
 # Only the five byte PostgreSQL custom-format signature is inspected in RAM.
 if(-not $fixture){Write-Host 'Enter the same backup passphrase again to verify recoverability. Nothing will be written in plaintext.'}
 $b=Start-Age ('-d "'+$partial+'"');$e2=$b.StandardError.ReadToEndAsync();$b.StandardInput.BaseStream.Close()
 Wait-FixturePrompt $b 1
 Read-PgDumpPrefix $b
 $drain=$b.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null,65536)
 Assert ($drain.Wait(1200000) -and $b.WaitForExit(120000) -and $e2.Wait(2000)) 'VERIFY_TIMEOUT'
 [void]$drain.GetAwaiter().GetResult();Assert ($b.ExitCode -eq 0) 'VERIFY_AGE_EXIT'
 Kill-Proc $b;$b=$null
 $size=(Get-Item -LiteralPath $partial).Length;$sha=(Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash
 [IO.File]::Move($partial,$final);Assert ((Get-FileHash -LiteralPath $final -Algorithm SHA256).Hash -ceq $sha) 'FINAL_HASH'
 Verify-PrivateAcl $final;$committed=$true
 if($fixture){
  # Independent actual PG17 restore is permitted only on the synthetic runner.
  # The owner path cannot enter this block; no target or credential parameters.
  $restoreProc=$null;$decProc=$null
  try{
   $x=New-Object Diagnostics.ProcessStartInfo
   $x.FileName=$pgRestore;$x.Arguments='-w --dbname=wokker_fixture_restore --exit-on-error --clean --if-exists'
   $x.WorkingDirectory=$root;$x.UseShellExecute=$false;$x.CreateNoWindow=$false
   $x.RedirectStandardInput=$true;$x.RedirectStandardOutput=$true;$x.RedirectStandardError=$true
   if($null -ne $x.PSObject.Properties['StandardInputEncoding']){$x.StandardInputEncoding=[Text.UTF8Encoding]::new($false)}
   foreach($k in @($x.EnvironmentVariables.Keys)){if($k -match '^PG' -or $k -in @('OPENSSL_CONF','SSL_CERT_FILE','SSL_CERT_DIR')){$x.EnvironmentVariables.Remove($k)}}
   $cfg=@{PGHOST='localhost';PGHOSTADDR='127.0.0.1';PGPORT='55432';PGDATABASE='wokker_fixture_restore';PGUSER='postgres';PGPASSWORD='root';PGSSLMODE='verify-full';PGSSLROOTCERT=$ca;PGSSLMINPROTOCOLVERSION='TLSv1.2';PGGSSENCMODE='disable';PGSSLCERTMODE='disable';PGCONNECT_TIMEOUT='3'}
   foreach($k in $cfg.Keys){$x.EnvironmentVariables[$k]=[string]$cfg[$k]}
   $restoreProc=New-Object Diagnostics.Process;$restoreProc.StartInfo=$x;Assert ($restoreProc.Start()) 'FIXTURE_RESTORE_START'
   $re=$restoreProc.StandardError.ReadToEndAsync();$rd=$restoreProc.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null,65536)
   $decProc=Start-Age ('-d "'+$final+'"');$de=$decProc.StandardError.ReadToEndAsync();$decProc.StandardInput.BaseStream.Close()
   Wait-FixturePrompt $decProc 1
   $cp=$decProc.StandardOutput.BaseStream.CopyToAsync($restoreProc.StandardInput.BaseStream,65536)
   Assert ($cp.Wait(120000)) 'FIXTURE_RESTORE_PIPE_TIMEOUT';[void]$cp.GetAwaiter().GetResult();$restoreProc.StandardInput.BaseStream.Close()
   Assert ($decProc.WaitForExit(30000) -and $restoreProc.WaitForExit(120000) -and $rd.Wait(2000) -and $re.Wait(2000) -and $de.Wait(2000)) 'FIXTURE_RESTORE_TIMEOUT'
   Assert ($decProc.ExitCode -eq 0 -and $restoreProc.ExitCode -eq 0) 'FIXTURE_RESTORE_STATUS'
  }finally{Kill-Proc $decProc;Kill-Proc $restoreProc}
  $receipt=Join-Path $root 'passphrase-db-backup-receipt.txt'
  $f=[IO.FileStream]::new($receipt,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
  try{$bytes=[Text.Encoding]::ASCII.GetBytes('SYNTHETIC_DB_BACKUP_OK|'+$final+'|'+$sha);$f.Write($bytes,0,$bytes.Length)}finally{$f.Dispose()}
 }
 Write-Output 'WOKKER_DB_BASELINE_ENCRYPTED_VERIFIED_NO_DATA_DIR'
 Write-Output ('SIZE_BYTES '+$size);Write-Output ('SHA256 '+$sha);Write-Output ('FILE '+$final)
}finally{
 Kill-Proc $a;Kill-Proc $b;if($null -ne $out){$out.Dispose()}
 if(-not $committed -and (Test-Path -LiteralPath $partial)){Remove-Item -LiteralPath $partial -Force}
}

if($fixture){exit 0} # fixture child only
