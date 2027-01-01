param(
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$Nonce,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$KeyId,
 [Parameter(Mandatory=$true)][string]$PublicModulus,
 [Parameter(Mandatory=$true)][string]$Expires,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$OrderSha
)
$ErrorActionPreference='Stop'
function ToHex([byte[]]$b){[BitConverter]::ToString($b).Replace('-','').ToLowerInvariant()}
function FromHex([string]$h){[byte[]]$b=@(0..31|ForEach-Object{[Convert]::ToByte($h.Substring($_*2,2),16)});return ,$b}
function Digest([byte[]]$b){$h=[Security.Cryptography.SHA256]::Create();try{ToHex ($h.ComputeHash($b))}finally{$h.Dispose()}}
function ReadAscii([string]$label,[int]$min,[int]$max){
 $s=Read-Host $label -AsSecureString;$ptr=[IntPtr]::Zero;$result=$null;$ok=$false
 try{$ptr=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($s);if($s.Length -lt $min -or $s.Length -gt $max){throw 'HOLD length'}
  $result=New-Object byte[] $s.Length
  for($i=0;$i -lt $s.Length;$i++){$c=[Runtime.InteropServices.Marshal]::ReadInt16($ptr,$i*2) -band 65535;if($c -lt 33 -or $c -gt 126){throw 'HOLD format'};$result[$i]=[byte]$c}
  $ok=$true;return ,$result
 }finally{if(!$ok -and $null -ne $result){[Array]::Clear($result,0,$result.Length)};if($ptr -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)};$s.Dispose()}
}
$mod=$null;$app=$null;$secret=$null;$api=$null;$payload=$null;$rsa=$null
try{
 $fields=@($Nonce,$KeyId,$PublicModulus,$Expires);if($fields|Where-Object{$_ -match '[^\x20-\x7e]'}){throw 'HOLD order chars'}
 if((Digest ([Text.Encoding]::ASCII.GetBytes("wokker-core-order-v1`0"+($fields -join "`n")))) -cne $OrderSha){throw 'HOLD public order'}
 $expiry=[DateTimeOffset]::Parse($Expires,[Globalization.CultureInfo]::InvariantCulture);if($expiry.Offset -ne [TimeSpan]::Zero -or [DateTimeOffset]::UtcNow -ge $expiry){throw 'HOLD expiry'}
 $mod=[Convert]::FromBase64String($PublicModulus);if($mod.Length -ne 512 -or ($mod[0] -band 128) -eq 0){throw 'HOLD public format'}
 [byte[]]$pub=[Text.Encoding]::ASCII.GetBytes("wokker-rsa-oaep256-v1`0")+$mod+@(1,0,1)
 if((Digest $pub) -cne $KeyId){throw 'HOLD recipient pin'}
 Write-Host 'NEW WOKKER CORE ONLY. Encrypted candidate, no iiko calls. All three values hidden.'
 $app=ReadAscii '1. NEW App ID' 36 36
 $secret=ReadAscii '2. NEW Client Secret' 1 256
 $api=ReadAscii '3. NEW API Key' 32 32
 $id=[Text.Encoding]::ASCII.GetString($app);if([Guid]::Parse($id).ToString() -cne $id -or [Guid]::Parse($id) -eq [Guid]::Empty){throw 'HOLD app ID'}
 [byte[]]$prefix=[Text.Encoding]::ASCII.GetBytes("wokker-core-triplet-v1`0")+(FromHex $Nonce)+(FromHex $KeyId)
 $payload=New-Object byte[] ($prefix.Length+36+32+2+$secret.Length);$p=0
 [Array]::Copy($prefix,0,$payload,$p,$prefix.Length);$p+=$prefix.Length
 [Array]::Copy($app,0,$payload,$p,36);$p+=36
 [Array]::Copy($api,0,$payload,$p,32);$p+=32
 $payload[$p]=[byte]($secret.Length -shr 8);$p++;$payload[$p]=[byte]($secret.Length -band 255);$p++
 [Array]::Copy($secret,0,$payload,$p,$secret.Length)
 $rsa=New-Object Security.Cryptography.RSACng;$rp=New-Object Security.Cryptography.RSAParameters;$rp.Modulus=$mod;$rp.Exponent=[byte[]](1,0,1);$rsa.ImportParameters($rp)
 if([DateTimeOffset]::UtcNow -ge $expiry){throw 'HOLD expired'}
 $cipher=$rsa.Encrypt($payload,[Security.Cryptography.RSAEncryptionPadding]::OaepSHA256);if($cipher.Length -ne 512){throw 'HOLD cipher format'}
 Write-Output ('CORE_SEALED_PACKET '+(Digest $cipher)+' '+[Convert]::ToBase64String($cipher))
}catch{Write-Output 'CORE_SEALED_HOLD_NO_CIPHERTEXT'}finally{
 if($null -ne $rsa){$rsa.Dispose()};if($null -ne $app){[Array]::Clear($app,0,$app.Length)};if($null -ne $secret){[Array]::Clear($secret,0,$secret.Length)};if($null -ne $api){[Array]::Clear($api,0,$api.Length)};if($null -ne $payload){[Array]::Clear($payload,0,$payload.Length)}
}
