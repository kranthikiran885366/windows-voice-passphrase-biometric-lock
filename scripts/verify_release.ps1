# Verify a built VoxLock release without running it.
#
# Checks the PyInstaller one-folder layout, publisher metadata, Qt/PySide6
# runtime, license texts, bundled model, icon, and (when present) the Inno
# Setup installer. This is useful on machines where Smart App Control blocks
# the unsigned binaries from starting.
#
# Usage:
#   powershell -File scripts\verify_release.ps1
#   powershell -File scripts\verify_release.ps1 -DistPath dist\VoxLock
#
# Exits 0 when every check passes and 1 on the first failure.

param(
    [string] $DistPath = "dist\VoxLock",
    [string] $InstallerDir = "dist\installer"
)

$ErrorActionPreference = "Stop"
$failures = New-Object System.Collections.Generic.List[string]

function Check([bool] $condition, [string] $message) {
    if ($condition) {
        Write-Host "  OK   $message"
    } else {
        $failures.Add($message)
        Write-Host "  FAIL $message"
    }
}

function Check-File([string] $path, [string] $label) {
    Check (Test-Path -LiteralPath $path -PathType Leaf) $label
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        Check ((Get-Item -LiteralPath $path).Length -gt 0) "$label is not empty"
    }
}

Write-Host "VoxLock release verification"
Write-Host "  dist: $((Resolve-Path -LiteralPath $DistPath -ErrorAction SilentlyContinue).Path)"
Write-Host ""

$exe = Join-Path $DistPath "VoxLock.exe"
Check-File $exe "VoxLock.exe exists"
if (Test-Path -LiteralPath $exe) {
    # Version resource strings are fixed-width and padded with spaces.
    $info = (Get-Item -LiteralPath $exe).VersionInfo
    Check ($info.CompanyName.Trim() -eq "VoxLock Labs") "exe CompanyName is 'VoxLock Labs' (got '$($info.CompanyName.Trim())')"
    Check ($info.ProductName.Trim() -eq "VoxLock") "exe ProductName is 'VoxLock' (got '$($info.ProductName.Trim())')"
    Check ($info.FileDescription.Trim() -like "VoxLock*") "exe FileDescription starts with VoxLock"
    Check ($info.OriginalFilename.Trim() -eq "VoxLock.exe") "exe OriginalFilename is VoxLock.exe"
    Check ($info.FileVersion.Trim() -eq "1.0.0.0") "exe FileVersion is 1.0.0.0 (got '$($info.FileVersion.Trim())')"

    $exeSig = Get-AuthenticodeSignature -LiteralPath $exe
    Check ($exeSig.Status -eq 'Valid') "exe Authenticode signature is Valid (got '$($exeSig.Status)')"
    if ($exeSig.Status -eq 'Valid') {
        Check ($exeSig.SignerCertificate.Subject -like "*VoxLock*") "exe signer subject contains VoxLock (got '$($exeSig.SignerCertificate.Subject)')"
    }
}

foreach ($dll in @("Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll")) {
    Check-File (Join-Path $DistPath "PySide6\$dll") "$dll is bundled"
}
Check-File (Join-Path $DistPath "PySide6\plugins\platforms\qwindows.dll") "Qt Windows platform plugin is bundled"
Check (-not (Test-Path -LiteralPath (Join-Path $DistPath "PyQt5"))) "no PyQt5 payload in the release"

Check-File (Join-Path $DistPath "licenses\LGPL-3.0.txt") "LGPL-3.0 text is bundled"
Check-File (Join-Path $DistPath "licenses\GPL-3.0.txt") "GPL-3.0 text is bundled"
Check-File (Join-Path $DistPath "config\system_config.json") "default configuration is bundled"
Check-File (Join-Path $DistPath "windows\app_icon.ico") "application icon is bundled"

$model = Join-Path $DistPath "ai_models\pretrained\spkrec-ecapa-voxceleb"
Check-File (Join-Path $model "hyperparams.yaml") "ECAPA hyperparams are bundled"
$checkpoints = @(Get-ChildItem -LiteralPath $model -Filter "*.ckpt" -ErrorAction SilentlyContinue)
Check ($checkpoints.Count -ge 1) "ECAPA checkpoints are bundled ($($checkpoints.Count) found)"
$modelBytes = ($checkpoints | Measure-Object -Property Length -Sum).Sum
Check ($modelBytes -gt 50MB) "ECAPA model payload is complete ($([math]::Round($modelBytes / 1MB, 1)) MB)"

if (Test-Path -LiteralPath $InstallerDir) {
    $setup = Get-ChildItem -LiteralPath $InstallerDir -Filter "VoxLock-*-setup.exe" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($setup) {
        $setupInfo = $setup.VersionInfo
        Check ($setupInfo.CompanyName.Trim() -eq "VoxLock Labs") "installer CompanyName is 'VoxLock Labs'"
        Check ($setupInfo.ProductName.Trim() -eq "VoxLock") "installer ProductName is 'VoxLock'"
        Check ($setup.Length -gt 100MB) "installer size looks complete ($([math]::Round($setup.Length / 1MB, 1)) MB)"
        $setupSig = Get-AuthenticodeSignature -LiteralPath $setup.FullName
        Check ($setupSig.Status -eq 'Valid') "installer Authenticode signature is Valid (got '$($setupSig.Status)')"
        if ($setupSig.Status -eq 'Valid') {
            Check ($setupSig.SignerCertificate.Subject -like "*VoxLock*") "installer signer subject contains VoxLock (got '$($setupSig.SignerCertificate.Subject)')"
        }
        $hash = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLower()
        Write-Host "  SHA256 $hash  $($setup.Name)"
    } else {
        Write-Host "  SKIP no installer found in $InstallerDir"
    }
} else {
    Write-Host "  SKIP installer directory not found"
}

Write-Host ""
if ($failures.Count -gt 0) {
    Write-Host "FAILED: $($failures.Count) check(s) failed"
    $failures | ForEach-Object { Write-Host " - $_" }
    exit 1
}

Write-Host "All release checks passed."
exit 0
