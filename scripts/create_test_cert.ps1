# Create a self-signed test code-signing certificate for VoxLock.
#
# This is for LOCAL DEVELOPMENT AND TESTING ONLY. A self-signed certificate
# is NOT trusted by Windows/Smart App Control for public distribution.
#
# To release publicly, acquire an EV/OV code-signing certificate from a
# Windows-trusted CA (DigiCert, Sectigo, GlobalSign) or use Azure Trusted
# Signing, then sign with scripts/sign_release.ps1.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\create_test_cert.ps1
#
# Outputs:
#   $env:TEMP\voxlock_test_codesign.pfx   (test PFX with private key)
#   Certificate installed in Cert:\CurrentUser\My

param(
    [string] $CertName = "VoxLock Test Code Signing",
    [string] $OutputPath = "$env:TEMP\voxlock_test_codesign.pfx",
    [string] $Password = "VoxLockTest123!",
    [int] $YearsValid = 1
)

$ErrorActionPreference = "Stop"

Write-Host "Creating self-signed test code-signing certificate..."
Write-Host "  Subject: CN=$CertName, O=VoxLock Labs, C=US"
Write-Host "  Output : $OutputPath"
Write-Host ""

# Create the self-signed certificate with Code Signing EKU
$certParams = @{
    DnsName = $CertName
    CertStoreLocation = "Cert:\CurrentUser\My"
    KeyExportPolicy = "Exportable"
    KeyUsage = "DigitalSignature"
    Type = "CodeSigning"
    Subject = "CN=$CertName, O=VoxLock Labs, C=US"
    NotAfter = (Get-Date).AddYears($YearsValid)
    HashAlgorithm = "SHA256"
    KeyLength = 2048
}

$cert = New-SelfSignedCertificate @certParams

Write-Host "Certificate created in Cert:\CurrentUser\My"
Write-Host "  Thumbprint : $($cert.Thumbprint)"
Write-Host "  Subject    : $($cert.Subject)"
Write-Host "  NotAfter   : $($cert.NotAfter)"
Write-Host "  EKU        : $($cert.EnhancedKeyUsageList)"
Write-Host ""

# Export to PFX
$securePassword = ConvertTo-SecureString -String $Password -Force -AsPlainText
$cert | Export-PfxCertificate -FilePath $OutputPath -Password $securePassword -ChainOption RootAndRootCertificates

Write-Host "PFX exported to: $OutputPath"
Write-Host ""

Write-Host "=== NEXT STEPS ==="
Write-Host "1. Test signing with this cert:"
Write-Host "   powershell -File scripts\sign_release.ps1 `"
Write-Host "     -Path dist\VoxLock\VoxLock.exe `"
Write-Host "     -PfxPath $OutputPath `"
Write-Host "     -PfxPassword '$Password'"
Write-Host ""
Write-Host "2. Verify the signature:"
Write-Host "   Get-AuthenticodeSignature dist\VoxLock\VoxLock.exe"
Write-Host "   signtool verify /pa /v dist\VoxLock\VoxLock.exe"
Write-Host ""
Write-Host "3. For PUBLIC distribution, replace this test cert with a"
Write-Host "   trusted EV/OV code-signing certificate or Azure Trusted Signing."
Write-Host ""
Write-Host "WARNING: A self-signed cert is NOT trusted by Smart App Control"
Write-Host "         for public distribution. It is for local testing only."
