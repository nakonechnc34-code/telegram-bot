$ErrorActionPreference='Stop'
if($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1){throw 'NOT WINDOWS POWERSHELL 5.1'}
$challenge='abababababababababababababababababababababababababababababababab'
$expected='e06a80715f21b972088e679456281a4c990079bd418c96ac70d1b55cb313990d'
function Read-Host {param([string]$Prompt,[switch]$AsSecureString);if(-not $AsSecureString){throw 'MISSING SECURE STRING'};ConvertTo-SecureString $global:wokkerChallengeFixture -AsPlainText -Force}
$file=Join-Path $PSScriptRoot 'owner-api-key-challenge-win.ps1'
$global:wokkerChallengeFixture='ABCDefgh1234ijklQRSTuvwx5678YZab'
$result=& $file -Nonce $challenge
if($result -cne "FORMAT32=1 TRIM_CHANGED=0 PROOF=$expected"){throw 'WIRE MISMATCH'}
$global:wokkerChallengeFixture='  ABCDefgh1234ijklQRSTuvwx5678YZab  '
$result=& $file -Nonce $challenge
if($result -cne "FORMAT32=1 TRIM_CHANGED=1 PROOF=$expected"){throw 'TRIM MISMATCH'}
$global:wokkerChallengeFixture='short-fixture'
$result=& $file -Nonce $challenge
if($result -cne 'FORMAT32=0 NO_DIGEST'){throw 'FORMAT GATE'}
Remove-Variable wokkerChallengeFixture -Scope Global
Write-Output 'WINDOWS_POWERSHELL51_SECURESTRING_CROSS_HOST_HMAC_FIXED_FIXTURE_OK'
