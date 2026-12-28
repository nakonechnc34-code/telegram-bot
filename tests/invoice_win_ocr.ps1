# Native Windows smoke only. Never used as an OCR fallback in the product.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapAlphaMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Read-Operation($AsyncOp,[Type]$Type) {
    $task = $asTask.MakeGenericMethod($Type).Invoke($null,@($AsyncOp))
    $task.GetAwaiter().GetResult()
}
# Do not pass an enumerated COM wrapper to TryCreateFromLanguage.
# Project the requested language explicitly; otherwise use the native profile
# selector (no language argument). A runner with no OCR language cannot test it.
$lang = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new('ru-RU')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
$label = 'ru-RU'
if (!$engine) {
    Write-Output 'SKIP Russian OCR language; native profile-language engine probe only'
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    $label = 'profile'
}
if (!$engine) { Write-Output 'SKIP no Windows OCR engine for profile'; exit 0 }
foreach ($name in '01.png','02.png','03.png','single.png') {
    $path = (Resolve-Path (Join-Path $PSScriptRoot "fixtures/invoice-pages/$name")).Path
    $file = Read-Operation ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Read-Operation ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
    try {
        $decoder = Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Read-Operation ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,[Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $result = Read-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $lineCount = @($result.Lines).Count
            if (!$result -or $lineCount -lt 1) { throw "Native OCR returned no lines for synthetic $name" }
            Write-Output "WinRT $label synthetic $name lines $lineCount; no approvals"
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}
