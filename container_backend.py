#!/usr/bin/env python3
"""Owner-operated preview-first deployment for the unprivileged gateway image.

No automatic engine, system/package, Tailnet, firewall, account or appliance
actions. A new deployment is private and read-only by default. Upgrades stage
new Compose/metadata files but never replace the live configuration or image.
"""
import argparse
import contextlib
import getpass
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

from container_runtime import ContainerError, MODES, PORT, https_ha_origin, read_config
from lite_backend import LiteError, api, docker_diag, no_links, path_ok
from mhomebento import Gateway, MIHOME_DIRECTORY_TEMPLATE, VERSION, Rejected, init, secret_file
from private_files import PrivateFileError, verify_private, write_private_new

SCHEMA = 1
KIND = "gateway-container"
IMAGE_RE = re.compile(r"mhomebento:[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:[-._][a-zA-Z0-9._-]{1,64})?")
FIELDS = {"schema", "kind", "project", "port", "image", "uid", "gid", "mode", "ha_url"}


def local_user():
    if os.name != "posix" or not hasattr(os, "getuid") or not hasattr(os, "getgid"):
        raise ContainerError("Use the native Windows edition or Linux Docker in WSL2 on a private Linux filesystem")
    uid, gid = os.getuid(), os.getgid()
    if uid <= 0 or gid <= 0:
        raise ContainerError("Run as an ordinary owner UID/GID, not root; never weaken the private mount")
    return uid, gid


def valid_image(value):
    if not isinstance(value, str) or not IMAGE_RE.fullmatch(value):
        raise ContainerError("Choose a versioned, locally built image tag mhomebento:X.Y.Z (not latest)")
    return value


def write_json(path, value):
    write_private_new(path, json.dumps(value, ensure_ascii=False, indent=2))


def compose_text(meta):
    # All interpolated values validated; config is the one fixed local bind
    # mount. The generated service listens on a bridge, published locally only.
    return f"""name: {meta['project']}
services:
  gateway:
    image: {meta['image']}
    pull_policy: never
    user: "{meta['uid']}:{meta['gid']}"
    init: true
    restart: unless-stopped
    read_only: true
    cap_drop:
      - ALL
    security_opt:
      - "no-new-privileges:true"
    pids_limit: 64
    mem_limit: 128m
    tmpfs:
      - "/tmp:rw,noexec,nosuid,nodev,size=16m"
    ports:
      - "127.0.0.1:{meta['port']}:{PORT}"
    volumes:
      - type: bind
        source: ./config
        target: /config
        read_only: true
        bind:
          create_host_path: false
"""


def new_private_dir(path):
    # Exclusive final directory creation; no overwrite, chmod or symlink allow.
    path.mkdir(mode=0o700)
    verify_private(path, directory=True)


def local_hosts(port):
    return sorted({f"127.0.0.1:{PORT}", f"127.0.0.1:{port}", f"localhost:{port}"})


def initial_config(config_dir, mode, port, ha_url):
    if mode in {"standalone", "demo"}:
        # Reuse exact native runtime configuration and token generation. Initial
        # config exists only in our newly-created private directory; rewrite it
        # atomically to account for the chosen external loopback port.
        with contextlib.redirect_stdout(io.StringIO()):
            init(config_dir, mode)
        f = config_dir / "config.json"
        verify_private(f)
        cfg = json.loads(f.read_text(encoding="utf-8"))
        cfg["allowed_hosts"] = local_hosts(port)
        cfg["allowed_origins"] = [] if mode == "standalone" else [
            f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
        scratch = config_dir / ("config-stage-" + secrets.token_hex(5) + ".json")
        write_json(scratch, cfg)
        scratch.replace(f)
    else:
        new_private_dir(config_dir)
        write_private_new(config_dir / "read.token", secrets.token_urlsafe(40))
        write_private_new(config_dir / "control.token", secrets.token_urlsafe(40))
        write_json(config_dir / "config.json", {
            "backend": "ha", "ha_url": ha_url, "ha_token_file": "ha.token",
            "allow_writes": False, "dashboard_enabled": True,
            "read_token_file": "read.token", "control_token_file": "control.token",
            "allowed_hosts": local_hosts(port),
            "allowed_origins": [f"http://127.0.0.1:{port}", f"http://localhost:{port}"],
            "history_enabled": False, "devices": [], "scenes": [], "clients": []})
    read_config(config_dir, require_ha_token=False)


def prepare(directory, mode="standalone", port=PORT, image=None, ha_url=None, apply=False):
    p = path_ok(directory, new=True)
    uid, gid = local_user()
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ContainerError("Choose a loopback host port in 1024–65535")
    if mode not in MODES:
        raise ContainerError("Choose standalone, demo, or official HA")
    if mode == "ha":
        ha_url = https_ha_origin(ha_url)
    elif ha_url is not None:
        raise ContainerError("HA origin is only used in explicit HA mode")
    image = valid_image(image or "mhomebento:" + VERSION)
    meta = {"schema": SCHEMA, "kind": KIND, "project": "mhomebento-" + secrets.token_hex(5),
            "port": port, "image": image, "uid": uid, "gid": gid, "mode": mode, "ha_url": ha_url}
    report = {"preview_only": not apply, "directory": str(p), "mode": mode, "image": image,
              "host_url": f"http://127.0.0.1:{port}/mcp", "persistent_config": "config/",
              "gateway_user": f"{uid}:{gid}", "ha_authorization_pending": mode == "ha",
              "writes_enabled": False, "starts_daemon": False, "network_changes": False,
              "planned_files": ["compose.yaml", "deployment.json", ".gitignore", "config/config.json", "config/read.token"]
                      + ([] if mode == "standalone" else ["config/control.token"])}
    if not apply:
        return report
    new_private_dir(p)
    initial_config(p / "config", mode, port, ha_url)
    write_private_new(p / "compose.yaml", compose_text(meta))
    write_json(p / "deployment.json", meta)
    write_private_new(p / ".gitignore", "config/\n.env*\n*.token\n")
    return dict(report, project=meta["project"])


def existing(directory):
    p = path_ok(directory, new=False)
    uid, gid = local_user()
    for f in (p / "compose.yaml", p / "deployment.json", p / "config", p / "config" / "config.json"):
        no_links(f)
        verify_private(f, directory=f == p / "config")
    meta = json.loads((p / "deployment.json").read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or set(meta) != FIELDS or meta.get("schema") != SCHEMA or meta.get("kind") != KIND
            or not isinstance(meta.get("project"), str) or not re.fullmatch(r"mhomebento-[0-9a-f]{10}", meta["project"])
            or type(meta.get("uid")) is not int or type(meta.get("gid")) is not int
            or (meta["uid"], meta["gid"]) != (uid, gid)
            or type(meta.get("port")) is not int or not 1024 <= meta["port"] <= 65535
            or meta.get("mode") not in MODES):
        raise ContainerError("Changed or invalid deployment metadata; no automatic repair")
    valid_image(meta["image"])
    if meta["mode"] == "ha":
        https_ha_origin(meta["ha_url"])
    elif meta["ha_url"] is not None:
        raise ContainerError("Unexpected HA origin")
    # Fail closed if a generated file was altered to change the host binding,
    # image or mounts. A human may inspect it, but do not operate on it.
    if (p / "compose.yaml").read_text(encoding="utf-8").rstrip("\n") != compose_text(meta).rstrip("\n"):
        raise ContainerError("Compose no longer matches generated deployment metadata")
    cfg = read_config(p / "config", require_ha_token=False)
    if cfg["backend"] != meta["mode"] or not set(local_hosts(meta["port"])) <= set(cfg["allowed_hosts"]):
        raise ContainerError("Gateway backend/loopback Hosts no longer match deployment metadata")
    if meta["mode"] == "ha" and (cfg.get("ha_url") != meta["ha_url"] or cfg.get("ha_token_file") != "ha.token"):
        raise ContainerError("Gateway HA origin or token file was changed; review locally")
    return p, meta, cfg


def validate_ha_token(origin, token):
    https_ha_origin(origin)
    if not isinstance(token, str) or not 32 <= len(token) <= 8192 or any(c.isspace() for c in token):
        raise ContainerError("Enter a valid local HA access token")
    auth = api(origin, "/api/", token)
    if not isinstance(auth, dict) or auth.get("message") != "API running.":
        raise ContainerError("Unexpected authenticated HA API response")
    config = api(origin, "/api/config", token)
    if not isinstance(config, dict) or not isinstance(config.get("components"), list) or "xiaomi_home" not in config["components"]:
        raise ContainerError("Finish official Xiaomi Home authorization in HA before binding")
    rows = api(origin, "/api/template", token, {"template": MIHOME_DIRECTORY_TEMPLATE})
    if isinstance(rows, str):
        rows = json.loads(rows)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ContainerError("Official Xiaomi Home directory could not be verified")
    return {"ha_api": "authenticated", "directory_reported_count": len(rows), "physical_devices_verified": False}


def bind_ha_token(directory, apply=False, reader=getpass.getpass):
    p, meta, cfg = existing(directory)
    if meta["mode"] != "ha":
        raise ContainerError("Prepare explicit HA mode first")
    config_dir = p / "config"
    f = config_dir / "ha.token"
    if f.exists() or f.is_symlink():
        raise ContainerError("Existing HA token will not be overwritten; rotate locally")
    report = {"preview_only": not apply, "ha_origin": meta["ha_url"], "writes_token": False,
              "no_automatic_xiaomi_login": True, "container_route_verified": False}
    if not apply:
        return report
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ContainerError("Local hidden-input TTY required; never pass credentials through chat/arguments")
    token = reader("HA long-lived access token (hidden): ").strip()
    names = [cfg.get("read_token_file"), cfg.get("control_token_file")] + [c["token_file"] for c in cfg.get("clients", [])]
    if any(token == secret_file(config_dir / n) for n in names if n and (config_dir / n).exists()):
        raise ContainerError("HA token must not be reused as a gateway credential")
    checked = validate_ha_token(meta["ha_url"], token)
    write_private_new(f, token)
    return dict(report, **checked, writes_token=True)


def status(directory):
    p, meta, cfg = existing(directory)
    pending = meta["mode"] == "ha" and not (p / "config" / "ha.token").exists()
    if not pending:
        Gateway(cfg, p / "config")  # Local validation only; no device calls.
    return {"mode": meta["mode"], "image": meta["image"], "project": meta["project"],
            "host_url": f"http://127.0.0.1:{meta['port']}/mcp",
            "config_status": "awaiting_ha_token" if pending else "validated_locally",
            "docker_running_verified": False, "home_access_verified": False,
            "writes_enabled": cfg.get("allow_writes") is True}


def upgrade_preview(directory, image, apply=False):
    p, old, _ = existing(directory)
    image = valid_image(image)
    if old["image"] == image:
        raise ContainerError("Choose a distinct new local image tag; do not overwrite the rollback image")
    for name in ("compose-next.yaml", "deployment-next.json"):
        if (p / name).exists() or (p / name).is_symlink():
            raise ContainerError("Existing upgrade preview will not be overwritten")
    new = dict(old, image=image)
    report = {"preview_only": not apply, "project": old["project"], "current_image": old["image"],
              "target_image": image, "persistent_config_unchanged": True, "service_changed": False,
              "planned_files": ["compose-next.yaml", "deployment-next.json"],
              "before_switch": "Stop gateway writers, verify backup, inspect and retain current exact image ID; build new tag; inspect staged Compose."}
    if not apply:
        return report
    write_private_new(p / "compose-next.yaml", compose_text(new))
    write_json(p / "deployment-next.json", new)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="MHomeBento container edition: preview-first local deployment")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    for name in ("prepare", "status", "bind-ha-token", "upgrade-preview"):
        x = sub.add_parser(name)
        x.add_argument("--dir", type=Path, required=True)
        if name in ("prepare", "bind-ha-token", "upgrade-preview"):
            x.add_argument("--apply", action="store_true")
        if name == "prepare":
            x.add_argument("--mode", choices=sorted(MODES), default="standalone")
            x.add_argument("--port", type=int, default=PORT)
            x.add_argument("--ha-url")
            x.add_argument("--image", default="mhomebento:" + VERSION)
        if name == "upgrade-preview":
            x.add_argument("--image", required=True)
    a = p.parse_args(argv)
    try:
        if a.command == "doctor":
            result = {"container_platform": "Linux", "native_windows": "Use WSL2 private Linux filesystem or native edition",
                      "local_docker": docker_diag()}
        elif a.command == "prepare":
            result = prepare(a.dir, a.mode, a.port, a.image, a.ha_url, a.apply)
        elif a.command == "status":
            result = status(a.dir)
        elif a.command == "bind-ha-token":
            result = bind_ha_token(a.dir, a.apply)
        else:
            result = upgrade_preview(a.dir, a.image, a.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ContainerError, LiteError, PrivateFileError, Rejected, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        print("❌ " + (str(exc) if isinstance(exc, (ContainerError, LiteError, PrivateFileError, Rejected))
                     else "Local container setup or validation failed"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
