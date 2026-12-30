param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Version = python -c "import nexus; print(nexus.APP_VERSION)"
Write-Host "=== Building Nexus Game Launcher v$Version ===" -ForegroundColor Cyan

# 1. Ensure icons exist
python -c "from nexus.config import ensure_directories, ASSETS_DIR; from nexus.utils import ensure_app_icons; ensure_directories(); ensure_app_icons(ASSETS_DIR)"

# 2. Run unit tests
if (-not $SkipTests) {
    Write-Host "Running unit tests..." -ForegroundColor Yellow
    python -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw "Unit tests failed!" }
}

# 3. PyInstaller bundle
Write-Host "Running PyInstaller..." -ForegroundColor Yellow
pyinstaller --noconfirm --clean installer\nexus.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed!" }

# 4. Prepare release output dir
$ReleaseDir = Join-Path $Root "dist\release"
if (Test-Path $ReleaseDir) { Remove-Item $ReleaseDir -Recurse -Force }
New-Item -ItemType Directory -Path $ReleaseDir | Out-Null

# 5. Build Portable ZIP (with portable.flag)
$PortableStage = Join-Path $Root "dist\portable_stage"
if (Test-Path $PortableStage) { Remove-Item $PortableStage -Recurse -Force }
New-Item -ItemType Directory -Path (Join-Path $PortableStage "NexusGameLauncher") | Out-Null
Copy-Item -Path (Join-Path $Root "dist\NexusGameLauncher\*") -Destination (Join-Path $PortableStage "NexusGameLauncher") -Recurse
New-Item -ItemType File -Path (Join-Path $PortableStage "NexusGameLauncher\portable.flag") | Out-Null

$ZipName = "NexusGameLauncher-Portable-v$Version-win64.zip"
$ZipPath = Join-Path $ReleaseDir $ZipName
Compress-Archive -Path (Join-Path $PortableStage "NexusGameLauncher") -DestinationPath $ZipPath -Force
Remove-Item $PortableStage -Recurse -Force
Write-Host "Created Portable ZIP: $ZipPath" -ForegroundColor Green

# 6. Build Inno Setup installer if ISCC is available
$Iscc = Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
if (-not $Iscc) {
    foreach ($cand in @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )) {
        if (Test-Path $cand) { $Iscc = $cand; break }
    }
}
if ($Iscc) {
    Write-Host "Compiling Inno Setup installer..." -ForegroundColor Yellow
    & $Iscc "/DAppVersion=$Version" (Join-Path $Root "installer\nexus.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed!" }
    Write-Host "Created Setup EXE in $ReleaseDir" -ForegroundColor Green
} else {
    Write-Host "ISCC.exe not found locally — skipped Setup.exe (GitHub Actions builds it automatically)." -ForegroundColor DarkYellow
}

# 7. Generate SHA256SUMS.txt
$SumLines = @()
Get-ChildItem -Path $ReleaseDir -File | Where-Object { $_.Extension -in ".exe", ".zip" } | ForEach-Object {
    $hash = (Get-FileHash -Path $_.FullName -Algorithm SHA256).Hash.ToLower()
    $SumLines += "$hash  $($_.Name)"
}
Set-Content -Path (Join-Path $ReleaseDir "SHA256SUMS.txt") -Value $SumLines -Encoding ASCII
Write-Host "Generated SHA256SUMS.txt" -ForegroundColor Green
Write-Host "Done! Artifacts in: $ReleaseDir" -ForegroundColor Cyan
