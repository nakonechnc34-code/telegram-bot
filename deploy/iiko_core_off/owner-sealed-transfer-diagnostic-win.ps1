param(
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$TransferNonce,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$KeyId,
 [Parameter(Mandatory=$true)][string]$PublicModulus,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$PriorNonce,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$PriorProof,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')][string]$AppId,
 [Parameter(Mandatory=$true)][string]$ExpiresUtc,
 [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$PublicOrderSha
)
$ErrorActionPreference='Stop'
function IsTrim([int]$c) { return (($c -ge 9 -and $c -le 13) -or ($c -ge 28 -and $c -le 32) -or $c -in 133,160,5760,8232,8233,8239,8287,12288 -or ($c -ge 8192 -and $c -le 8202)) }
function ReadAscii([Security.SecureString]$Secure,[int]$Max,[bool]$Exact) {
    $p=[IntPtr]::Zero;$result=$null;$ok=$false
    try {
        $p=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
        $a=0;$b=$Secure.Length
        while($a -lt $b -and (IsTrim ([Runtime.InteropServices.Marshal]::ReadInt16($p,2*$a) -band 65535))){$a++}
        while($b -gt $a -and (IsTrim ([Runtime.InteropServices.Marshal]::ReadInt16($p,2*($b-1)) -band 65535))){$b--}
        $len=$b-$a
        if($len -lt 1 -or $len -gt $Max -or ($Exact -and $len -ne $Max)){throw 'HOLD input format'}
        $result=New-Object byte[] $len
        for($i=0;$i -lt $len;$i++){
            $c=[Runtime.InteropServices.Marshal]::ReadInt16($p,2*($a+$i)) -band 65535
            if($c -lt 33 -or $c -gt 126){throw 'HOLD input format'}
            $result[$i]=[byte]$c
        }
        $ok=$true;return ,$result
    } finally {
        if(-not $ok -and $null -ne $result){[Array]::Clear($result,0,$result.Length)}
        if($p -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p)}
        $Secure.Dispose()
    }
}
function FromHex([string]$h) { [byte[]]$b=@(0..31|ForEach-Object{[Convert]::ToByte($h.Substring(2*$_,2),16)});return ,$b }
function ToHex([byte[]]$b){return [BitConverter]::ToString($b).Replace('-','').ToLowerInvariant()}
function Digest([byte[]]$b){$h=[Security.Cryptography.SHA256]::Create();try{return (ToHex ($h.ComputeHash($b)))}finally{$h.Dispose()}}
$api=$null;$secret=$null;$payload=$null;$hm=$null;$rsa=$null
try {
    $orderFields=@($TransferNonce,$KeyId,$PublicModulus,$PriorNonce,$PriorProof,$AppId,$ExpiresUtc)
    if($orderFields|Where-Object{$_ -match '[^\x20-\x7e]'}){throw 'HOLD public order format'}
    $order=[Text.Encoding]::ASCII.GetBytes("wokker-sealed-public-v2`0"+($orderFields -join "`n"))
    if((Digest $order) -cne $PublicOrderSha){throw 'HOLD public order pin'}
    Write-Host 'SEALED_PUBLIC_ORDER_PIN_OK'
    $expires=[DateTimeOffset]::Parse($ExpiresUtc,[Globalization.CultureInfo]::InvariantCulture)
    if($expires.Offset -ne [TimeSpan]::Zero -or [DateTimeOffset]::UtcNow -ge $expires){throw 'HOLD expired'}
    $mod=[Convert]::FromBase64String($PublicModulus)
    if($mod.Length -ne 512 -or ($mod[0] -band 128) -eq 0){throw 'HOLD recipient format'}
    [byte[]]$pub=[Text.Encoding]::ASCII.GetBytes("wokker-rsa-oaep256-v1`0")+$mod+@(1,0,1)
    if((Digest $pub) -cne $KeyId){throw 'HOLD recipient pin'}
    if([Guid]::Parse($AppId).ToString() -cne $AppId){throw 'HOLD approved app ID'}
    $rsa=New-Object Security.Cryptography.RSACng
    $params=New-Object Security.Cryptography.RSAParameters
    $params.Modulus=$mod;$params.Exponent=[byte[]](1,0,1);$rsa.ImportParameters($params)
    Write-Host 'Sealed candidate only: no iiko calls, no database, no deployment. Existing App ID is pinned.'
    Write-Host 'Only encrypted ciphertext will be sent to the server. Enter confirms candidate preparation; Ctrl+C cancels.'
    $api=ReadAscii (Read-Host 'Current API Key (hidden, paste here, Enter)' -AsSecureString) 32 $true
    $hm=New-Object Security.Cryptography.HMACSHA256;$hm.Key=$api
    [byte[]]$msg=[Text.Encoding]::ASCII.GetBytes("wokker-api-key-compare-v1`0")+(FromHex $PriorNonce)
    if((ToHex ($hm.ComputeHash($msg))) -cne $PriorProof){throw 'HOLD prior proof mismatch'}
    $secret=ReadAscii (Read-Host 'Current Client Secret for approved app (hidden, paste here, Enter)' -AsSecureString) 256 $false
    [byte[]]$prefix=[Text.Encoding]::ASCII.GetBytes("wokker-iiko-transfer-v1`0")+(FromHex $TransferNonce)+(FromHex $KeyId)+[Text.Encoding]::ASCII.GetBytes($AppId)
    $payload=New-Object byte[] ($prefix.Length+32+2+$secret.Length)
    $pos=0;[Array]::Copy($prefix,0,$payload,$pos,$prefix.Length);$pos+=$prefix.Length
    [Array]::Copy($api,0,$payload,$pos,32);$pos+=32
    $payload[$pos]=[byte]($secret.Length -shr 8);$pos++
    $payload[$pos]=[byte]($secret.Length -band 255);$pos++
    [Array]::Copy($secret,0,$payload,$pos,$secret.Length)
    if([DateTimeOffset]::UtcNow -ge $expires){throw 'HOLD expired'}
    $cipher=$rsa.Encrypt($payload,[Security.Cryptography.RSAEncryptionPadding]::OaepSHA256)
    if($cipher.Length -ne 512){throw 'HOLD ciphertext size'}
    Write-Output ("SEALED_PACKET "+(Digest $cipher)+" "+[Convert]::ToBase64String($cipher))
} catch {
    Write-Output 'SEALED_TRANSFER_HOLD_NO_CIPHERTEXT'
    return
} finally {
    if($null -ne $rsa){$rsa.Dispose()}
    if($null -ne $hm){$hm.Dispose()}
    if($null -ne $api){[Array]::Clear($api,0,$api.Length)}
    if($null -ne $secret){[Array]::Clear($secret,0,$secret.Length)}
    if($null -ne $payload){[Array]::Clear($payload,0,$payload.Length)}
}
