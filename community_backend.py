"""Optional, independently installed mijiaAPI 5.0.0 MCP provider; read-only.

Owner performs upstream authentication themselves. This module never logs in,
imports upstream code, reads credential contents, or proxies arbitrary tools.
"""
import asyncio
from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
import os
import re
import subprocess
import threading
from pathlib import Path

from private_files import verify_private
from cloud_bridge import DID, MODEL, CATEGORIES, BridgeError

PROVIDER_VERSION = "5.0.0"
SPEC = re.compile(r"^urn:miot-spec-v2:device:([a-z0-9-]+):[A-Za-z0-9_.:-]{1,200}$")
HOME = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
# Only these provider methods are accessible. No generic RPC or authentication.
TOOLS = {
    "list_homes": set(),
    "list_devices": {"home_id"},
    "get_device_spec": {"spec_type"},
    "get_device_properties": {"did", "prop_names"},
}
PROPS = {
    "light": ("on", "brightness", "color-temperature"),
    "fan": ("on", "fan-level", "relative-humidity", "pm2.5-density"),
    "climate": ("on", "temperature", "target-temperature", "relative-humidity"),
    "sensor": ("temperature", "relative-humidity", "battery-level", "pm2.5-density"),
    "vacuum": ("battery-level",),
    "cover": ("current-position",),
    "humidifier": ("on", "relative-humidity"),
    "media_player": ("on",),
}
METRICS = {
    "temperature": "temperature", "relative-humidity": "humidity",
    "battery-level": "battery_level", "pm2.5-density": "pm25",
    "brightness":"brightness_percent", "current-position":"position_percent",
    "target-temperature":"target_temperature", "color-temperature":"color_temperature_kelvin",
}
MAX_RESULT = 512 * 1024
METRIC_UNITS = {"temperature":{"celsius","°C"},"relative-humidity":{"percentage","%"},
                "battery-level":{"percentage","%"},"pm2.5-density":{"ug/m3","µg/m³"},
                "brightness":{"percentage","%"},"current-position":{"percentage","%"},
                "target-temperature":{"celsius","°C"},"color-temperature":{"kelvin","K"}}

@lru_cache(maxsize=128)
def public_spec_metadata(urn):
    from miot_spec import fetch, inspect_spec
    return inspect_spec(fetch(urn), extended_read=True)["properties"]

def public_numeric_metadata(urn, prop, key):
    """Verify flattened property against the exact public MIoT spec and tuple."""
    method = prop["method"]
    hits = [x for x in public_spec_metadata(urn) if x["siid"] == method["siid"]
            and x["piid"] == method["piid"] and x["property"] == key]
    if len(hits) != 1:
        return None
    source = hits[0]
    fmt = source.get("format")
    if not isinstance(fmt,str) or not (fmt == prop.get("type") or
          (prop.get("type") in {"int","uint"} and fmt.startswith(prop["type"]))):
        return None
    if source.get("range") != prop.get("range"):
        return None
    unit = source.get("unit")
    return unit if isinstance(unit,str) and unit in METRIC_UNITS.get(key,set()) else None


def safe_label(value, fallback):
    if (not isinstance(value, str) or not value.strip() or len(value) > 120
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
        return fallback
    return value


def decode_json_result(result):
    """FastMCP versions can wrap a string result in structuredContent.result."""
    if result.isError:
        raise BridgeError("Community provider call failed; check local authorization")
    payload = result.structuredContent
    if isinstance(payload, dict) and set(payload) == {"result"}:
        payload = payload["result"]
    if not isinstance(payload, (str, list, dict)):
        texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if len(texts) != 1:
            raise BridgeError("Unexpected provider response")
        payload = texts[0]
    if isinstance(payload, str):
        if len(payload.encode()) > MAX_RESULT:
            raise BridgeError("Provider response exceeds safety bound")
        try:
            payload = json.loads(payload)
        except ValueError:
            raise BridgeError("Provider response was not valid JSON") from None
    if not isinstance(payload, (dict, list)) or len(json.dumps(payload, ensure_ascii=False).encode()) > MAX_RESULT:
        raise BridgeError("Unexpected or oversized provider response")
    return payload


def catalog_coverage(raw, home):
    """Account for every returned row without disclosing excluded device details.

    Only exact selected-home rows with unique identifiers can be candidates.
    Coverage is a directory count, never a claim of physical functionality.
    """
    if not isinstance(raw, list):
        raise BridgeError("Provider directory response not a list")
    rows, seen = [], set()
    counts = {"supported_candidates": 0, "unsupported_category": 0,
              "invalid_identity": 0, "outside_selected_home": 0,
              "unknown_home": 0, "invalid_row": 0}
    categories = {}
    unsupported_categories, unsupported_models = Counter(), Counter()
    online = 0
    for x in raw:
        if not isinstance(x, dict):
            counts["invalid_row"] += 1
            continue
        if x.get("home_id") != home:
            counts["outside_selected_home" if isinstance(x.get("home_id"), str) and x.get("home_id") else "unknown_home"] += 1
            continue
        did, model, spec = x.get("did"), x.get("model"), x.get("spec_type")
        if isinstance(did, str) and DID.fullmatch(did):
            if did in seen:
                raise BridgeError("Duplicate provider device identity; directory ambiguous")
            seen.add(did)
        m = SPEC.fullmatch(spec) if isinstance(spec, str) else None
        if not isinstance(did, str) or not DID.fullmatch(did) or not isinstance(model, str) or not MODEL.fullmatch(model) or not m:
            counts["invalid_identity"] += 1
            continue
        category = m.group(1)
        # Report only known categories; do not echo arbitrary untrusted spec text.
        kind = CATEGORIES.get(category)
        if kind not in PROPS:
            counts["unsupported_category"] += 1
            categories["unsupported"] = categories.get("unsupported", 0) + 1
            # Public specification category and manufacturer model only. Never
            # emit device IDs, serial numbers, user labels or raw spec URNs.
            unsupported_categories[category if len(category) <= 48 else "other"] += 1
            public_model = model if re.fullmatch(r"[a-zA-Z0-9_-]{1,32}(?:\.[a-zA-Z0-9_-]{1,32}){2,4}", model) else "other"
            unsupported_models[public_model] += 1
            continue
        counts["supported_candidates"] += 1
        categories[category] = categories.get(category, 0) + 1
        online += int(x.get("isOnline") is True)
        rows.append({
            "id": "community_" + hashlib.sha256(did.encode()).hexdigest()[:16],
            "community_did": did,
            "model": model, "spec_type": spec, "category": category,
            "kind": kind, "name": safe_label(x.get("name"), model),
            "room": safe_label(x.get("room"), "未分配"), "allowed_ops": [],
            "_online": x.get("isOnline") is True,
        })
    report = {"returned_rows": len(raw), "counts": counts,
              "candidate_categories": categories, "candidates_reported_online": online,
              "unsupported_categories": dict(sorted(unsupported_categories.items())),
              "unsupported_models": dict(sorted(unsupported_models.items())),
              "selected_home_rows": counts["supported_candidates"] + counts["unsupported_category"] + counts["invalid_identity"],
              "independent_cloud_control_verified": False,
              "physical_verification": False,
              "note": "Provider-returned rows only; not a full Mi Home app inventory. Candidates require a subsequent state probe; cloud control remains unavailable."}
    return rows, report


def candidate_rows(raw, home):
    """Require exact home-ID, DID, model and MIoT category."""
    return catalog_coverage(raw, home)[0]


def check_identity(d):
    did, model, spec = d.get("community_did"), d.get("model"), d.get("spec_type")
    m = SPEC.fullmatch(spec) if isinstance(spec, str) else None
    if (not isinstance(did, str) or not DID.fullmatch(did) or
        not isinstance(model, str) or not MODEL.fullmatch(model) or not m or
        m.group(1) != d.get("category") or CATEGORIES.get(m.group(1)) != d.get("kind")
        or d.get("allowed_ops") != []):
        raise BridgeError("Invalid community provider device enrollment")


class MijiaProvider:
    def __init__(self, c, base):
        if c.get("allow_writes") is True:
            raise BridgeError("Community provider is strictly read-only")
        self.home = c.get("community_home_id")
        if not isinstance(self.home, str) or not HOME.fullmatch(self.home):
            raise BridgeError("Set an exact owner-selected community_home_id")
        self.exe = Path(c.get("community_executable", ""))
        if (not self.exe.is_absolute() or self.exe.name.lower() not in ("mijiaapi", "mijiaapi.exe")
                or not self.exe.is_file() or not os.access(self.exe, os.X_OK)):
            raise BridgeError("Set absolute path to separately installed mijiaAPI executable")
        state = c.get("community_state_dir")
        if not isinstance(state, str) or not state:
            raise BridgeError("Set owner-private community_state_dir")
        self.state = Path(base) / state
        self.auth = self.state / "auth.json"
        self._lock = threading.RLock()
        self._private()
        try:
            result = subprocess.run([str(self.exe), "--version"], capture_output=True, timeout=10,
                                    text=True, cwd=self.state, check=True)
            if not result.stdout.strip().endswith(" " + PROVIDER_VERSION):
                raise BridgeError("Unsupported community provider version; review pinned version first")
        except (OSError, subprocess.SubprocessError):
            raise BridgeError("Unable to verify community provider version") from None

    def _private(self):
        try:
            verify_private(self.state, directory=True)
            verify_private(self.auth)
        except Exception:
            raise BridgeError("Create owner-only provider directory/auth.json using local upstream sign-in") from None

    def _validate_call(self, name, args):
        if name not in TOOLS or not isinstance(args, dict) or set(args) != TOOLS[name]:
            raise BridgeError("Community provider tool or arguments not allowed")
        if name == "list_devices" and args["home_id"] != self.home:
            raise BridgeError("Community provider home mismatch")
        if name == "get_device_spec" and (not isinstance(args["spec_type"], str) or not SPEC.fullmatch(args["spec_type"])):
            raise BridgeError("Invalid provider spec identity")
        if name == "get_device_properties":
            did, props = args["did"], args["prop_names"]
            if (not isinstance(did, str) or not DID.fullmatch(did) or not isinstance(props, list)
                    or not props or len(props)>10 or any(not isinstance(p, str) or not any(p in v for v in PROPS.values()) for p in props)):
                raise BridgeError("Invalid provider property request")
    def call(self, name, args):
        self._validate_call(name, args)
        with self._lock:
            self._private()
            try:
                return asyncio.run(self._call(name, args))
            except BridgeError:
                raise
            except Exception:
                raise BridgeError("Community provider unavailable; check private local authorization") from None

    async def _session_steps(self, steps, timeout):
        """One bounded, isolated subprocess per logical read transaction.
        
        The generator chooses the next allowed call only after validating its
        previous result. Never share sessions between clients/homes or cache
        device membership, online state, values, authorization or credentials.
        """
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import anyio
        params = StdioServerParameters(command=str(self.exe), args=["mcp", "-p", str(self.auth.absolute())],
                                       cwd=str(self.state.absolute()), env={"MIJIA_LOG_LEVEL":"ERROR"})
        try:
            with open(os.devnull, "w") as err, anyio.fail_after(timeout):
                async with stdio_client(params, errlog=err) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        listed = await session.list_tools()
                        result = None
                        while True:
                            try:
                                name, args = steps.send(result)
                            except StopIteration as done:
                                return done.value
                            self._validate_call(name, args)
                            self._private()
                            matches = [t for t in listed.tools if t.name == name]
                            if len(matches) != 1 or not set(args) <= set(matches[0].inputSchema.get("properties", {})):
                                raise BridgeError("Expected provider tool contract changed")
                            result = decode_json_result(await session.call_tool(name, args))
        finally:
            steps.close()

    async def _call(self, name, args):
        def one():
            return (yield name, args)
        return await self._session_steps(one(),30)

    def _read_transaction(self, d):
        # HTTP read-link timeout is 50 seconds. Use a bounded provider session
        # below that limit and do not retry on failed/ambiguous reads.
        return asyncio.run(self._session_steps(self._read_steps(d), 42))

    def owner_homes(self):
        """Local setup only; never publish through an MCP/API endpoint."""
        homes = self.call("list_homes", {})
        if not isinstance(homes, list):
            raise BridgeError("Provider household directory unavailable")
        out, seen = [], set()
        for x in homes:
            if not isinstance(x, dict):
                continue
            ident = x.get("id")
            if not isinstance(ident, str) or not HOME.fullmatch(ident):
                continue
            if ident in seen:
                raise BridgeError("Duplicate household identity")
            seen.add(ident)
            out.append({"id":ident,"name":safe_label(x.get("name"),"未命名")})
        return out

    def inventory(self):
        """Local owner setup only: exact candidates and coverage from the same response."""
        rows, report = catalog_coverage(self.call("list_devices", {"home_id": self.home}), self.home)
        return [{k: v for k, v in row.items() if k != "_online"} for row in rows], report

    def coverage(self):
        """Owner-only, aggregate diagnostic. No private IDs/names or properties."""
        return self.inventory()[1]

    def discover(self):
        return self.inventory()[0]

    def read(self, d):
        check_identity(d)
        with self._lock:
            self._private()
            try:
                return self._read_transaction(d)
            except BridgeError:
                raise
            except Exception:
                raise BridgeError("Community provider unavailable; check local authorization") from None

    def _read_steps(self, d):
        # Revalidate live enrollment before each read. No fuzzy name lookups.
        rows = candidate_rows((yield "list_devices", {"home_id":self.home}), self.home)
        matched = next((x for x in rows if x["community_did"] == d["community_did"]), None)
        if not matched or any(matched[k] != d[k] for k in ("model","spec_type","category","kind")):
            raise BridgeError("Community provider device no longer matches exact enrollment")
        if not matched["_online"]:
            return {"state":"unavailable","attributes":{}}
        spec = (yield "get_device_spec", {"spec_type":d["spec_type"]})
        if not isinstance(spec, dict) or spec.get("spec_type") != d["spec_type"] or not isinstance(spec.get("properties"), list):
            raise BridgeError("Provider specification identity not verified")
        entries = spec["properties"]
        verified = {}
        failures = Counter()
        public_fetch_failed = False
        for key in PROPS[d["kind"]]:
            # The provider flattens services, and suffixes duplicate property names.
            # Refuse even a single exact match if a suffixed sibling exists.
            related = [p for p in entries if isinstance(p,dict) and isinstance(p.get("name"),str)
                       and (p["name"] == key or p["name"].startswith(key+"_") or p["name"].startswith(key+"-"))]
            if len(related) != 1 or related[0]["name"] != key:
                failures["missing_or_ambiguous_property"] += 1
                continue
            prop = related[0]
            if prop.get("rw") not in ("r","rw") or not isinstance(prop.get("method"),dict):
                continue
            method = prop["method"]
            if any(type(method.get(k)) is not int or method[k] <= 0 for k in ("siid","piid")):
                continue
            if key == "on" and prop.get("type") == "bool":
                verified[key] = prop
            # v5.0.0 omits units in flattened specs. Never infer them from
            # the name: match explicit metadata or the exact public tuple.
            elif key in METRICS and prop.get("type") in ("int","uint","float"):
                bounds=prop.get("range")
                unit = prop.get("unit")
                if unit is None and not public_fetch_failed:
                    try:
                        unit = public_numeric_metadata(d["spec_type"], prop, key)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        unit = None
                        public_fetch_failed = True
                if (isinstance(unit,str) and unit in METRIC_UNITS.get(key,set()) and isinstance(bounds,list) and len(bounds) == 3
                    and all(type(b) in (int,float) and math.isfinite(b) for b in bounds) and bounds[0] <= bounds[1] and bounds[2] > 0):
                    verified[key] = prop
                else:
                    failures["unverified_numeric_metadata"] += 1
        if not verified:
            return {"state":"unknown","attributes":{},"source":"community_provider_read_only",
                    "read_diagnostics":{"reason":"no_verified_property","counts":dict(failures)}}
        props = (yield "get_device_properties", {"did":d["community_did"], "prop_names":list(verified)})
        if not isinstance(props, dict):
            raise BridgeError("Unexpected provider properties")
        power = props.get("on") if "on" in verified else None
        state = ("on" if power else "off") if type(power) is bool else "unknown"
        attributes = {}
        for key, prop in verified.items():
            v = props.get(key)
            if key in METRICS and type(v) in (int,float):
                try:
                    if math.isfinite(v) and prop["range"][0] <= v <= prop["range"][1]:
                        attributes[METRICS[key]] = v
                except OverflowError:
                    pass
        # A verified numeric observation is a reported measurement, not a
        # power state. Never convert it to on/off.
        if state == "unknown" and attributes:
            state = "measurement"
        return {"state":state, "attributes":attributes, "source":"community_provider_read_only",
                "read_diagnostics":{"reason":"reported" if state != "unknown" else "no_valid_value",
                                    "counts":dict(failures)}}


    def set(self, d, op, value):
        raise BridgeError("Community provider does not verify ownership; writes disabled")
