# Goruntu sayfalari Windows'un kendi yazi okuyucusuyla (Windows.Media.Ocr, Turkce) metne cevirir; ag kullanmaz. Cagiran: goruntu_oku.py
param([string]$Cikti, [Parameter(ValueFromRemainingArguments = $true)][string[]]$Sayfalar)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$gorev = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-Sonuc($islem, $tur) { $g = $gorev.MakeGenericMethod($tur).Invoke($null, @($islem)); $g.Wait(); $g.Result }
$okuyucu = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]::new('tr'))
if ($null -eq $okuyucu) { exit 3 }
if (-not $Cikti) { exit 0 }  # yalniz okuyucu var mi
$satirlar = New-Object System.Collections.Generic.List[string]
foreach ($s in $Sayfalar) {
  $dosya = Wait-Sonuc ([Windows.Storage.StorageFile]::GetFileFromPathAsync($s)) ([Windows.Storage.StorageFile])
  $akis = Wait-Sonuc ($dosya.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $coz = Wait-Sonuc ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($akis)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $resim = Wait-Sonuc ($coz.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $sonuc = Wait-Sonuc ($okuyucu.RecognizeAsync($resim)) ([Windows.Media.Ocr.OcrResult])
  foreach ($l in $sonuc.Lines) { $satirlar.Add($l.Text) }
  $satirlar.Add([string][char]12)
  $akis.Dispose()
}
[System.IO.File]::WriteAllLines($Cikti, $satirlar, (New-Object System.Text.UTF8Encoding($false)))
