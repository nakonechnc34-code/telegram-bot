param(
    [Parameter(Mandatory=$true)][string]$ModulusBase64,
    [Parameter(Mandatory=$true)][string]$NonceHex,
    [Parameter(Mandatory=$true)][string]$PublicKeySha256,
    [Parameter(Mandatory=$true)][string]$ExpiresUtc
)
$ErrorActionPreference = 'Stop'
function New-OwnerSealedCipher {
    param([System.Security.SecureString]$Secret,[byte[]]$Modulus,[byte[]]$Nonce)
    $ptr=[IntPtr]::Zero; $plain=$null; $passwordBytes=$null; $payload=$null; $rsa=$null
    try {
        $ptr=[System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secret)
        $plain=[System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        $utf8=[System.Text.UTF8Encoding]::new($false,$true)
        $passwordBytes=$utf8.GetBytes($plain)
        if ($passwordBytes.Length -lt 1 -or $passwordBytes.Length -gt 400) { throw 'Input size' }
        $payload=New-Object byte[] (32+$passwordBytes.Length)
        [Buffer]::BlockCopy($Nonce,0,$payload,0,32)
        [Buffer]::BlockCopy($passwordBytes,0,$payload,32,$passwordBytes.Length)
        $parameters=New-Object System.Security.Cryptography.RSAParameters
        $parameters.Modulus=$Modulus
        $parameters.Exponent=[byte[]](1,0,1)
        $rsa=New-Object System.Security.Cryptography.RSACng
        $rsa.ImportParameters($parameters)
        $cipher=$rsa.Encrypt($payload,[System.Security.Cryptography.RSAEncryptionPadding]::OaepSHA256)
        if ($cipher.Length -ne 512) { throw 'Cipher size' }
        return [Convert]::ToBase64String($cipher)
    } finally {
        if ($ptr -ne [IntPtr]::Zero) { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $plain=$null
        if ($null -ne $passwordBytes) { [Array]::Clear($passwordBytes,0,$passwordBytes.Length) }
        if ($null -ne $payload) { [Array]::Clear($payload,0,$payload.Length) }
        if ($null -ne $rsa) { $rsa.Dispose() }
    }
}
$secret=$null
try {
    if ($NonceHex -cnotmatch '^[a-f0-9]{64}$' -or $PublicKeySha256 -cnotmatch '^[a-f0-9]{64}$') { throw 'Challenge' }
    $expiry=[DateTimeOffset]::Parse($ExpiresUtc,[System.Globalization.CultureInfo]::InvariantCulture)
    if ([DateTimeOffset]::UtcNow -ge $expiry) { throw 'Expired' }
    $modulus=[Convert]::FromBase64String($ModulusBase64)
    if ($modulus.Length -ne 512) { throw 'Modulus' }
    $pub=New-Object byte[] 515
    [Buffer]::BlockCopy($modulus,0,$pub,0,512)
    $pub[512]=1; $pub[513]=0; $pub[514]=1
    $hasher=[System.Security.Cryptography.SHA256]::Create()
    try { $actual=[BitConverter]::ToString($hasher.ComputeHash($pub)).Replace('-','').ToLowerInvariant() }
    finally { $hasher.Dispose() }
    if ($actual -cne $PublicKeySha256) { throw 'Key mismatch' }
    $nonce=New-Object byte[] 32
    for ($i=0;$i -lt 32;$i++) { $nonce[$i]=[Convert]::ToByte($NonceHex.Substring($i*2,2),16) }
    $secret=Read-Host 'Existing WOKKER owner password (hidden)' -AsSecureString
    if ([DateTimeOffset]::UtcNow -ge $expiry) { throw 'Expired' }
    $encrypted=New-OwnerSealedCipher -Secret $secret -Modulus $modulus -Nonce $nonce
    Write-Output ('OWNER_SEALED_PACKET '+$NonceHex+' '+$encrypted)
} catch {
    Write-Output 'HOLD_OWNER_SEALED_INPUT_NO_PACKET'
    exit 1
} finally {
    if ($null -ne $secret) { $secret.Dispose() }
}
