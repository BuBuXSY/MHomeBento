# MHomeBento Windows native installer. Preview by default; never install packages or services.
[CmdletBinding()]
param(
  [string]$Prefix = (Join-Path $env:LOCALAPPDATA 'MHomeBento'),
  [switch]$Apply,
  [switch]$CodeOnly,
  [switch]$Standalone
)
$ErrorActionPreference='Stop'
if ($CodeOnly -and $Standalone) { throw 'Choose CodeOnly or Standalone, not both' }
if ($Prefix -notmatch '^[A-Za-z]:[\\/]' -or $Prefix -match '(^|[\\/])\.\.?([\\/]|$)') { throw 'Choose a dedicated absolute local installation path' }
$Prefix=[IO.Path]::GetFullPath($Prefix)
if ($Prefix.TrimEnd('\') -eq [IO.Path]::GetPathRoot($Prefix).TrimEnd('\')) { throw 'Refuse filesystem root' }
Write-Host "MHomeBento installation preview"
Write-Host "Destination: $Prefix"
Write-Host "Code only: $CodeOnly"
Write-Host "Standalone runtime only: $Standalone (no account/device connection)"
Write-Host 'No system package/service/firewall/Tailscale changes.'
if (-not $Apply) { Write-Host 'Preview only. Rerun with -Apply when ready.'; return }
if (Test-Path -LiteralPath $Prefix) { throw 'Refuse existing destination' }
$parent=Split-Path -Parent $Prefix
if (-not (Test-Path -LiteralPath $parent -PathType Container)) { throw 'Create the parent directory first' }
$py=(Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
& $py -X utf8 -c 'import sys,http.server,ssl,urllib.request,secrets,pathlib; assert sys.version_info >= (3,10)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ and required modules needed' }
$files=@('mhomebento.py','mhome.py','mcp_client.py','private_files.py','miot_spec.py','cloud_bridge.py','lite_backend.py','maintenance.py','status_watch.py','container_backend.py','container_runtime.py','miot_enrollment.py','miot_lan_extended.py','community_backend.py','community_setup.py','native_grant.py','startup.py','capability_matrix.py','control_acceptance.py','event_history.py','scene_preview.py','daily_profile.py','DAILY_PROFILE.md','SCENE_PREVIEW.md','CAPABILITY_MATRIX.md','CONTROL_ACCEPTANCE.md','EVENT_HISTORY.md','OFFICIAL_CAPABILITIES.md','STARTUP.md','COMMUNITY_CLOUD.md','LITE_BACKEND.md','MAINTENANCE.md','STATUS_WATCH.md','CONTAINER.md','MIOT_NATIVE.md','README.md','README.en.md','LICENSE','CHANGELOG.md','SECURITY.md','requirements-miot.txt','requirements-cloud.txt','requirements-community.txt','doctor.ps1','doctor.sh','install.sh','install.ps1')
$assets=@('examples/ha.json','examples/mhomebento.procd','examples/mijia-cloud.json','examples/mijia-readonly.toml','examples/miot-lan.json','examples/muse-code.json','examples/scenes.json','web/app.js','web/brand.svg','web/index.html','web/style.css')
# Copy the explicitly approved files, not recursive source directories.
foreach ($name in @('examples','web')) {
  $item=Get-Item -LiteralPath (Join-Path $PSScriptRoot $name) -ErrorAction Stop
  if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Invalid packaged directory: $name" }
}
foreach ($name in ($files + $assets)) {
  $item=Get-Item -LiteralPath (Join-Path $PSScriptRoot $name) -ErrorAction Stop
  if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Missing or linked packaged file: $name" }
}
New-Item -ItemType Directory -Path $Prefix -ErrorAction Stop | Out-Null
foreach ($name in @('examples','web')) { New-Item -ItemType Directory -Path (Join-Path $Prefix $name) -ErrorAction Stop | Out-Null }
foreach ($name in ($files + $assets)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination (Join-Path $Prefix $name) }
$entry=Join-Path $Prefix 'mhomebento.py'
if ($CodeOnly) {
  & $py -X utf8 $entry version
  if ($LASTEXITCODE -ne 0) { throw 'Staged version failed' }
  Write-Host 'Code staged; no credentials copied and no service switched.'
  return
}
$config=Join-Path $Prefix 'config'
$mode='demo'
if ($Standalone) { $mode='standalone' }
& $py -X utf8 $entry init --mode $mode --dir $config
if ($LASTEXITCODE -ne 0) { throw 'Private Windows configuration creation failed; no service started.' }
& $py -X utf8 $entry check --config (Join-Path $config 'config.json')
if ($LASTEXITCODE -ne 0) { throw 'Configuration validation failed.' }
Write-Host "Installed $mode runtime. Start manually with the following command:"
Write-Host ('python -X utf8 "{0}" serve --config "{1}"' -f $entry,(Join-Path $config 'config.json'))
