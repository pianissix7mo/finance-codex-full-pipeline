# Standalone Windows build; does not call the original video Studio build.
param([string]$FFprobe = "")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not $FFprobe) {
    $FFprobe = (Get-Command ffprobe.exe -ErrorAction Stop).Source
}
if (-not (Test-Path $FFprobe -PathType Leaf)) { throw "ffprobe.exe not found" }
$FFprobe = (Resolve-Path $FFprobe).Path
python -m pip install -r requirements.txt pyinstaller==6.16.0 tkinterdnd2==0.4.3 keyring==25.7.0
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
python -m unittest discover -s tests -p test_fish_audio_only_zip.py -v
if ($LASTEXITCODE -ne 0) { throw "Offline ZIP tests failed" }
python -m PyInstaller --noconfirm --clean --console --onedir --name FishAudioZIPStudio --collect-all tkinterdnd2 --paths scripts --paths . --hidden-import keyring.backends.Windows scripts/fish_audio_only.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }
Copy-Item $FFprobe dist/FishAudioZIPStudio/ffprobe.exe -Force
Compress-Archive -Path dist/FishAudioZIPStudio -DestinationPath dist/FishAudioZIPStudio-Windows.zip -Force
Write-Host "Standalone package: dist/FishAudioZIPStudio-Windows.zip"
