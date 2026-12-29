# Read-only Windows runtime diagnostics, no installer or network changes.
$ErrorActionPreference='Stop'
Write-Host 'MHomeBento Windows preflight'
Write-Host ('OS: {0} | Architecture: {1}' -f [Environment]::OSVersion.VersionString,$env:PROCESSOR_ARCHITECTURE)
$py=Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $py) { Write-Host 'Python 3.10+ not found. Install through a trusted source.'; exit 1 }
& $py.Source -X utf8 -c 'import sys,http.server,ssl,secrets; assert sys.version_info >= (3,10); print("Required Python modules ready", sys.version.split()[0])'
if ($LASTEXITCODE -ne 0) { exit 1 }
if (Get-Command tailscale.exe -ErrorAction SilentlyContinue) { Write-Host 'Tailscale CLI present (no access changed)' }
Write-Host 'Native Windows ACL validation is performed during private config init/check.'
