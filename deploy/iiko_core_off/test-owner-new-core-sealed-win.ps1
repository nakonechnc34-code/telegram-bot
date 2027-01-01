$ErrorActionPreference='Stop'
$scriptDir=$PSScriptRoot
function Sha([byte[]]$b){$h=[Security.Cryptography.SHA256]::Create();try{[BitConverter]::ToString($h.ComputeHash($b)).Replace('-','').ToLowerInvariant()}finally{$h.Dispose()}}
$rsa=New-Object Security.Cryptography.RSACng
try{
 $rsa.KeySize=4096;$pub=$rsa.ExportParameters($false);$nonce='a'*64
 $mod=[Convert]::ToBase64String($pub.Modulus);$keyId=Sha ([Text.Encoding]::ASCII.GetBytes("wokker-rsa-oaep256-v1`0")+$pub.Modulus+@(1,0,1))
 $expires=[DateTimeOffset]::UtcNow.AddMinutes(5).ToString('o');$order=Sha ([Text.Encoding]::ASCII.GetBytes("wokker-core-order-v1`0"+(@($nonce,$keyId,$mod,$expires) -join "`n")))
 $global:WokkerSyntheticMock=@('12345678-1234-1234-1234-123456789abc',('S'*44),('X'*32));$global:WokkerSyntheticIdx=0
 function Read-Host {param([string]$Prompt,[switch]$AsSecureString);if(!$AsSecureString){throw 'plaintext input'};$v=$global:WokkerSyntheticMock[$global:WokkerSyntheticIdx];$global:WokkerSyntheticIdx++;ConvertTo-SecureString $v -AsPlainText -Force}
 $out=& "$scriptDir/owner-new-core-sealed-win.ps1" -Nonce $nonce -KeyId $keyId -PublicModulus $mod -Expires $expires -OrderSha $order
 $parts=$out -split ' ';if($parts.Count -ne 3 -or $parts[0] -cne 'CORE_SEALED_PACKET' -or $global:WokkerSyntheticIdx -ne 3){throw 'packet format'}
 $cipher=[Convert]::FromBase64String($parts[2]);if((Sha $cipher) -cne $parts[1]){throw 'packet digest'}
 $plain=$rsa.Decrypt($cipher,[Security.Cryptography.RSAEncryptionPadding]::OaepSHA256)
 $domain=[Text.Encoding]::ASCII.GetBytes("wokker-core-triplet-v1`0");$n=$domain.Length+64
 if([Text.Encoding]::ASCII.GetString($plain,$n,36) -cne $global:WokkerSyntheticMock[0]){throw 'app mismatch'}
 if([Text.Encoding]::ASCII.GetString($plain,$n+36,32) -cne $global:WokkerSyntheticMock[2]){throw 'api mismatch'}
 if($plain[$n+68] -ne 0 -or $plain[$n+69] -ne 44 -or [Text.Encoding]::ASCII.GetString($plain,$n+70,44) -cne $global:WokkerSyntheticMock[1]){throw 'secret mismatch'}
 $global:WokkerSyntheticIdx=0;$bad=& "$scriptDir/owner-new-core-sealed-win.ps1" -Nonce $nonce -KeyId $keyId -PublicModulus $mod -Expires $expires -OrderSha ('0'*64)
 if($bad -cne 'CORE_SEALED_HOLD_NO_CIPHERTEXT' -or $global:WokkerSyntheticIdx -ne 0){throw 'bad public order allowed'}
 Write-Output 'WINDOWS_CORE_TRIPLET_SYNTHETIC_OK'
}finally{$rsa.Dispose()}
