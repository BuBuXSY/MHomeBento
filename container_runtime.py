#!/usr/bin/env python3
"""Dedicated unprivileged Linux-container entrypoint. Native serve stays loopback.

The container publishes only a loopback host port in the generated Compose file.
The internal bridge listener accepts exactly the owner's configured Host/Origin
and uses the same Gateway authentication, authorization and MCP handlers.
"""
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import sys
from http.server import HTTPServer
from urllib import error, parse, request

from mhomebento import Gateway, Handler, NoRedirect, Rejected, VERSION, secret_file
from private_files import PrivateFileError, verify_private


CONFIG = Path("/config")
PORT = 9271
MODES = {"standalone", "demo", "ha"}
TOKEN_NAME = re.compile(r"[a-zA-Z0-9_-]{1,120}\.token")


class ContainerError(Exception):
    pass


def https_ha_origin(value):
    if not isinstance(value, str) or value.strip() != value or not value or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ContainerError("Set the exact trusted HTTPS HA origin")
    try:
        u = parse.urlsplit(value)
        host = u.hostname
        is_loopback = host is not None and (host.rstrip(".") == "localhost" or host.rstrip(".").endswith(".localhost"))
        if host:
            try:
                addr = ipaddress.ip_address(host)
                is_loopback = addr.is_loopback or getattr(addr, "ipv4_mapped", None) is not None and addr.ipv4_mapped.is_loopback
            except ValueError:
                pass
        if (u.scheme != "https" or not host or u.username is not None or u.password is not None
                or u.path or u.query or u.fragment or is_loopback
                or (u.port is not None and not 1 <= u.port <= 65535)):
            raise ContainerError("Container HA needs an exact, trusted HTTPS origin reachable from the container, not loopback")
    except ValueError:
        raise ContainerError("Invalid HA HTTPS origin") from None
    return value


def read_config(config_dir, require_ha_token=True):
    """Load private, directly anchored config and bearer files only.

    Scope deliberately excludes legacy community cloud and LAN adapters. No
    symlink or external token path, no implicit HA login or network call.
    """
    p = Path(config_dir)
    verify_private(p, directory=True)
    f = p / "config.json"
    verify_private(f)
    if f.stat().st_size > 1024 * 1024:
        raise ContainerError("Configuration exceeds 1 MiB")
    cfg = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or cfg.get("backend") not in MODES:
        raise ContainerError("Container supports standalone, demo and official HA only")
    hosts = cfg.get("allowed_hosts")
    if (not isinstance(hosts, list) or not all(isinstance(h, str) and h and "*" not in h and not any(c.isspace() for c in h) for h in hosts)
            or f"127.0.0.1:{PORT}" not in hosts or any(h in {"0.0.0.0", f"0.0.0.0:{PORT}"} for h in hosts)):
        raise ContainerError("Explicit container loopback health Host and exact permitted client Hosts are required")
    origins = cfg.get("allowed_origins", [])
    if not isinstance(origins, list) or not all(isinstance(o, str) and "*" not in o for o in origins):
        raise ContainerError("Wildcard or malformed Origins are prohibited")
    gateway_tokens = []
    filenames = set()
    def token_file(name, required=True):
        if not isinstance(name, str) or not TOKEN_NAME.fullmatch(name) or name in filenames:
            raise ContainerError("Use distinct local *.token basenames in the mounted private directory")
        filenames.add(name)
        path = p / name
        if not required and not path.exists() and not path.is_symlink():
            return None
        return secret_file(path)
    gateway_tokens.append(token_file(cfg.get("read_token_file")))
    if "control_token_file" in cfg or cfg.get("allow_writes") is True:
        gateway_tokens.append(token_file(cfg.get("control_token_file"), cfg.get("allow_writes") is True))
    clients = cfg.get("clients", [])
    if not isinstance(clients, list) or len(clients) > 32:
        raise ContainerError("Invalid client list")
    for client in clients:
        if not isinstance(client, dict):
            raise ContainerError("Invalid client credential")
        gateway_tokens.append(token_file(client.get("token_file")))
    devices = cfg.get("devices", [])
    if not isinstance(devices, list) or any(not isinstance(d, dict) for d in devices):
        raise ContainerError("Invalid device enrollment list")
    if any("device_token_file" in d for d in devices):
        raise ContainerError("Local MIoT device credentials are not supported by this container")
    if cfg.get("backend") == "ha":
        https_ha_origin(cfg.get("ha_url"))
        upstream = token_file(cfg.get("ha_token_file"), require_ha_token)
        if upstream is not None and upstream in gateway_tokens:
            raise ContainerError("Never reuse an upstream HA credential as a gateway token")
    return cfg


def build_server(config_dir=CONFIG, host="127.0.0.1", port=0):
    cfg = read_config(config_dir)
    g = Gateway(cfg, Path(config_dir))
    # Bind only after all local config validation; native test helper defaults
    # to loopback. The actual container CLI below is fixed to an internal port.
    server = HTTPServer((host, port), Handler)
    server.gateway = g
    return server


def health_check(config_dir=CONFIG, port=PORT):
    """Authenticated local JSON-RPC ping, no device reads or upstream probes."""
    cfg = read_config(config_dir)
    token = secret_file(Path(config_dir) / cfg["read_token_file"])
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode()
    req = request.Request(
        f"http://127.0.0.1:{port}/mcp", data=payload,
        headers={"Host": f"127.0.0.1:{PORT}", "Authorization": "Bearer " + token,
                 "Content-Type": "application/json", "Accept": "application/json"})
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=3) as resp:
            if resp.status != 200:
                return False
            return json.loads(resp.read(4097)) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    except (OSError, ValueError, error.URLError):
        return False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["serve"], ["health"]):
        print("Usage inside the built Linux container: container_runtime.py serve|health", file=sys.stderr)
        return 2
    try:
        if (os.name != "posix" or not hasattr(os, "getuid") or os.getuid() == 0
                or not (Path("/.dockerenv").is_file() or Path("/run/.containerenv").is_file())):
            raise ContainerError("Dedicated non-root Linux container only; use native mhomebento.py serve otherwise")
        if argv[0] == "health":
            return 0 if health_check() else 1
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        with build_server(CONFIG, "0.0.0.0", PORT) as server:
            logging.info("MHomeBento %s container bridge port=%d backend=%s", VERSION, PORT, server.gateway.kind)
            server.serve_forever()
        return 0
    except (ContainerError, PrivateFileError, Rejected, OSError, ValueError, TypeError, KeyError):
        # Never expose secrets or arbitrary configuration/path content in logs.
        print("Container configuration/start failed; verify private mount ownership, exact Hosts and authorized backend locally.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
