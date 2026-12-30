#!/usr/bin/env python3
"""Owner-operated native read-only startup plans; never install or start a service.

Generation validates local metadata and optional SDK compatibility; it does
not read any token or contact devices,
and writes only an explicitly requested new private file. A manually activated
plan launches this module's guarded run command, not a shell. The verify
command performs only unauthenticated requests to the selected local port.
"""
import argparse
import csv
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
from mhomebento import LoopbackHTTPServer as GatewayLoopbackHTTPServer, Rejected
import plistlib
import re
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

from maintenance import (MaintenanceError, file_signature, file_open,
                         fd_signature, no_links, new_file, safe_local_ref)
from private_files import PrivateFileError, verify_private

MAX_CONFIG = 1024 * 1024
INSTANCE = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
HASH = re.compile(r"[a-f0-9]{64}\Z")
SID = re.compile(r"S-1-5-21-(?:[0-9]{1,10}-){3}[0-9]{1,10}\Z")
NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
PLATFORMS = {"macos", "linux", "windows"}
SUPPORTED_BACKENDS = {"standalone", "demo", "community_cloud", "ha"}

class StartupError(Exception):
    pass

class StartupRuntimeError(StartupError):
    """Only fixed, non-secret local runtime categories may reach stderr."""

    def __init__(self, category):
        self.category = category if category in {
            "gateway_dependency_missing", "gateway_dependency_incompatible"
        } else "gateway_dependency_incompatible"
        super().__init__(self.category)


class StartupBindingError(StartupError):
    """A static Host/Origin mismatch cannot be fixed by timed restart."""

    def __init__(self, category):
        self.category = category if category in {
            "loopback_host_port_mismatch", "loopback_origin_port_mismatch"
        } else "loopback_host_port_mismatch"
        super().__init__(self.category)


class StartupOwnerError(StartupError):
    """A valid binding still must not activate a privileged service."""


class StartupProbeError(StartupError):
    """Only fixed probe stage and numeric status leave the local verifier."""

    def __init__(self, stage, status=None):
        self.stage = stage
        self.status = status
        super().__init__("Local unauthenticated boundary check failed")

def check_runtime(c):
    # Validate the currently running gateway interpreter itself, not the
    # separate provider executable; no subprocess, account login, or read.
    if c["backend"] != "community_cloud":
        return "not_required"
    from community_backend import check_community_mcp_runtime
    from cloud_bridge import BridgeError
    try:
        check_community_mcp_runtime()
    except BridgeError as exc:
        raise StartupRuntimeError(exc.category) from None
    return "community_mcp_compatible"

def safe_path_text(p):
    s = str(p)
    # No service-manager interpolation, shell metacharacter quoting ambiguities,
    # terminal controls or path normalization traps. Ordinary spaces/Unicode work.
    if (not s or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in s)
        or any(c in s for c in ('"', '$', '%'))
        or s.startswith(("//", "\\\\"))
        or (os.name == "nt" and ":" in s[2:])
        or (os.name != "nt" and "\\" in s)):
        raise StartupError("Use a simple, absolute local path without service substitutions or control characters")
    return s

def physical_path(value, *, directory=False):
    p = Path(value)
    safe_path_text(p)
    if not p.is_absolute() or ".." in p.parts or p.resolve(strict=True) != p:
        raise StartupError("Select an existing absolute physical path")
    no_links(p)
    if not (p.is_dir() if directory else p.is_file()):
        raise StartupError("Unexpected file type")
    return p

def python_launcher():
    # Keep the current interpreter's final venv symlink, if present; resolving
    # it to the system Python would throw away its venv. Canonicalize only the
    # parent and verify the final target is a usable local physical executable.
    if not sys.executable:
        raise StartupError("Launch with the intended native Python interpreter")
    original = Path(sys.executable)
    if not original.is_absolute():
        raise StartupError("An absolute Python interpreter is required")
    p = original.parent.resolve(strict=True) / original.name
    safe_path_text(p)
    no_links(p.parent)
    target = physical_path(p.resolve(strict=True))
    if not os.access(target, os.X_OK):
        raise StartupError("Python executable is not accessible")
    return p

def host_platform():
    if sys.platform == "darwin":
        return "macos"
    if os.name == "nt":
        return "windows"
    if sys.platform.startswith("linux"):
        # OpenWrt generally uses procd under root, not a user systemd manager.
        if Path("/etc/openwrt_release").is_file():
            return "openwrt"
        return "linux"
    return "unsupported"

def choose_platform(platform):
    native = host_platform()
    if native == "openwrt" or platform == "openwrt":
        raise StartupError("OpenWrt procd auto-start is not supported by this safe owner-user generator; use documented foreground mode")
    if native not in PLATFORMS or (platform != "auto" and platform != native):
        raise StartupError("Generate on the actual native macOS, Linux or Windows host")
    return native

def port_number(port):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise StartupError("Choose an unprivileged TCP port in 1024–65535")
    return port

def label_for(instance, port):
    label = instance or ("home-" + str(port))
    if not isinstance(label, str) or not INSTANCE.fullmatch(label):
        raise StartupError("Use a distinct lowercase instance name: letters, digits and hyphens")
    return "local.mhomebento." + label

def config_snapshot(config):
    p = physical_path(config)
    verify_private(p.parent, directory=True)
    verify_private(p)
    f, sig = file_open(p)
    with f:
        raw = f.read(MAX_CONFIG + 1)
        if len(raw) > MAX_CONFIG or fd_signature(f.fileno()) != sig:
            raise StartupError("Configuration too large or changed")
    verify_private(p)
    if file_signature(p) != sig:
        raise StartupError("Configuration changed")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise StartupError("Duplicate configuration key")
            result[key] = value
        return result
    def no_constant(value):
        raise StartupError("Non-finite configuration number")
    c = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=no_constant)
    if not isinstance(c, dict):
        raise StartupError("Expected a configuration object")
    return p, c, hashlib.sha256(raw).hexdigest()

def verify_ref(root, name):
    # Verify the private file's metadata, never read actual token content.
    p = safe_local_ref(root, name)
    physical_path(p)
    return p

def check_config(config, port, *, require_owner=False):
    port = port_number(port)
    p, c, digest = config_snapshot(config)
    if c.get("backend") not in SUPPORTED_BACKENDS or c.get("allow_writes") is not False:
        raise StartupError("Only an explicitly read-only standalone, demo, community-cloud or HA configuration is supported")
    hosts = {"127.0.0.1:" + str(port), "localhost:" + str(port)}
    origins = {"http://" + host for host in hosts}
    def exact_subset(value, allowed, required=False):
        return (isinstance(value, list) and all(isinstance(v, str) and v in allowed for v in value)
                and len(set(value)) == len(value) and (not required or "127.0.0.1:" + str(port) in value))
    if not exact_subset(c.get("allowed_hosts"), hosts, required=True):
        raise StartupBindingError("loopback_host_port_mismatch")
    if not exact_subset(c.get("allowed_origins", []), origins):
        raise StartupBindingError("loopback_origin_port_mismatch")
    # Diagnose static binding errors before the owner/platform gate, but
    # never inspect token/provider metadata or run a privileged service.
    if require_owner and os.name != "nt" and os.getuid() == 0:
        raise StartupOwnerError("native_startup_requires_ordinary_owner")
    verify_ref(p.parent, c.get("read_token_file"))
    clients = c.get("clients", [])
    if not isinstance(clients, list) or len(clients) > 32:
        raise StartupError("Invalid read-only client list")
    for client in clients:
        if (not isinstance(client, dict) or not isinstance(client.get("devices"), dict)
            or any(v != [] for v in client["devices"].values())):
            raise StartupError("Startup plan refuses client write grants")
        verify_ref(p.parent, client.get("token_file"))
    if c["backend"] == "community_cloud":
        if c.get("experimental_mi_home") is not True:
            raise StartupError("Community provider requires explicit opt-in")
        exe = physical_path(c.get("community_executable", ""))
        if exe.name.lower() not in {"mijiaapi", "mijiaapi.exe"} or not os.access(exe, os.X_OK):
            raise StartupError("Choose the existing separate community provider executable")
        state = physical_path(p.parent / c.get("community_state_dir", ""), directory=True)
        verify_private(state, directory=True)
        verify_ref(state, "auth.json")
    elif c["backend"] == "ha":
        verify_ref(p.parent, c.get("ha_token_file"))
    return p, c, digest

def launch_args(config_path, port, digest):
    script = physical_path(Path(__file__).resolve(strict=True))
    return [str(python_launcher()), "-B", str(script), "run",
            "--config", str(config_path), "--port", str(port),
            "--config-sha256", digest]

def launchd_plist(label, argv):
    # RunAtLoad at owner-user login, not privileged boot. Restart only failure.
    return plistlib.dumps({
        "Label": label, "ProgramArguments": argv, "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False}, "ThrottleInterval": 15,
        "ProcessType": "Background", "Umask": 0o077,
    }, fmt=plistlib.FMT_XML).decode("utf-8")

def systemd_user_unit(label, argv):
    # Already validated paths contain no quoting characters or substitutions.
    # Quote all arguments (not a shell), including paths with spaces.
    exec_start = " ".join('"' + arg + '"' for arg in argv)
    return ("[Unit]\nDescription=MHomeBento read-only " + label +
            "\nStartLimitIntervalSec=60\nStartLimitBurst=3\n"
            "[Service]\nType=simple\nExecStart=" + exec_start +
            "\nRestart=on-failure\nRestartSec=15\nRestartPreventExitStatus=78\n"
            "NoNewPrivileges=yes\nUMask=0077\n"
            "[Install]\nWantedBy=default.target\n")

def current_windows_sid():
    # whoami reads the local user token metadata; no account password / service.
    root = os.environ.get("SystemRoot")
    if not root:
        raise StartupError("Windows SystemRoot unavailable")
    exe = physical_path(Path(root)/"System32"/"whoami.exe")
    result = subprocess.run([str(exe), "/user", "/fo", "csv", "/nh"],
                            check=True, capture_output=True, text=True, timeout=10)
    rows = list(csv.reader(result.stdout.splitlines()))
    if len(rows) != 1 or len(rows[0]) != 2 or not SID.fullmatch(rows[0][1]):
        raise StartupError("Could not verify current interactive Windows user SID; domain/local ordinary users only")
    return rows[0][1]

def windows_task_xml(label, argv, sid):
    if not SID.fullmatch(sid):
        raise StartupError("Ordinary current Windows user SID required")
    task = ET.Element("Task", {"version": "1.2", "xmlns": NS})
    def put(root, tag, val):
        return ET.SubElement(root, tag) if val is None else _set_text(ET.SubElement(root, tag), val)
    info = put(task, "RegistrationInfo", None)
    put(info, "Description", "MHomeBento read-only " + label)
    triggers = put(task, "Triggers", None)
    logon = put(triggers, "LogonTrigger", None)
    put(logon, "Enabled", "true")
    put(logon, "UserId", sid)
    principals = put(task, "Principals", None)
    principal = ET.SubElement(principals, "Principal", {"id": "Owner"})
    put(principal, "UserId", sid)
    put(principal, "LogonType", "InteractiveToken")
    put(principal, "RunLevel", "LeastPrivilege")
    settings = put(task, "Settings", None)
    for key, value in (
        ("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
        ("StopIfGoingOnBatteries", "false"), ("StartWhenAvailable", "true"),
        ("AllowStartOnDemand", "true"), ("Enabled", "true"),
        ("WakeToRun", "false"), ("ExecutionTimeLimit", "PT0S"),
    ):
        put(settings, key, value)
    restart = put(settings, "RestartOnFailure", None)
    put(restart, "Interval", "PT1M")
    put(restart, "Count", "3")
    actions = ET.SubElement(task, "Actions", {"Context": "Owner"})
    exe = put(actions, "Exec", None)
    put(exe, "Command", argv[0])
    put(exe, "Arguments", subprocess.list2cmdline(argv[1:]))
    # Task Scheduler exports utf-16 XML, but UTF-8 with correct declaration
    # also parses natively. No embedded password or privileged account.
    ET.indent(task, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(task, encoding="unicode") + "\n"

def _set_text(element, value):
    element.text = value
    return element

def plan(config, port, instance=None, platform="auto", output=None):
    p, c, digest = check_config(config, port, require_owner=True)
    native = choose_platform(platform)
    label = label_for(instance, port_number(port))
    runtime_preflight = check_runtime(c)
    argv = launch_args(p, port, digest)
    if native == "macos":
        filename, rendered = label + ".plist", launchd_plist(label, argv)
    elif native == "linux":
        filename, rendered = label + ".service", systemd_user_unit(label, argv)
    else:
        filename, rendered = label + ".xml", windows_task_xml(label, argv, current_windows_sid())
    if output is not None:
        destination = Path(output)
        safe_path_text(destination)
        if (not destination.is_absolute() or ".." in destination.parts or
            physical_path(destination.parent, directory=True) != p.parent or
            destination.name != filename or destination.exists() or destination.is_symlink()):
            raise StartupError("Use the suggested new output filename in the same private configuration directory")
        with new_file(destination) as f:
            f.write(rendered.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
    return {"platform": native, "label": label, "filename": filename,
            "read_only": True, "loopback": "127.0.0.1:" + str(port),
            "service_installed": False, "service_started": False,
            "manual_activation_required": True, "template_written": output is not None,
            "configuration_hash_locked": True,
            "runtime_preflight": runtime_preflight,
            "note": "User session/login startup only. Recheck and regenerate a new template after configuration changes."}

def probe_boundaries(port):
    """No credentials or redirects. Verify responses without reading body."""
    port = port_number(port)
    checks = (
        ("no_token", {}, 401),
        ("foreign_host", {"Host": f"mhomebento.invalid:{port}"}, 403),
        ("foreign_origin", {"Origin": f"http://mhomebento.invalid:{port}"}, 403),
    )
    statuses = {}
    for stage, headers, expected in checks:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            conn.request("POST", "/mcp", b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                         {"Content-Type": "application/json", **headers})
            response = conn.getresponse()
            try:
                status = response.status
            finally:
                response.close()
        except (OSError, http.client.HTTPException):
            raise StartupProbeError(stage) from None
        finally:
            conn.close()
        if status != expected:
            raise StartupProbeError(stage, status)
        statuses[stage] = status
    return statuses


def verify(config, port):
    # Revalidate the chosen config and exact Host/Origin *before* contacting
    # anything. This is not identity verification; a different listener could
    # emit the same status. Owner must separately use same-home read token.
    _, c, _ = check_config(config, port)
    runtime_preflight = check_runtime(c)
    statuses = probe_boundaries(port)
    return {
        "status": "loopback_unauthenticated_boundaries_verified",
        "loopback": f"127.0.0.1:{port}",
        "runtime_preflight": runtime_preflight,
        "http_status": statuses,
        "auth_header_sent": False,
        "control_commands_sent": 0,
        "gateway_identity_verified": False,
        "service_autostart_verified": False,
        "physical_appliance_verification": False,
        "note": "Local HTTP boundary only. Verify backend/version and read-only tool list using this home's own read token before claiming gateway readiness.",
    }

class LoopbackHTTPServer(GatewayLoopbackHTTPServer):
    """Use the same exclusive numeric loopback server as foreground serve."""
    def server_bind(self):
        try:
            super().server_bind()
        except Rejected as e:
            raise StartupError(str(e)) from None

def run(config, port, expected):
    p, c, digest = check_config(config, port, require_owner=True)
    if host_platform() not in PLATFORMS:
        raise StartupError("Guarded startup unavailable on this host")
    if not isinstance(expected, str) or not HASH.fullmatch(expected) or digest != expected:
        raise StartupError("Reviewed configuration changed; regenerate the startup plan")
    check_runtime(c)
    # Pass this exact checked snapshot to Gateway rather than reopening config.
    # No service-manager commands, no cloud login, no physical device actions.
    from mhomebento import Gateway, Handler, Rejected
    try:
        gateway = Gateway(c, p.parent)
    except Rejected:
        raise StartupError("Existing gateway validation failed") from None
    # Independent runtime defense, even if a future Gateway changes its default.
    if gateway.write_enabled is not False or gateway.control_token is not None:
        raise StartupError("Gateway refused: startup must remain strictly read-only")
    with LoopbackHTTPServer(("127.0.0.1", port), Handler) as server:
        server.gateway = gateway
        logging.info("MHomeBento read-only startup listener active on loopback")
        server.serve_forever()

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    cmds = ap.add_subparsers(dest="command", required=True)
    p = cmds.add_parser("plan")
    r = cmds.add_parser("run", help="guarded foreground listener; automatically used only after owner's explicit activation")
    v = cmds.add_parser("verify", help="unauthenticated local HTTP boundary check; no token or device read")
    for cmd in (p, r, v):
        cmd.add_argument("--config", required=True, type=Path)
        cmd.add_argument("--port", required=True, type=int)
    p.add_argument("--platform", choices=["auto", "linux", "macos", "windows", "openwrt"], default="auto")
    p.add_argument("--instance")
    p.add_argument("--output", type=Path, help="write a new private named template; default is preview only")
    r.add_argument("--config-sha256", required=True)
    args = ap.parse_args()
    try:
        if args.command == "plan":
            print(json.dumps(plan(args.config, args.port, args.instance, args.platform, args.output), ensure_ascii=False, indent=2))
        elif args.command == "verify":
            print(json.dumps(verify(args.config, args.port), ensure_ascii=False, indent=2))
        else:
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
            run(args.config, args.port, args.config_sha256)
        return 0
    except StartupRuntimeError as exc:
        # Fixed codes only; never leak provider stderr, auth details, paths,
        # or third-party exception messages in service logs.
        print(f"Startup refused: {exc.category}; use the dedicated gateway Python with requirements-community.txt (see STARTUP.md).", file=sys.stderr)
        # Configuration/environment errors cannot heal on timed retries.
        # systemd's generated unit suppresses retries for this specific code.
        return 78
    except StartupBindingError as exc:
        print(f"Startup refused: {exc.category}; use the configured port or review matching exact loopback Host/Origin entries yourself. No entries changed (see STARTUP.md).", file=sys.stderr)
        return 78
    except StartupOwnerError:
        print("Startup refused: native_startup_requires_ordinary_owner; use an ordinary owner account, not root (see STARTUP.md).", file=sys.stderr)
        return 2
    except StartupProbeError as exc:
        # Stages are generated internally; HTTP status only, no raw body, URL,
        # server header, credential or upstream exception text.
        message = "loopback_unreachable_or_invalid_http" if exc.status is None else f"unexpected HTTP {exc.status}"
        print(f"Local verify failed: {exc.stage}; {message}. Check the intended local service; no credential sent.", file=sys.stderr)
        return 1
    except (StartupError, MaintenanceError, PrivateFileError, OSError,
            ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        # Do not print private configuration or paths on failure.
        print("Startup refused: check read-only private config, exact local port, current platform and new filename; see STARTUP.md.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0

if __name__ == "__main__":
    raise SystemExit(main())
