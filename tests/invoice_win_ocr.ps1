# Native Windows smoke only. Never used as an OCR fallback in the product.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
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
$languages = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
if (!$languages.Count) { Write-Output 'SKIP no Windows OCR languages'; exit 0 }
$lang = $languages | Where-Object { $_.LanguageTag -like 'ru*' } | Select-Object -First 1
if (!$lang) { Write-Output 'SKIP Russian OCR language; native engine availability probe only'; $lang=$languages[0] }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
foreach ($name in '01.png','02.png','03.png','single.png') {
    $path = (Resolve-Path (Join-Path $PSScriptRoot "fixtures/invoice-pages/$name")).Path
    $file = Read-Operation ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream = Read-Operation ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
    try {
        $decoder = Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Read-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $result = Read-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            Write-Output "WinRT $($lang.LanguageTag) synthetic $name lines $($result.Lines.Count); no approvals"
        } finally { $bitmap.Dispose() }
    } finally { $stream.Dispose() }
}
