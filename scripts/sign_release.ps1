# Sign and verify a VoxLock release binary.
#
# Usage (PFX, sign a single binary):
#   powershell -File scripts\sign_release.ps1 `
#     -Path dist\VoxLock\VoxLock.exe `
#     -PfxPath C:\secure\codesign.pfx -PfxPassword $env:CODESIGN_PASSWORD
#
# Usage (PFX, sign all binaries in a PyInstaller one-folder build):
#   powershell -File scripts\sign_release.ps1 `
#     -Folder dist\VoxLock `
#     -PfxPath C:\secure\codesign.pfx -PfxPassword $env:CODESIGN_PASSWORD
#
# Usage (certificate already in CurrentUser\My):
#   powershell -File scripts\sign_release.ps1 `
#     -Path dist\VoxLock\VoxLock.exe -Thumbprint ABC123...
#
# Without a certificate the script exits 2 and signs nothing. An unsigned
# binary triggers SmartScreen and may be blocked outright by Smart App Control.

param(
    [Parameter(Mandatory = $true)]
    [string[]] $Path,

    [string] $PfxPath,
    [string] $PfxPassword,
    [string] $Thumbprint,

    [string] $TimestampUrl = "http://timestamp.digicert.com",

    [string] $Folder
)

$ErrorActionPreference = "Stop"

function Find-SignTool {
    $candidates = @()
    $candidates += (Get-Command signtool.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
    $roots = @(
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin",
        "$env:ProgramFiles\Windows Kits\10\bin",
        "${env:ProgramFiles(x86)}\Windows Kits\11\bin",
        "$env:ProgramFiles\Windows Kits\11\bin"
    )
    foreach ($root in $roots) {
        if (Test-Path $root) {
            $candidates += Get-ChildItem $root -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
                Where-Object { $_.FullName -match '\\x64\\' } |
                Select-Object -ExpandProperty FullName
        }
    }
    $candidates | Where-Object { $_ } | Select-Object -First 1
}

$signTool = Find-SignTool
if (-not $signTool) {
    Write-Error "signtool.exe not found. Install the Windows SDK or run this on a release machine."
    exit 1
}

if ($PfxPath) {
    if (-not (Test-Path $PfxPath)) { Write-Error "PFX not found: $PfxPath"; exit 1 }
    if (-not $PfxPassword) { Write-Error "PfxPassword is required for a PFX"; exit 1 }
    $signArgs = @("sign", "/fd", "SHA256", "/td", "SHA256", "/tr", $TimestampUrl, "/f", $PfxPath, "/p", $PfxPassword)
} elseif ($Thumbprint) {
    $signArgs = @("sign", "/fd", "SHA256", "/td", "SHA256", "/tr", $TimestampUrl, "/sha1", $Thumbprint)
} else {
    Write-Warning "No signing certificate supplied; the binary will be unsigned."
    Write-Warning "Unsigned releases trigger SmartScreen and may be blocked by Smart App Control."
    exit 2
}

foreach ($file in $Path) {
    if (-not (Test-Path $file)) { Write-Error "File not found: $file"; exit 1 }
    $sig = Get-AuthenticodeSignature $file
    if ($sig.Status -eq 'Valid') {
        Write-Host "Skipping $file (already signed by $($sig.SignerCertificate.Subject))"
        continue
    }
    Write-Host "Signing $file"
    & $signTool @signArgs $file
    if ($LASTEXITCODE -ne 0) { Write-Error "Signing failed for $file"; exit $LASTEXITCODE }
    & $signTool verify /pa /v $file
    if ($LASTEXITCODE -ne 0) { Write-Error "Signature verification failed for $file"; exit $LASTEXITCODE }
}

if ($Folder) {
    if (-not (Test-Path -LiteralPath $Folder)) { Write-Error "Folder not found: $Folder"; exit 1 }
    $folderFiles = Get-ChildItem -LiteralPath $Folder -Recurse -Include *.exe,*.dll -File -ErrorAction SilentlyContinue
    foreach ($file in $folderFiles) {
        $sig = Get-AuthenticodeSignature $file.FullName
        if ($sig.Status -eq 'Valid') {
            Write-Host "Skipping $($file.FullName) (already signed by $($sig.SignerCertificate.Subject))"
            continue
        }
        Write-Host "Signing $($file.FullName)"
        & $signTool @signArgs $file.FullName
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Signing failed for $($file.FullName); continuing"
            continue
        }
        & $signTool verify /pa /v $file.FullName
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Verification failed for $($file.FullName); continuing"
            continue
        }
    }
}

$allFiles = @($Path)
if ($Folder) { $allFiles += $folderFiles.FullName }
Write-Host "Signed and verified: $($allFiles -join ', ')"
