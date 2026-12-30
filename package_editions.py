#!/usr/bin/env python3
"""Build reproducible, source-only ZIPs for both editions; never include private data."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import zipfile
from mhomebento import VERSION

ROOT = Path(__file__).resolve().parent
COMMON = (
    "mhomebento.py", "mhome.py", "mcp_client.py", "private_files.py",
    "miot_spec.py", "cloud_bridge.py", "lite_backend.py", "maintenance.py",
    "status_watch.py", "container_backend.py", "container_runtime.py", "miot_enrollment.py", "miot_lan_extended.py",
    "community_backend.py", "community_setup.py", "native_grant.py", "startup.py", "COMMUNITY_CLOUD.md", "STARTUP.md",
    "capability_matrix.py", "control_acceptance.py", "event_history.py", "scene_preview.py", "daily_profile.py", "DAILY_PROFILE.md", "SCENE_PREVIEW.md", "CAPABILITY_MATRIX.md", "CONTROL_ACCEPTANCE.md", "EVENT_HISTORY.md", "OFFICIAL_CAPABILITIES.md",
    "LITE_BACKEND.md", "MAINTENANCE.md", "STATUS_WATCH.md", "CONTAINER.md", "MIOT_NATIVE.md",
    "README.md", "README.en.md", "SECURITY.md", "CHANGELOG.md", "LICENSE",
    "requirements-miot.txt", "requirements-cloud.txt", "requirements-community.txt",
    "examples/ha.json", "examples/mhomebento.procd", "examples/mijia-cloud.json",
    "examples/mijia-readonly.toml", "examples/miot-lan.json", "examples/muse-code.json",
    "examples/scenes.json", "web/app.js", "web/index.html", "web/style.css", "web/brand.svg",
)
NATIVE = COMMON + ("install.sh", "install.ps1", "doctor.sh", "doctor.ps1")
CONTAINER = NATIVE + ("Dockerfile", ".dockerignore")
MAX_FILE = 2 * 1024 * 1024

def get_files(paths, root=ROOT):
    out = {}
    for name in sorted(set(paths)):
        p = root / name
        for part in (p, *p.parents):
            if part.is_symlink() or getattr(part.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                raise ValueError("Symlink/reparse source path is not allowed")
            if part == root:
                break
        info = p.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_FILE:
            raise ValueError("Invalid release source file")
        out[name] = p.read_bytes()
        if len(out[name]) != info.st_size:
            raise ValueError("Release source changed while reading")
    return out

def zip_bytes(dest, files, edition, version):
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        base = f"MHomeBento-{version}-{edition}"
        for name, content in files.items():
            zi = zipfile.ZipInfo(f"{base}/{name}", date_time=(2026,1,1,0,0,0))
            zi.create_system = 3
            zi.external_attr = (0o100755 if name.endswith((".sh", ".procd")) else 0o100644) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(zi, content, compresslevel=9)
    return hashlib.sha256(dest.read_bytes()).hexdigest()

def build(out, root=ROOT, version=VERSION):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid release version")
    target = Path(out)
    if not target.is_absolute() or ".." in target.parts or target.exists() or target.is_symlink():
        raise ValueError("Choose a new absolute output directory")
    parent = target.parent
    if not parent.is_dir() or parent.resolve(strict=True) != parent:
        raise ValueError("Use an existing physical output parent")
    payloads = {"native": get_files(NATIVE, root), "container-source": get_files(CONTAINER, root)}
    target.mkdir(mode=0o700)
    manifest = {"version": version, "format": "source-only zip", "archives": {}}
    for edition, files in payloads.items():
        name = f"MHomeBento-{version}-{edition}.zip"
        digest = zip_bytes(target / name, files, edition, version)
        manifest["archives"][name] = {"sha256": digest, "file_count": len(files)}
    with (target / "SHA256SUMS").open("x", encoding="utf-8") as f:
        for name, entry in manifest["archives"].items():
            f.write(f"{entry['sha256']}  {name}\n")
    with (target / "manifest.json").open("x", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    return manifest

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="new absolute output directory")
    args = parser.parse_args()
    try:
        result = build(args.out)
    except (OSError, ValueError, zipfile.BadZipFile):
        parser.exit(2, "Release packaging refused; check source allowlist, physical path and output directory.\n")
    print(json.dumps(result, indent=2))
if __name__ == "__main__":
    main()
