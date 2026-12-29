#!/bin/sh
# Read-only: never installs packages or changes configuration.
echo "🏠 MHomeBento preflight"
uname -m
if [ -r /etc/openwrt_release ]; then
  grep '^DISTRIB_\(ID\|RELEASE\|ARCH\)=' /etc/openwrt_release
fi
echo "💾 RAM/Storage"
free 2>/dev/null || true
df -h / 2>/dev/null || true
if command -v python3 >/dev/null 2>&1; then
  python3 -c 'import http.server, ssl, urllib.request, logging, secrets, pathlib; print("✅ Required Python modules present")' || echo "⚠️ Python modules missing"
else
  echo "⚠️ python3 not installed. Review available storage before installing."
fi
if command -v apk >/dev/null 2>&1; then echo "📦 Package manager: apk (review: apk add python3 ca-bundle)"; elif command -v opkg >/dev/null 2>&1; then echo "📦 Package manager: opkg (review: opkg install python3 ca-bundle)"; else echo "📦 No OpenWrt package manager detected"; fi
if command -v tailscale >/dev/null 2>&1; then echo "🔒 Tailscale CLI available (no access changed)"; fi
