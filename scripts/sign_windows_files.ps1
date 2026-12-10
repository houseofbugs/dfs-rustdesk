<#
.SYNOPSIS
    Optionally Authenticode-signs Windows .exe and .dll/.msi files when
    WINDOWS_CERT_PFX_BASE64 and WINDOWS_CERT_PASSWORD are provided via GitHub Secrets.
    No-ops cleanly when no certificate secret is configured.
#>
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Paths
)

$ErrorActionPreference = 'Stop'

$pfxBase64 = $env:WINDOWS_CERT_PFX_BASE64
$pfxPass   = $env:WINDOWS_CERT_PASSWORD
$tsUrl     = if ($env:WINDOWS_TIMESTAMP_URL) { $env:WINDOWS_TIMESTAMP_URL } else { 'http://timestamp.digicert.com' }

if ([string]::IsNullOrWhiteSpace($pfxBase64)) {
    Write-Host "No WINDOWS_CERT_PFX_BASE64 secret configured; skipping Authenticode code signing."
    exit 0
}

$signtool = Get-ChildItem -Path "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Recurse -Filter 'signtool.exe' -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\x64\\signtool\.exe$' } |
    Sort-Object FullName -Descending |
    Select-Object -First 1 -ExpandProperty FullName

if (-not $signtool) {
    throw "signtool.exe not found on runner."
}

$tempPfx = Join-Path $env:RUNNER_TEMP "dfs-codesign.pfx"
try {
    [System.IO.File]::WriteAllBytes($tempPfx, [Convert]::FromBase64String($pfxBase64.Trim()))
    foreach ($p in $Paths) {
        if (-not (Test-Path -LiteralPath $p)) {
            throw "File to sign not found: $p"
        }
        Write-Host "Signing $p ..."
        & $signtool sign /fd SHA256 /f $tempPfx /p $pfxPass /tr $tsUrl /td SHA256 $p
        if ($LASTEXITCODE -ne 0) {
            throw "signtool failed for $p (exit $LASTEXITCODE)"
        }
    }
    Write-Host "Authenticode signing complete."
} finally {
    if (Test-Path -LiteralPath $tempPfx) {
        Remove-Item -LiteralPath $tempPfx -Force -ErrorAction SilentlyContinue
    }
}
