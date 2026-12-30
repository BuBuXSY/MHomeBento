#!/bin/sh
# MHomeBento install helper. Default is dry-run; no packages/config/network changes.
set -eu
source_dir=$(CDPATH='' cd -- "$(dirname "$0")" && pwd)
prefix="$HOME/.local/mhomebento"
apply=0
code_only=0
standalone=0
while [ "$#" -gt 0 ]; do
    case "$1" in
      --prefix) [ "$#" -ge 2 ] || exit 2; prefix=$2; shift 2;;
      --apply) apply=1; shift;;
      --code-only) code_only=1; shift;;
      --standalone) standalone=1; shift;;
      --help) echo "Usage: sh install.sh [--prefix /absolute/path] [--code-only | --standalone] [--apply]"; exit 0;;
      *) echo "Unknown option: $1" >&2; exit 2;;
    esac
done
[ "$code_only" -eq 0 ] || [ "$standalone" -eq 0 ] || { echo "Choose code-only or standalone, not both" >&2; exit 2; }
case "$prefix" in /*) ;; *) echo "Use an absolute install path" >&2; exit 2;; esac
case "$prefix" in /|/etc|/usr|/bin|/sbin|/root|/home|/tmp|*/../*|*/..|*/./*|*/.) echo "Choose a dedicated new directory" >&2; exit 2;; esac
echo "🏠 MHomeBento installation preview"
echo "📁 Destination: $prefix"
echo "🔒 No system package, service, firewall, proxy or Tailscale changes"
if [ "$code_only" -eq 1 ]; then
    echo "📦 Stage application code only; existing config and service untouched"
elif [ "$standalone" -eq 1 ]; then
    echo "🔑 Independent runtime: no HA, no real Mi Home authorization or device controls"
else
    echo "🧪 Initialize demo/read-only configuration; never control real devices"
fi
if [ "$apply" -eq 0 ]; then
    echo "Preview only. Rerun with --apply after reviewing this destination and mode."
    exit 0
fi
[ ! -e "$prefix" ] && [ ! -L "$prefix" ] || { echo "Refuse existing destination; backup or select a new directory" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "Python missing. Run doctor.sh first." >&2; exit 1; }
python3 -c 'import sys,http.server,ssl,urllib.request,secrets,pathlib; assert sys.version_info >= (3,10)' || { echo "Python 3.10+ and required modules needed" >&2; exit 1; }
for file in mhomebento.py mcp_client.py mhome.py private_files.py miot_spec.py cloud_bridge.py lite_backend.py maintenance.py status_watch.py container_backend.py container_runtime.py miot_enrollment.py miot_lan_extended.py community_backend.py community_setup.py native_grant.py startup.py capability_matrix.py control_acceptance.py event_history.py scene_preview.py SCENE_PREVIEW.md CAPABILITY_MATRIX.md CONTROL_ACCEPTANCE.md EVENT_HISTORY.md OFFICIAL_CAPABILITIES.md STARTUP.md COMMUNITY_CLOUD.md LITE_BACKEND.md MAINTENANCE.md STATUS_WATCH.md CONTAINER.md MIOT_NATIVE.md README.md README.en.md LICENSE CHANGELOG.md SECURITY.md doctor.sh doctor.ps1 install.ps1 requirements-miot.txt requirements-cloud.txt requirements-community.txt; do
    [ -f "$source_dir/$file" ] || { echo "Missing packaged file: $file" >&2; exit 1; }
done
umask 077
mkdir -p -- "$prefix"
for file in mhomebento.py mcp_client.py mhome.py private_files.py miot_spec.py cloud_bridge.py lite_backend.py maintenance.py status_watch.py container_backend.py container_runtime.py miot_enrollment.py miot_lan_extended.py community_backend.py community_setup.py native_grant.py startup.py capability_matrix.py control_acceptance.py event_history.py scene_preview.py SCENE_PREVIEW.md CAPABILITY_MATRIX.md CONTROL_ACCEPTANCE.md EVENT_HISTORY.md OFFICIAL_CAPABILITIES.md STARTUP.md COMMUNITY_CLOUD.md LITE_BACKEND.md MAINTENANCE.md STATUS_WATCH.md CONTAINER.md MIOT_NATIVE.md README.md README.en.md LICENSE CHANGELOG.md SECURITY.md doctor.sh doctor.ps1 install.ps1 requirements-miot.txt requirements-cloud.txt requirements-community.txt; do
    cp -- "$source_dir/$file" "$prefix/$file"
done
mkdir -- "$prefix/examples" "$prefix/web"
cp -- "$source_dir/web/"* "$prefix/web/"
cp -- "$source_dir/examples/"* "$prefix/examples/"
if [ "$code_only" -eq 1 ]; then
    python3 "$prefix/mhomebento.py" version
    echo "✅ Code staged. Validate using the existing private config explicitly with --config. No service switched."
    exit 0
fi
mode=demo
[ "$standalone" -eq 0 ] || mode=standalone
python3 "$prefix/mhomebento.py" init --mode "$mode" --dir "$prefix/config"
python3 "$prefix/mhomebento.py" check --config "$prefix/config/config.json"
echo "✅ Installed $mode runtime. Start manually:"
echo "python3 '$prefix/mhomebento.py' serve --config '$prefix/config/config.json'"
