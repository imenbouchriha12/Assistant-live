<#
    Build a distributable Windows bundle for Interview Copilot.

    Usage:
        .\build.ps1                 # test, clean, build, verify, zip
        .\build.ps1 -SkipTests      # build without running pytest
        .\build.ps1 -SkipArchive    # do not create the zip archive
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipArchive
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

if (Test-Path ".venv\Scripts\python.exe") {
    $Python = Join-Path $Root ".venv\Scripts\python.exe"
} else {
    $Python = "py"
}

function Assert-Success {
    param([string]$Label)
    if ($LASTEXITCODE -ne 0) {
        throw "$Label failed (exit code $LASTEXITCODE)."
    }
}

Write-Host "==> Python: $Python"
& $Python --version
Assert-Success "Python version check"

Write-Host "==> Checking build dependencies"
& $Python -c "import PySide6, fitz, docx, chromadb, PyInstaller; print('dependencies ok')"
Assert-Success "Dependency check"

if (-not $SkipTests) {
    Write-Host "==> Running the test suite"
    & $Python -m pytest -q
    Assert-Success "Test suite"
}

foreach ($required in @("main.py", "InterviewCopilot.spec", ".env.example", "README.md")) {
    if (-not (Test-Path $required)) {
        throw "Required file is missing: $required"
    }
}

Write-Host "==> Cleaning previous output"
Remove-Item -Recurse -Force build -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force dist -ErrorAction SilentlyContinue

Write-Host "==> Building with PyInstaller"
& $Python -m PyInstaller InterviewCopilot.spec --noconfirm --clean
Assert-Success "PyInstaller build"

$Output = Join-Path $Root "dist\InterviewCopilot"
$Exe = Join-Path $Output "InterviewCopilot.exe"
if (-not (Test-Path $Exe)) {
    throw "Build failed: $Exe was not produced."
}

Copy-Item "README.md" $Output -Force
Copy-Item ".env.example" $Output -Force

Write-Host "==> Verifying that no credentials were packaged"
if (Test-Path (Join-Path $Output ".env")) {
    throw "A .env file was packaged. Remove it and rebuild."
}
$secretPatterns = @(
    'XAI_API_KEY=\s*[A-Za-z0-9_-]{16,}',
    'sk-[A-Za-z0-9]{20,}'
)
$scan = Get-ChildItem $Output -Recurse -File -Include *.json, *.txt, *.md, *.env, *.cfg, *.ini |
    Select-String -Pattern $secretPatterns -List
if ($scan) {
    throw "Potential API key found in build output: $(($scan | ForEach-Object Path) -join ', ')"
}

if (-not $SkipArchive) {
    $Archive = Join-Path $Root "dist\InterviewCopilot-Windows-x64.zip"
    Remove-Item $Archive -Force -ErrorAction SilentlyContinue
    Write-Host "==> Creating $Archive"
    Compress-Archive -Path $Output -DestinationPath $Archive
    Write-Host "    Archive: $Archive"
}

Write-Host ""
Write-Host "Build complete."
Write-Host "  Executable: $Exe"
Write-Host "  Config:     copy .env.example to .env next to the executable"
