#!/usr/bin/env python3
"""Owner-operated one-device control pilot; preview by default, never cloud writes."""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from mhome import ManualControlLink, safe
from mcp_client import LinkError, ReadLink
from mhomebento import ID_RE, COOLDOWN_TEXT, COOLDOWN_META_KEY

KINDS = {"light", "fan"}
REAL_BACKENDS = {"ha": "xiaomi_home_only", "miot_lan": "experimental_mi_home"}
STATES = {"on", "off"}
SETTINGS = {
    "brightness": ("light", "%", 1, 100),
    "percentage": ("fan", "%", 1, 100),
    "color_temperature": ("light", "K", 1800, 7000),
}


def integer_value(raw, operation):
    """No float, bool, guessed units or arbitrary owner text in receipts."""
    _, _, low, high = SETTINGS[operation]
    if isinstance(raw, str):
        raw = raw.strip()
        if len(raw) > 4 or not raw.isascii() or not raw.isdecimal():
            raise ValueError("Enter a bounded integer in the stated unit")
        raw = int(raw)
    if type(raw) is not int or not low <= raw <= high:
        raise ValueError("Setting outside allowed range")
    return raw


def setting_cap(cap, operation):
    """Validate the exact current verified unit and range, including step."""
    _, unit, lower, upper = SETTINGS[operation]
    if not isinstance(cap, dict) or cap.get("type") != "integer" or cap.get("unit") != unit or "const" in cap:
        raise LinkError("Expected verified setting type and unit missing")
    lo, hi, step = cap.get("minimum"), cap.get("maximum"), cap.get("step", 1)
    if (not all(type(x) is int for x in (lo, hi, step)) or not lower <= lo <= hi <= upper
            or not 1 <= step <= hi-lo+1):
        raise LinkError("Invalid verified setting bounds")
    return lo, hi, step


def in_cap(value, bounds):
    lo, hi, step = bounds
    return type(value) is int and lo <= value <= hi and (value-lo) % step == 0


def ha_fan_bounds(readback, cap_bounds):
    """Require explicit integer-compatible HA fan metadata; never guess discrete levels."""
    attrs = readback.get("attributes", {})
    if not isinstance(attrs, dict):
        raise LinkError("Fan setting granularity unavailable")
    candidates = []
    if "speed_count" in attrs:
        n = attrs["speed_count"]
        if type(n) is not int or not 1 <= n <= 100 or 100 % n:
            raise LinkError("Fan speed count is not an exact integer percentage lattice")
        candidates.append(100 // n)
    if "percentage_step" in attrs:
        step = attrs["percentage_step"]
        if (type(step) not in (int, float) or not 1 <= step <= 100
                or step != int(step) or 100 % int(step)):
            raise LinkError("Fan step is not an exact integer percentage lattice")
        candidates.append(int(step))
    if not candidates or len(set(candidates)) != 1:
        raise LinkError("Fan setting granularity unverified or inconsistent")
    step = candidates[0]
    eligible = [v for v in range(step, 101, step) if in_cap(v, cap_bounds)]
    if not eligible:
        raise LinkError("Fan lattice has no verified setting")
    return eligible[0], eligible[-1], eligible[1]-eligible[0] if len(eligible)>1 else 1


def setting_value(readback, operation, backend):
    """Strict fresh on-state + typed provider field, normalized using gateway units."""
    if not isinstance(readback, dict) or readback.get("state") != "on":
        raise LinkError("Setting inspection requires a device already on")
    attrs = readback.get("attributes")
    if not isinstance(attrs, dict):
        raise LinkError("Verified numerical readback required")
    if backend == "miot_lan":
        verified = readback.get("verified_miot_ranges")
        if not isinstance(verified, dict) or not isinstance(verified.get(operation), dict):
            raise LinkError("Exact MIoT property readback unavailable")
    if operation == "brightness":
        raw = attrs.get("brightness")
        if type(raw) is not int or not 1 <= raw <= 255:
            raise LinkError("Brightness scale unavailable")
        return integer_value(round(raw*100/255), operation)
    if operation == "color_temperature":
        # HA may retain a previous kelvin value in RGB mode; don't treat that as a current measurement.
        if backend == "ha" and attrs.get("color_mode") != "color_temp":
            raise LinkError("HA light not in verified active color-temperature mode")
        raw = attrs.get("color_temp_kelvin")
    else:
        raw = attrs.get("percentage")
    if type(raw) is not int:
        raise LinkError("Typed integer setting readback required")
    return integer_value(raw, operation)



def local_endpoint(url):
    """Only the owner's local gateway; no remote addresses or public endpoints."""
    u = urlsplit(url)
    if (u.scheme not in {"http", "https"} or u.hostname not in {"127.0.0.1", "::1"}
            or u.username is not None or u.password is not None or u.path != "/mcp"
            or u.query or u.fragment or u.port is None):
        raise LinkError("Use an exact numeric loopback MCP address including its port")
    return url


def inspect_readiness(link, device, *, demo=False):
    """One exact read-only candidate; no writes, grants, discovery or raw data."""
    if not isinstance(device, str) or not ID_RE.fullmatch(device):
        raise ValueError("Invalid exact enrolled device ID")
    receipt = {"schema_version": 1, "kind": "control_readiness",
               "status": "read_connection_unverified", "backend": None,
               "simulation": demo, "read_connection_verified": False,
               "exact_device_state_verified": False, "power_capability_detected": False,
               "control_permission_verified": False, "physical_verification": False,
               "control_commands_sent": 0}
    try:
        report = link.check(expected_role="read_only")
        info = report["gateway"]
        backend = info.get("backend")
        scope = info.get("scope")
        if backend not in {"standalone", "community_cloud", "mijia_cloud", "miot_lan", "ha", "demo"}:
            return receipt
        receipt.update(backend=backend, read_connection_verified=True)
        if demo != (backend == "demo") or info.get("simulated") is not demo:
            receipt["status"] = "mode_mismatch"
            return receipt
        if backend == "standalone":
            receipt["status"] = "authorization_pending"
            return receipt
        if backend in {"community_cloud", "mijia_cloud"}:
            receipt["status"] = "community_read_only_no_control_path"
            return receipt
        if scope != ("simulation" if demo else REAL_BACKENDS[backend]):
            receipt["status"] = "backend_scope_unverified"
            return receipt
        receipt["status"] = "exact_device_unverified"
        args = {"device_id": device}
        compat = link.decode_tool(link.remote_tool("get_device_compatibility", args))
        target = compat.get("device", {})
        keys = ("id", "kind", "backend", "name", "room")
        if (target.get("id") != device or target.get("backend") != backend
                or not isinstance(target.get("name"), str) or not isinstance(target.get("room"), str)
                or target.get("allowed_ops") != [] or compat.get("write_access") is not False
                or compat.get("currently_verified_operations") != {}
                or compat.get("physical_verification") is not False):
            return receipt
        if target.get("kind") not in KINDS:
            receipt["status"] = "ordinary_light_or_fan_required"
            return receipt
        receipt["device_kind"] = target["kind"]
        if compat.get("read_status") != "reported":
            receipt["status"] = "device_read_unverified"
            return receipt
        observation = link.decode_tool(link.remote_tool("get_device_state", args))
        observed = observation.get("device", {})
        if (tuple(target.get(k) for k in keys) != tuple(observed.get(k) for k in keys)
                or observation.get("state") not in STATES):
            receipt["status"] = "device_read_unverified"
            return receipt
        receipt["exact_device_state_verified"] = True
        caps = compat.get("detected_operations", {})
        power = caps.get("power") if isinstance(caps, dict) else None
        if not isinstance(power, dict) or power.get("type") != "boolean" or "const" in power:
            receipt["status"] = "power_capability_unverified"
            return receipt
        receipt["power_capability_detected"] = True
        receipt["status"] = "simulation_readiness_only" if demo else "ready_for_owner_grant_review"
        return receipt
    except (LinkError, ValueError, KeyError, TypeError, AttributeError, OSError):
        return receipt


class PilotLink(ManualControlLink):
    """Reuse the existing, owner-scoped manual-control entry point."""
    def __init__(self, url, token_file, demo=False):
        super().__init__(local_endpoint(url), token_file)
        self.demo = demo
        self.backend = None
        self._pilot_write_phase = "not_started"
        self._pilot_cooldown_rejected = False

    def send(self, message):
        obj = super().send(message)
        params = message.get("params")
        if (message.get("method") == "tools/call" and isinstance(params, dict)
                and params.get("name") == "set_device"
                and self._pilot_write_phase == "rpc_envelope_received"):
            # Match the exact error-only, correlated gateway receipt, not the
            # human-readable message, log absence or an unchanged device value.
            # No other request may populate or erase this one-write evidence.
            if (isinstance(obj, dict) and set(obj) == {"jsonrpc", "id", "result"}
                    and type(obj["id"]) is int and type(message.get("id")) is int
                    and obj["id"] == message["id"]):
                result = obj["result"]
                if (isinstance(result, dict) and set(result) == {"isError", "content", "_meta"}
                        and result["isError"] is True
                        and result["content"] == [{"type":"text","text":COOLDOWN_TEXT}]
                        and isinstance(result["_meta"], dict)
                        and set(result["_meta"]) == {COOLDOWN_META_KEY}):
                    evidence = result["_meta"][COOLDOWN_META_KEY]
                    self._pilot_cooldown_rejected = (
                        isinstance(evidence, dict)
                        and set(evidence) == {"schema_version", "reason", "before_dispatch"}
                        and type(evidence["schema_version"]) is int and evidence["schema_version"] == 1
                        and evidence["reason"] == "device_cooldown" and evidence["before_dispatch"] is True)
        return obj

    def _request_progress(self, message, phase):
        # Only trace the existing one-device tool. Read-only requests (initial
        # handshake, preflight and later readback) cannot overwrite this phase.
        params = message.get("params")
        if (message.get("method") == "tools/call" and isinstance(params, dict)
                and params.get("name") == "set_device"):
            if phase == "request_preparing" and self._pilot_write_phase != "not_started":
                # A second send attempt in this pilot is forbidden, and
                # cannot erase evidence of an earlier possible dispatch.
                raise LinkError("Only one write attempt is permitted per pilot")
            self._pilot_write_phase = phase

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


    def exact_setting_snapshot(self, device, operation, desired):
        """Ordinary, already-on device; exact capability and current readback."""
        kind = SETTINGS[operation][0]
        args = {"device_id": device}
        report = self.decode_tool(self.remote_tool("get_device_compatibility", args))
        target = report.get("device", {})
        caps = report.get("currently_verified_operations", {})
        enrolled = target.get("allowed_ops")
        if (target.get("id") != device or target.get("kind") != kind or target.get("backend") != self.backend
                or not isinstance(target.get("name"), str) or not isinstance(target.get("room"), str)
                or report.get("read_status") != "reported" or report.get("physical_verification") is not False
                or report.get("write_access") is not True or not isinstance(enrolled, list) or operation not in enrolled
                or not isinstance(caps, dict)):
            raise LinkError("Ordinary exact device and verified setting permission required")
        bounds = setting_cap(caps.get(operation), operation)
        if not in_cap(desired, bounds):
            raise LinkError("Requested setting outside verified range or step")
        readback = self.decode_tool(self.remote_tool("get_device_state", args))
        keys = ("id", "kind", "backend", "name", "room")
        identity = tuple(target[k] for k in keys)
        observed = readback.get("device", {})
        if tuple(observed.get(k) for k in keys) != identity:
            raise LinkError("Device identity changed")
        val = setting_value(readback, operation, self.backend)
        if self.backend == "ha" and operation == "percentage":
            bounds = ha_fan_bounds(readback, bounds)
            if not in_cap(desired, bounds):
                raise LinkError("Requested setting is not a verified fan speed percentage")
        if self.backend == "miot_lan":
            observed_bounds = readback["verified_miot_ranges"][operation]
            if any(type(observed_bounds.get(k)) is not int for k in ("minimum", "maximum", "step")) or tuple(
                    observed_bounds.get(k) for k in ("minimum", "maximum", "step")) != bounds:
                raise LinkError("MIoT verified range changed")
        if not in_cap(val, bounds):
            raise LinkError("Current setting outside verified range or step")
        return identity, val, bounds


class DispatchEvidence:
    """Coarse local, in-memory attempt evidence; no request IDs or payloads retained."""
    BEFORE_OPEN = {"not_started", "request_preparing"}

    def __init__(self, link, receipt):
        self.link = link
        self.receipt = receipt
        # Production CLI always uses PilotLink. For alternative/mock links that
        # do not expose the actual send boundary, never infer absence of a send.
        self.tracked = isinstance(link, PilotLink)
        if self.tracked:
            link._pilot_write_phase = "not_started"
            link._pilot_cooldown_rejected = False
        receipt.update(owner_confirmation_received=False, final_preflight_passed=False,
                       gateway_fresh_readback_matches=False)

    def exact_envelope_available(self):
        return not self.tracked or self.link._pilot_write_phase == "rpc_envelope_received"

    def finish(self, status):
        r = self.receipt
        phase = self.link._pilot_write_phase if self.tracked else "untracked"
        if r.get("command_dispatch") == "receipt_received":
            r["dispatch_stage"] = ("fresh_gateway_readback_matches" if r.get("gateway_fresh_readback_matches")
                                   else "exact_receipt_received")
        else:
            r["dispatch_stage"] = phase
            if self.tracked and phase in self.BEFORE_OPEN:
                r["command_dispatch"] = "not_attempted"
                if status == "dispatch_uncertain":
                    status = "dispatch_not_started"
            elif (self.tracked and phase == "rpc_envelope_received"
                    and self.link._pilot_cooldown_rejected
                    and status == "dispatch_uncertain"
                    and r["owner_confirmation_received"] and r["final_preflight_passed"]):
                # The request did reach the gateway, but its exact structured
                # local cooldown receipt establishes this attempt did not reach
                # backend dispatch. This is not a local transport non-attempt.
                r["command_dispatch"] = "rejected_before_dispatch"
                r["dispatch_stage"] = "gateway_pre_dispatch_cooldown_rejected"
                status = "gateway_cooldown_refused"
            elif self.tracked:
                # Generic errors, missing logs and unchanged state do not
                # establish non-execution after transport invocation.
                r["command_dispatch"] = "possibly_attempted"
                status = "dispatch_uncertain"
        r["status"] = status
        return r


def run_setting_pilot(link, device, operation, desired, *, apply=False, ask=input, show=lambda s: print(s, file=sys.stderr)):
    """Exact numerical gateway/App comparison; physical magnitude never asserted."""
    if not isinstance(device, str) or not ID_RE.fullmatch(device) or operation not in SETTINGS:
        raise ValueError("Invalid ordinary device or setting")
    desired = integer_value(desired, operation)
    unit = SETTINGS[operation][1]
    receipt = {"schema_version": 2, "operation": operation, "requested_value": desired, "unit": unit,
               "simulation": link.demo, "physical_verification": False, "owner_observation_matches": False,
               "owner_app_value_matches": False, "owner_power_observation_matches": False,
               "physical_numeric_verification": False, "command_dispatch": "not_attempted",
               "status": "preflight_refused"}
    authorized = False
    evidence = DispatchEvidence(link, receipt)

    def finish(status):
        return evidence.finish(status)

    def power_observation(prompt):
        value = ask(prompt).strip().lower()
        return value if value in STATES else "unknown"

    def app_observation(prompt):
        try:
            return integer_value(ask(prompt), operation)
        except ValueError:
            return "unknown"

    try:
        link.check_manual()
        identity, before, bounds = link.exact_setting_snapshot(device, operation, desired)
        receipt.update(backend=link.backend, device_kind=identity[1], before_gateway_value=before,
                       before_gateway_state="on", verified_range={"minimum": bounds[0], "maximum": bounds[1], "step": bounds[2]})
        if before == desired:
            return finish("already_in_requested_state")
        if not apply:
            return finish("preview_ready")
        show(f"⚠️ 本次仅一项设置：{safe(identity[4])} / {safe(identity[3])} [{safe(device)}] · {operation} {before}{unit} → {desired}{unit}")
        if not link.demo:
            show("确认普通灯/风扇当前已开启、环境安全；仅本次设置，不会自动恢复。物理数值不凭肉眼估算。")
            receipt["owner_before_physical"] = power_observation("现场设备电源观察（on/off/unknown）：")
            receipt["owner_before_app"] = app_observation(f"米家 App 当前显示设置（整数 {unit}，unknown 表示不清楚）：")
            if receipt["owner_before_physical"] != "on" or receipt["owner_before_app"] != before:
                return finish("owner_baseline_unverified")

        def confirmation(prompt):
            nonlocal authorized
            expected = f"⚠️ {safe(identity[4])} / {safe(identity[3])} [{safe(device)}] · {safe(operation)} = {safe(desired)}"
            if prompt != expected:
                raise LinkError("Target changed")
            show(prompt)
            if ask("确认这一次操作请输入 YES（其他输入取消）：").strip() != "YES":
                return False
            receipt["owner_confirmation_received"] = True
            fresh_identity, fresh_before, fresh_bounds = link.exact_setting_snapshot(device, operation, desired)
            if (fresh_identity, fresh_before, fresh_bounds) != (identity, before, bounds):
                raise LinkError("Target or setting changed; no operation")
            authorized = True
            receipt["final_preflight_passed"] = True
            # Conservative fallback for any uninstrumented link. Evidence from
            # the actual transport boundary replaces this on completion.
            receipt["command_dispatch"] = "possibly_attempted"
            return True

        result = link.control_once(device, operation, desired, confirmation)
        if not authorized:
            return finish("cancelled" if result.get("status") == "cancelled" else "preflight_refused")
        if result.get("device_id") != device or not evidence.exact_envelope_available():
            return finish("dispatch_uncertain")
        receipt["command_dispatch"] = "receipt_received"
        try:
            matched = (result.get("status") == "state_matches"
                       and setting_value(result.get("reported_state"), operation, link.backend) == desired)
        except (LinkError, ValueError):
            matched = False
        receipt["gateway_command_readback_matches"] = matched
        if not matched:
            return finish("gateway_readback_unverified")
        after_identity, after, after_bounds = link.exact_setting_snapshot(device, operation, desired)
        if after_identity != identity or after_bounds != bounds:
            return finish("gateway_readback_unverified")
        receipt.update(after_gateway_value=after, after_gateway_state="on")
        if after != desired:
            return finish("gateway_readback_unverified")
        receipt["gateway_fresh_readback_matches"] = True
        if link.demo:
            return finish("simulation_match")
        receipt["owner_after_physical"] = power_observation("现场设备电源观察（on/off/unknown）：")
        receipt["owner_after_app"] = app_observation(f"米家 App 当前显示设置（整数 {unit}，unknown 表示不清楚）：")
        receipt["owner_app_value_matches"] = receipt["owner_after_app"] == desired
        receipt["owner_power_observation_matches"] = receipt["owner_after_physical"] == "on"
        if not receipt["owner_app_value_matches"] or not receipt["owner_power_observation_matches"]:
            return finish("owner_observation_unverified")
        # Report self-entered App setting and on-state evidence only.
        return finish("owner_app_match_physical_value_unverified")
    except (LinkError, ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, KeyboardInterrupt):
        if receipt["command_dispatch"] == "receipt_received":
            return finish("owner_observation_unverified" if receipt.get("after_gateway_value") == desired else "gateway_readback_unverified")
        return finish("dispatch_uncertain" if authorized else "preflight_refused")


def run_pilot(link, device, desired, *, apply=False, ask=input, show=lambda s: print(s, file=sys.stderr)):
    """Return a sanitized bounded receipt, never raw provider data or device identifiers."""
    if not isinstance(device, str) or not ID_RE.fullmatch(device) or desired not in STATES:
        raise ValueError("Invalid device or desired state")
    receipt = {"schema_version": 1, "operation": "power", "requested_state": desired,
               "simulation": link.demo, "physical_verification": False,
               "owner_observation_matches": False, "command_dispatch": "not_attempted",
               "status": "preflight_refused"}
    authorized = False
    evidence = DispatchEvidence(link, receipt)

    def finish(status):
        return evidence.finish(status)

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
            receipt["owner_confirmation_received"] = True
            # One final supported read-only check after human confirmation;
            # existing gateway execute() rechecks its device/grant before acting.
            fresh_identity, fresh_before = link.exact_snapshot(device)
            if fresh_identity != identity or fresh_before != before:
                raise LinkError("Target or state changed; no operation")
            authorized = True
            receipt["final_preflight_passed"] = True
            # Conservative fallback for any uninstrumented link. Evidence from
            # the actual transport boundary replaces this on completion.
            receipt["command_dispatch"] = "possibly_attempted"
            return True

        result = link.control_once(device, "power", desired == "on", confirmation)
        if not authorized and result.get("status") == "cancelled":
            return finish("cancelled")
        if not authorized:
            return finish("preflight_refused")
        if result.get("device_id") != device or not evidence.exact_envelope_available():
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
        receipt["gateway_fresh_readback_matches"] = True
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
    credentials = p.add_mutually_exclusive_group(required=True)
    credentials.add_argument("--control-token-file", type=Path)
    credentials.add_argument("--read-token-file", type=Path, help="Separate read-only credential for readiness inspection")
    p.add_argument("--readiness", action="store_true", help="Inspect one device without granting or sending any control")
    p.add_argument("--device", required=True, help="exact enrolled ordinary light/fan ID")
    p.add_argument("--operation", choices=["power", *SETTINGS], default="power")
    p.add_argument("--target", help="power: on/off; other operations: integer percent or K")
    p.add_argument("--apply", action="store_true", help="One action only with owner terminal confirmation; default preview")
    p.add_argument("--demo", action="store_true", help="Explicitly select a simulation-only gateway (never a real appliance)")
    a = p.parse_args()
    if a.readiness:
        if a.read_token_file is None or a.apply or a.target is not None or a.operation != "power":
            p.error("Readiness requires only --read-token-file and exact device; no target or apply")
        try:
            receipt = inspect_readiness(ReadLink(local_endpoint(a.url), a.read_token_file),
                                        a.device, demo=a.demo)
        except (LinkError, ValueError, TypeError, AttributeError, OSError):
            print("Read-only readiness refused; no control sent.", file=sys.stderr)
            return 2
        print(json.dumps(receipt, ensure_ascii=False, allow_nan=False, indent=2))
        return 0 if receipt["status"] in {"ready_for_owner_grant_review", "simulation_readiness_only"} else 1
    if a.control_token_file is None or a.target is None:
        p.error("Control preview requires --control-token-file and --target")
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
        if a.operation == "power":
            receipt = run_pilot(link, a.device, a.target, apply=a.apply, ask=owner_input)
        else:
            receipt = run_setting_pilot(link, a.device, a.operation, a.target, apply=a.apply, ask=owner_input)
    except (LinkError, ValueError, TypeError, AttributeError, OSError):
        print("❌ 预检拒绝；未执行操作。核对本机网关、私有凭证与精确设备。", file=sys.stderr)
        return 2
    print(json.dumps(receipt, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if receipt["status"] in {"preview_ready", "simulation_match", "owner_observed_match", "owner_app_match_physical_value_unverified"} else 1


if __name__ == "__main__":
    sys.exit(main())
