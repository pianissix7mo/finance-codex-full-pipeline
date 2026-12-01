# Standalone Windows build for FishAudioZIPStudio; shares profile/vault storage with FinanceVideoStudio.
param(
    [string]$FFprobe = "",
    [string]$OutputZip = "dist/FishAudioZIPStudio-Windows.zip",
    [switch]$SkipInstall,
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not $FFprobe) {
    $FFprobe = (Get-Command ffprobe.exe -ErrorAction Stop).Source
}
if (-not (Test-Path $FFprobe -PathType Leaf)) { throw "ffprobe.exe not found" }
$FFprobe = (Resolve-Path $FFprobe).Path

if (-not $SkipInstall) {
    python -m pip install -r requirements.txt pyinstaller==6.16.0 tkinterdnd2==0.4.3 keyring==25.7.0
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
}

if (-not $SkipTests) {
    python -m unittest discover -s tests -p test_fish_audio_only_zip.py -v
    if ($LASTEXITCODE -ne 0) { throw "Offline Fish ZIP tests failed" }
    python -m unittest discover -s tests -p test_tts_normalization.py -v
    if ($LASTEXITCODE -ne 0) { throw "TTS normalization tests failed" }
    python -m unittest discover -s tests -p test_fish_spoken_two.py -v
    if ($LASTEXITCODE -ne 0) { throw "Spoken link tests failed" }
}

$pyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm", "--clean", "--windowed", "--onedir",
    "--workpath", "build/fish_audio_only",
    "--specpath", "build/fish_audio_only",
    "--name", "FishAudioZIPStudio",
    "--collect-all", "tkinterdnd2",
    "--collect-all", "keyring",
    "--paths", "scripts",
    "--paths", ".",
    "--hidden-import", "keyring.backends.Windows",
    "--hidden-import", "studio.accounts",
    "--hidden-import", "studio.store",
    "--hidden-import", "studio.theme",
    "--hidden-import", "fish_tts",
    "--hidden-import", "validate_manifest",
    "--hidden-import", "tts_normalization",
    "--hidden-import", "extract_input_zip",
    "--hidden-import", "pipeline.runtime",
    "--hidden-import", "pipeline.io",
    "--hidden-import", "pipeline.power",
    "--hidden-import", "pipeline.concurrency",
    "--hidden-import", "pipeline.slideshow",
    "--hidden-import", "pipeline.slideshow_fish",
    "scripts/fish_audio_only.py"
)
& python @pyiArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

Copy-Item $FFprobe dist/FishAudioZIPStudio/ffprobe.exe -Force
if (-not (Test-Path "dist/FishAudioZIPStudio/FishAudioZIPStudio.exe")) { throw "FishAudioZIPStudio.exe missing" }
if (-not (Test-Path "dist/FishAudioZIPStudio/ffprobe.exe")) { throw "Bundled ffprobe.exe missing" }

# Smoke-check frozen CLI dispatch (--internal and --help) and pipe stdout output with zero network access.
function Invoke-FrozenSmoke([string[]]$SmokeArgs, [string]$ExpectText = "usage:") {
    $outFile = Join-Path ([System.IO.Path]::GetTempPath()) ("fish-smoke-" + [guid]::NewGuid().ToString("N") + ".out")
    $errFile = Join-Path ([System.IO.Path]::GetTempPath()) ("fish-smoke-" + [guid]::NewGuid().ToString("N") + ".err")
    try {
        $proc = Start-Process -FilePath "dist/FishAudioZIPStudio/FishAudioZIPStudio.exe" `
            -ArgumentList $SmokeArgs -NoNewWindow -Wait -PassThru `
            -RedirectStandardOutput $outFile -RedirectStandardError $errFile
        $outText = if (Test-Path $outFile) { Get-Content $outFile -Raw } else { "" }
        $errText = if (Test-Path $errFile) { Get-Content $errFile -Raw } else { "" }
        if ($proc.ExitCode -ne 0) {
            throw "Frozen FishAudioZIPStudio smoke check failed ($($SmokeArgs -join ' ')): exit=$($proc.ExitCode) $errText"
        }
        if ($ExpectText -and ($outText -notmatch [regex]::Escape($ExpectText))) {
            throw "Frozen FishAudioZIPStudio stdout missing '$ExpectText' ($($SmokeArgs -join ' ')): got '$outText'"
        }
    } finally {
        Remove-Item $outFile, $errFile -Force -ErrorAction SilentlyContinue
    }
}
Invoke-FrozenSmoke @("--help") "usage:"
Invoke-FrozenSmoke @("--internal", "validate_manifest.py", "--help") "usage:"
Invoke-FrozenSmoke @("--internal", "fish_tts.py", "--help") "usage:"

$sevenZip = Join-Path $env:ProgramFiles "7-Zip/7z.exe"
$outputFull = if ([System.IO.Path]::IsPathRooted($OutputZip)) { $OutputZip } else { Join-Path (Get-Location) $OutputZip }
$outputDir = Split-Path -Parent $outputFull
if ($outputDir -and -not (Test-Path $outputDir)) { New-Item -ItemType Directory -Path $outputDir -Force | Out-Null }
if (Test-Path $outputFull) { Remove-Item $outputFull -Force }

if (Test-Path $sevenZip) {
    Push-Location dist
    try {
        & $sevenZip a -tzip -mx=3 $outputFull "FishAudioZIPStudio"
        if ($LASTEXITCODE -ne 0) { throw "7-Zip archive creation failed" }
    } finally { Pop-Location }
    & $sevenZip t $outputFull
    if ($LASTEXITCODE -ne 0) { throw "7-Zip archive integrity test failed" }
} else {
    Compress-Archive -Path dist/FishAudioZIPStudio -DestinationPath $outputFull -Force
}

Write-Host "Standalone package: $outputFull"
