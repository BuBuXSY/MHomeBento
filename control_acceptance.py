#!/usr/bin/env python3
"""Owner-operated one-device power pilot; preview by default, never cloud writes."""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from mhome import ManualControlLink, safe
from mcp_client import LinkError
from mhomebento import ID_RE

KINDS = {"light", "fan"}
REAL_BACKENDS = {"ha": "xiaomi_home_only", "miot_lan": "experimental_mi_home"}
STATES = {"on", "off"}


def local_endpoint(url):
    """Only the owner's local gateway; no remote addresses or public endpoints."""
    u = urlsplit(url)
    if (u.scheme not in {"http", "https"} or u.hostname not in {"127.0.0.1", "::1"}
            or u.username is not None or u.password is not None or u.path != "/mcp"
            or u.query or u.fragment or u.port is None):
        raise LinkError("Use an exact numeric loopback MCP address including its port")
    return url


class PilotLink(ManualControlLink):
    """Reuse the existing, owner-scoped manual-control entry point."""
    def __init__(self, url, token_file, demo=False):
        super().__init__(local_endpoint(url), token_file)
        self.demo = demo
        self.backend = None

    def check_manual(self):
        info = super().check_manual()
        backend = info.get("backend")
        if self.demo:
            permitted = backend == "demo" and info.get("scope") == "simulation" and info.get("simulated") is True
        else:
            permitted = backend in REAL_BACKENDS and info.get("scope") == REAL_BACKENDS[backend] and info.get("simulated") is False
        if not permitted or (self.backend is not None and self.backend != backend):
            raise LinkError("Pilot permits only explicitly selected demo or existing authorized HA/local MIoT")
        self.backend = backend
        return info

    def exact_snapshot(self, device):
        args = {"device_id": device}
        report = self.decode_tool(self.remote_tool("get_device_compatibility", args))
        target = report.get("device", {})
        caps = report.get("currently_verified_operations", {})
        cap = caps.get("power") if isinstance(caps, dict) else None
        enrolled = target.get("allowed_ops")
        if (target.get("id") != device or target.get("kind") not in KINDS
                or target.get("backend") != self.backend
                or not isinstance(target.get("name"), str) or not isinstance(target.get("room"), str)
                or report.get("read_status") != "reported" or report.get("physical_verification") is not False
                or report.get("write_access") is not True
                or not isinstance(enrolled, list) or "power" not in enrolled
                or not isinstance(cap, dict) or cap.get("type") != "boolean" or "const" in cap):
            raise LinkError("Ordinary exact light/fan and currently verified power permission required")
        readback = self.decode_tool(self.remote_tool("get_device_state", args))
        identity = tuple(target[k] for k in ("id", "kind", "backend", "name", "room"))
        observed = readback.get("device", {})
        state = readback.get("state")
        if tuple(observed.get(k) for k in ("id", "kind", "backend", "name", "room")) != identity or state not in STATES:
            raise LinkError("Exact current on/off state not confirmed")
        return identity, state


def run_pilot(link, device, desired, *, apply=False, ask=input, show=lambda s: print(s, file=sys.stderr)):
    """Return a sanitized bounded receipt, never raw provider data or device identifiers."""
    if not isinstance(device, str) or not ID_RE.fullmatch(device) or desired not in STATES:
        raise ValueError("Invalid device or desired state")
    receipt = {"schema_version": 1, "operation": "power", "requested_state": desired,
               "simulation": link.demo, "physical_verification": False,
               "owner_observation_matches": False, "command_dispatch": "not_attempted",
               "status": "preflight_refused"}
    authorized = False

    def finish(status):
        receipt["status"] = status
        return receipt

    def query_observation(prompt):
        # Never interpret unknown or vague answers as off; don't reprompt.
        a = ask(prompt).strip().lower()
        return a if a in STATES else "unknown"

    try:
        link.check_manual()
        identity, before = link.exact_snapshot(device)
        receipt.update(backend=link.backend, device_kind=identity[1], before_gateway_state=before)
        if before == desired:
            return finish("already_in_requested_state")
        if not apply:
            return finish("preview_ready")
        # Only interactive owner input plus the existing exact single-operation confirmation.
        show(f"⚠️ 本次仅一项电源动作：{safe(identity[4])} / {safe(identity[3])} [{safe(device)}] · {before} → {desired}")
        if not link.demo:
            show("请确认普通灯/风扇、环境安全、无人操作；仅当前测试，不会自动恢复。")
            receipt["owner_before_physical"] = query_observation("现场实际观察（on/off/unknown）：")
            receipt["owner_before_app"] = query_observation("米家 App 当前显示（on/off/unknown）：")
            if receipt["owner_before_physical"] != before or receipt["owner_before_app"] != before:
                return finish("owner_baseline_unverified")

        def confirmation(prompt):
            nonlocal authorized
            # Existing terminal helper resolves exact enrolled target again.
            expected = f"⚠️ {safe(identity[4])} / {safe(identity[3])} [{safe(device)}] · power = {safe(desired == 'on')}"
            if prompt != expected:
                raise LinkError("Target changed")
            show(prompt)
            if ask("确认这一次操作请输入 YES（其他输入取消）：").strip() != "YES":
                return False
            # One final supported read-only check after human confirmation;
            # existing gateway execute() rechecks its device/grant before acting.
            fresh_identity, fresh_before = link.exact_snapshot(device)
            if fresh_identity != identity or fresh_before != before:
                raise LinkError("Target or state changed; no operation")
            authorized = True
            receipt["command_dispatch"] = "possibly_attempted"
            return True

        result = link.control_once(device, "power", desired == "on", confirmation)
        if not authorized and result.get("status") == "cancelled":
            return finish("cancelled")
        if not authorized:
            return finish("preflight_refused")
        if result.get("device_id") != device:
            return finish("dispatch_uncertain")
        receipt["command_dispatch"] = "receipt_received"
        reported = result.get("reported_state")
        matched = (result.get("status") == "state_matches" and isinstance(reported, dict)
                   and reported.get("state") == desired)
        receipt["gateway_command_readback_matches"] = matched
        if not matched:
            return finish("gateway_readback_unverified")
        # Independently request fresh gateway state; this is still provider evidence.
        after_identity, after = link.exact_snapshot(device)
        if after_identity != identity:
            return finish("gateway_readback_unverified")
        receipt["after_gateway_state"] = after
        if after != desired:
            return finish("gateway_readback_unverified")
        if link.demo:
            return finish("simulation_match")
        receipt["owner_after_physical"] = query_observation("现场实际观察（on/off/unknown）：")
        receipt["owner_after_app"] = query_observation("米家 App 当前显示（on/off/unknown）：")
        if receipt["owner_after_physical"] != desired or receipt["owner_after_app"] != desired:
            return finish("owner_observation_unverified")
        receipt["owner_observation_matches"] = True
        return finish("owner_observed_match")
    except (LinkError, ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, KeyboardInterrupt):
        # No auto retry, rollback, second write or raw exception output.
        if receipt["command_dispatch"] == "receipt_received":
            return finish("owner_observation_unverified" if receipt.get("after_gateway_state") == desired else "gateway_readback_unverified")
        return finish("dispatch_uncertain" if authorized else "preflight_refused")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:9271/mcp")
    p.add_argument("--control-token-file", type=Path, required=True)
    p.add_argument("--device", required=True, help="exact enrolled ordinary light/fan ID")
    p.add_argument("--target", choices=sorted(STATES), required=True)
    p.add_argument("--apply", action="store_true", help="One action only with owner terminal confirmation; default preview")
    p.add_argument("--demo", action="store_true", help="Explicitly select a simulation-only gateway (never a real appliance)")
    a = p.parse_args()
    if a.apply and (not sys.stdin.isatty() or not sys.stderr.isatty()):
        print("❌ 仅限现场交互终端确认；不接受管道自动执行。", file=sys.stderr)
        return 2
    try:
        link = PilotLink(a.url, a.control_token_file, demo=a.demo)
        def owner_input(prompt):
            print(prompt, file=sys.stderr, end="", flush=True)
            line = sys.stdin.readline()
            if not line:
                raise EOFError()
            return line
        receipt = run_pilot(link, a.device, a.target, apply=a.apply, ask=owner_input)
    except (LinkError, ValueError, TypeError, AttributeError, OSError):
        print("❌ 预检拒绝；未执行操作。核对本机网关、私有凭证与精确设备。", file=sys.stderr)
        return 2
    print(json.dumps(receipt, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if receipt["status"] in {"preview_ready", "simulation_match", "owner_observed_match"} else 1


if __name__ == "__main__":
    sys.exit(main())
