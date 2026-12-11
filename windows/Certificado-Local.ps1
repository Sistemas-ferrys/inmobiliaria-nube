[CmdletBinding()]
param([switch]$TrustCurrentUser)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
Assert-LocalConfiguration
$folder = Join-Path $script:ProjectRoot 'var\local'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$certPath = Join-Path $folder 'caddy-local-root.crt'
Invoke-LocalCompose -Arguments @('cp','caddy:/data/caddy/pki/authorities/local/root.crt',$certPath)
$certificate = New-Object Security.Cryptography.X509Certificates.X509Certificate2($certPath)
Write-Host ('Huella CA del contenedor local: '+$certificate.Thumbprint)
if (-not $TrustCurrentUser) {
    Write-Host 'No se ha instalado la CA. Confirma su procedencia local y ejecuta con -TrustCurrentUser si deseas confiarla.'
    return
}
Import-Certificate -FilePath $certPath -CertStoreLocation 'Cert:\CurrentUser\Root' | Out-Null
Write-Host 'CA local instalada SOLO para tu usuario. Conserva la huella; no compartas claves privadas ni abras 8443 al exterior.'
