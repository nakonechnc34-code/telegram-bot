param([Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$Nonce)
$ErrorActionPreference='Stop'
function IsTrim([int]$c) { return (($c -ge 9 -and $c -le 13) -or ($c -ge 28 -and $c -le 32) -or $c -in 133,160,5760,8232,8233,8239,8287,12288 -or ($c -ge 8192 -and $c -le 8202)) }
function GetProof([Security.SecureString]$Secure,[string]$Challenge) {
    $p=[IntPtr]::Zero; $key=$null; $h=$null
    try {
        $p=[Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
        $a=0; $b=$Secure.Length
        while($a -lt $b -and (IsTrim ([Runtime.InteropServices.Marshal]::ReadInt16($p,2*$a) -band 65535))){$a++}
        while($b -gt $a -and (IsTrim ([Runtime.InteropServices.Marshal]::ReadInt16($p,2*($b-1)) -band 65535))){$b--}
        if(($b-$a) -ne 32){return 'FORMAT32=0 NO_DIGEST'}
        $key=New-Object byte[] 32
        for($i=0;$i -lt 32;$i++){
            $c=[Runtime.InteropServices.Marshal]::ReadInt16($p,2*($a+$i)) -band 65535
            if($c -lt 33 -or $c -gt 126){return 'FORMAT32=0 NO_DIGEST'}
            $key[$i]=[byte]$c
        }
        [byte[]]$msg=[Text.Encoding]::ASCII.GetBytes("wokker-api-key-compare-v1`0") + @(0..31|ForEach-Object{[Convert]::ToByte($Challenge.Substring(2*$_,2),16)})
        $h=New-Object System.Security.Cryptography.HMACSHA256
        $h.Key=$key
        $digest=[BitConverter]::ToString($h.ComputeHash($msg)).Replace('-','').ToLowerInvariant()
        $trim=[int](($a -ne 0) -or ($b -ne $Secure.Length))
        return "FORMAT32=1 TRIM_CHANGED=$trim PROOF=$digest"
    } finally {
        if($null -ne $h){$h.Dispose()}
        if($null -ne $key){[Array]::Clear($key,0,$key.Length)}
        if($p -ne [IntPtr]::Zero){[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p)}
        $Secure.Dispose()
    }
}
$secureInput=Read-Host 'API Key (hidden, paste here, Enter)' -AsSecureString
GetProof $secureInput $Nonce
