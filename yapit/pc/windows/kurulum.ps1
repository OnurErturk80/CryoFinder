# Tank Haritası: masaüstüne ve Başlat menüsüne kendi simgesiyle kısayol ekler.
# Kısayol, uygulamayı Edge ya da Chrome'un adres çubuğu olmayan uygulama penceresinde açar.
$ErrorActionPreference = 'Stop'
$app = (Resolve-Path (Join-Path $PSScriptRoot '..\index.html')).Path
$ico = (Resolve-Path (Join-Path $PSScriptRoot 'tank-haritasi.ico')).Path
$url = ([Uri]$app).AbsoluteUri
$adaylar = @(
  "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
  "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
  "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
  "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
  "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$tarayici = $adaylar | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
$sh = New-Object -ComObject WScript.Shell
foreach ($klasor in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  $k = $sh.CreateShortcut((Join-Path $klasor 'Tank Haritası.lnk'))
  if ($tarayici) { $k.TargetPath = $tarayici; $k.Arguments = "--app=`"$url`" --window-size=1280,860" }
  else { $k.TargetPath = $app }
  $k.IconLocation = "$ico,0"
  $k.WorkingDirectory = Split-Path $app
  $k.Description = 'Tank haritası · yer önerisi'
  $k.Save()
}
Write-Host ''
Write-Host '  Masaüstüne ve Başlat menüsüne "Tank Haritası" eklendi.' -ForegroundColor Green
if (-not $tarayici) { Write-Host '  Edge/Chrome bulunamadı; kısayol varsayılan tarayıcıda açar.' }
Write-Host '  Not: Bu klasörü taşırsanız kurulumu yeniden çalıştırın.'
if ($tarayici) { Start-Process $tarayici -ArgumentList "--app=`"$url`"", '--window-size=1280,860' } else { Start-Process $app }
