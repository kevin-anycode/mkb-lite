# MKB 图片 OCR：Windows 系统自带 OCR（WinRT）PowerShell 桥。
# 参数：-ImagePath <路径>；结果以 UTF-8 写入 -OutPath 指定的临时文件
#（避免控制台编码问题），退出码 0=成功、3=无中文 OCR 语言包、1=其他失败。
param(
  [Parameter(Mandatory = $true)][string]$ImagePath,
  [Parameter(Mandatory = $true)][string]$OutPath
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.RandomAccessStreamReference, Windows.Foundation, ContentType = WindowsRuntime]

# WinRT 异步方法转同步等待
Function Await ($WinRtTask, $ResultType) {
  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() |
    Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } |
    Select-Object -First 1)
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}

try {
  $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
  $zh = $langs | Where-Object { $_.LanguageTag -like 'zh*' } | Select-Object -First 1
  if (-not $zh) {
    [System.IO.File]::WriteAllText($OutPath, "", [System.Text.Encoding]::UTF8)
    exit 3
  }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($zh)
  if (-not $engine) { exit 3 }

  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  [System.IO.File]::WriteAllText($OutPath, $result.Text, [System.Text.Encoding]::UTF8)
  exit 0
} catch {
  $detail = $_.Exception.Message
  if ($_.Exception.InnerException) { $detail += " | INNER: " + $_.Exception.InnerException.Message }
  if ($_.Exception.InnerException.InnerException) { $detail += " | INNER2: " + $_.Exception.InnerException.InnerException.Message }
  [System.IO.File]::WriteAllText($OutPath, "ERROR: " + $detail, [System.Text.Encoding]::UTF8)
  exit 1
}
