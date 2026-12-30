# Public binary challenge only; no database, no stored key or plaintext file.
[CmdletBinding(DefaultParameterSetName='None')]
param(
 [Parameter(ParameterSetName='Owner',Mandatory=$true)][switch]$OwnerPassphraseChallenge,
 [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][switch]$SyntheticPassphraseChallenge,
 [Parameter(ParameterSetName='Synthetic',Mandatory=$true)][string]$SyntheticRoot
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
function Assert($Condition,[string]$Code){if(-not $Condition){throw "HOLD $Code"}}
Assert ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -ge 1 -and [Environment]::Is64BitProcess) 'PS5.1_X64'
$fixture=$false
if($OwnerPassphraseChallenge){
 Assert ($env:GITHUB_ACTIONS -ne 'true') 'OWNER_ON_CI'
 $root='D:\WOKKER-portable-17.12-age1.4.0'
} elseif($SyntheticPassphraseChallenge -and $env:GITHUB_ACTIONS -eq 'true' -and $env:WOKKER_WINDOWS_BACKUP_SYNTHETIC -eq '1'){
 $fixture=$true
 $temp=[IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\')+'\'
 $root=[IO.Path]::GetFullPath($SyntheticRoot)
 Assert ($root.StartsWith($temp,[StringComparison]::OrdinalIgnoreCase) -and [IO.Path]::GetDirectoryName($root).TrimEnd('\')+'\' -eq $temp -and [IO.Path]::GetFileName($root) -match '^wokker-win-fixture-[a-f0-9]{32}$') 'SYNTHETIC_ROOT'
} else { throw 'HOLD EXPLICIT_OPT_IN_REQUIRED' }
trap {
 if($fixture){
  $code=$_.Exception.Message
  if($code -match 'fixture console (allocation|not isolated|initial echo|open|mode|input)'){$code='HOLD FIXTURE_CONSOLE_'+$Matches[1].ToUpperInvariant().Replace(' ','_')}elseif($code -notmatch '^HOLD [A-Z0-9_]+$'){$code='HOLD SYNTHETIC_CONSOLE_FAILURE'}
  $failure=Join-Path $root 'passphrase-console-failure.txt'
  $detail=$_.Exception.Message.Replace($root,'<fixture>').Replace('FixtureOnlyPassphrase2026','<dummy>')
  if($detail.Length -gt 800){$detail=$detail.Substring(0,800)}
  $detail=$detail -replace '[^ -~]',' '
  try{[IO.File]::WriteAllText($failure,($code+' line '+$_.InvocationInfo.ScriptLineNumber+' '+$detail),[Text.Encoding]::ASCII)}catch{}
 }
 throw
}
if(-not $fixture){Assert (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected -and $Host.Name -eq 'ConsoleHost') 'DIRECT_CONSOLE_REQUIRED'}
$age=Join-Path $root 'age\age.exe';$zipPath=if($fixture){Join-Path $root 'age-v1.4.0-windows-amd64.zip'}else{Join-Path $root 'age.zip'}
foreach($p in @($root,$age,$zipPath)){
 $acl=Get-Acl -LiteralPath $p
 $allowed=@([Security.Principal.WindowsIdentity]::GetCurrent().User.Value,'S-1-5-18')
 $rules=$acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
 Assert ($rules.Count -ge 1) 'PRIVATE_ACL_MISSING'
 foreach($rule in $rules){Assert ($allowed -contains $rule.IdentityReference.Value) 'PRIVATE_ACL_PRINCIPAL'}
}
Assert ((Get-Acl -LiteralPath $root).AreAccessRulesProtected) 'PRIVATE_ROOT_ACL'
Assert ((Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash -ceq '127128B0B996B289F83515CF623665C720260CBFBB3546FBF5954E5F50B7B45F') 'AGE_ARCHIVE_HASH'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z=[IO.Compression.ZipFile]::OpenRead($zipPath)
try{
 $entries=@($z.Entries|Where-Object {@('age/age.exe','age.exe') -ccontains $_.FullName.Replace('\','/')})
 Assert ($entries.Count -eq 1) 'AGE_ARCHIVE_LAYOUT'
 $sha=[Security.Cryptography.SHA256]::Create();$stream=$entries[0].Open()
 try{$expected=([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-','')}finally{$stream.Dispose();$sha.Dispose()}
 Assert ((Get-FileHash -LiteralPath $age -Algorithm SHA256).Hash -ceq $expected) 'AGE_EXECUTABLE_HASH'
}finally{$z.Dispose()}
Assert ((Get-AuthenticodeSignature -LiteralPath $age).Status.ToString() -in @('Valid','NotSigned')) 'AGE_PE_SIGNATURE'
$version=& $age --version
Assert ($LASTEXITCODE -eq 0 -and ($version -join '').Trim() -ceq 'v1.4.0') 'AGE_VERSION'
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
  string text="";for(int i=0;i<lines;i++)text+="FixtureOnlyPassphrase2026\r";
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
function Finish-Pair($Process,$InputTask,$OutputTask,$ErrorTask){
 Assert ($InputTask.Wait(180000)) 'AGE_INPUT_TIMEOUT';[void]$InputTask.GetAwaiter().GetResult()
 $Process.StandardInput.BaseStream.Close()
 Assert ($OutputTask.Wait(180000) -and $Process.WaitForExit(180000) -and $ErrorTask.Wait(2000)) 'AGE_OUTPUT_TIMEOUT'
 [void]$OutputTask.GetAwaiter().GetResult()
 Assert ($Process.ExitCode -eq 0) 'AGE_STATUS'
}
# Deterministic meaningless binary challenge; no files or database involved.
$bytes=New-Object byte[] 262147;for($i=0;$i -lt $bytes.Length;$i++){$bytes[$i]=[byte]($i % 256)}
$source=[IO.MemoryStream]::new($bytes,$false);$cipher=New-Object IO.MemoryStream;$plain=New-Object IO.MemoryStream;$p=$null
try{
 if(-not $fixture){Write-Host 'Enter YOUR strong nonempty backup passphrase twice. Never press Enter on an empty prompt. No chat, screenshots or transcript.'}
 $p=Start-Age '-p';$stderr=$p.StandardError.ReadToEndAsync()
 Wait-FixturePrompt $p 2
 Read-Header $p $cipher
 $send=$source.CopyToAsync($p.StandardInput.BaseStream,65536);$receive=$p.StandardOutput.BaseStream.CopyToAsync($cipher,65536)
 Finish-Pair $p $send $receive $stderr
 Kill-Proc $p;$p=$null
 Assert ($cipher.Length -gt $bytes.Length) 'CIPHER_SIZE'
 $cipher.Position=0
 if(-not $fixture){Write-Host 'Enter the same passphrase again to prove recovery of this synthetic challenge.'}
 $p=Start-Age '-d';$stderr=$p.StandardError.ReadToEndAsync()
 $send=$cipher.CopyToAsync($p.StandardInput.BaseStream,65536);$receive=$p.StandardOutput.BaseStream.CopyToAsync($plain,65536)
 Wait-FixturePrompt $p 1
 Finish-Pair $p $send $receive $stderr
 Assert ($plain.Length -eq $bytes.Length) 'CHALLENGE_LENGTH'
 $sha=[Security.Cryptography.SHA256]::Create()
 try{Assert ([Convert]::ToBase64String($sha.ComputeHash($plain.ToArray())) -ceq [Convert]::ToBase64String($sha.ComputeHash($bytes))) 'CHALLENGE_DIGEST'}finally{$sha.Dispose()}
 if($fixture){
  $receipt=Join-Path $root 'passphrase-console-receipt.txt'
  $f=[IO.FileStream]::new($receipt,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
  try{$b=[Text.Encoding]::ASCII.GetBytes('PASSPHRASE_CHALLENGE_OK_NO_DB');$f.Write($b,0,$b.Length)}finally{$f.Dispose()}
 }
 Write-Output 'PASSPHRASE_CHALLENGE_OK_NO_DB'
}finally{Kill-Proc $p;$source.Dispose();$cipher.Dispose();$plain.Dispose()}
if($fixture){exit 0} # explicit synthetic child exit after successful receipt and cleanup
