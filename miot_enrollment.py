#!/usr/bin/env python3
"""Opt-in community MIoT LAN enrollment for owner-approved, exact local devices.

Preview is offline except the explicitly selected public specification fetch.
No account login, device discovery, token extraction, or appliance writes.
"""
import argparse
import ipaddress
import json
import re
import stat
import sys
from pathlib import Path

from mhomebento import MiotLan, ID_RE, clean_text, integer, secret_file, Rejected
from miot_spec import URN, MAX_SPEC, fetch, inspect_spec, name
from miot_lan_extended import (MiotLanExtended, READ_TYPES, SENSOR_TYPES, model_urn_matches, runtime_kind, read_mapping_candidates, validate_extended)
from private_files import verify_private, PrivateFileError, write_private_new

TOKEN_NAME = re.compile(r"[a-zA-Z0-9_-]{1,100}\.token")
PREVIEW_NAME = re.compile(r"miot-[a-zA-Z0-9_-]{1,80}\.json")
MODEL = re.compile(r"[A-Za-z0-9_.-]{1,100}")
LAN = tuple(ipaddress.ip_network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
MAX_DEVICES = 20
OPS = {"light": {"brightness", "color_temperature"}, "fan": {"percentage"}}


class EnrollmentError(Exception):
    pass


def private_dir(value):
    p = Path(value)
    if not p.is_absolute() or ".." in p.parts or str(p).startswith("\\\\"):
        raise EnrollmentError("Use an absolute, local private directory")
    if p.resolve(strict=True) != p:
        raise EnrollmentError("Use the physical path, not a symbolic link")
    for part in (p, *p.parents):
        st = part.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise EnrollmentError("Symbolic links and reparse paths are not supported")
    verify_private(p, directory=True)
    return p


def private_file(root, basename, pattern):
    if not isinstance(basename, str) or not pattern.fullmatch(basename):
        raise EnrollmentError("Use a dedicated local filename, not a path")
    p = root / basename
    verify_private(p)
    st = p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise EnrollmentError("Use an ordinary unlinked private file")
    if st.st_size > MAX_SPEC:
        raise EnrollmentError("Private file is too large")
    return p


def checked_ip(value):
    if not isinstance(value, str):
        raise EnrollmentError("Supply one exact RFC1918 private IPv4 address")
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        raise EnrollmentError("Supply one exact RFC1918 private IPv4 address") from None
    if not any(addr in n for n in LAN):
        raise EnrollmentError("Supply one exact RFC1918 private IPv4 address")
    return str(addr)


def token_path(root, filename):
    if not isinstance(filename, str) or filename in {"read.token", "control.token"} or filename.startswith("client-"):
        raise EnrollmentError("Use a separate owner-provided device token")
    p = private_file(root, filename, TOKEN_NAME)
    if not re.fullmatch("[0-9a-fA-F]{32}", secret_file(p)):
        raise EnrollmentError("Device token must be an exact 32-character hex value")
    return p


def get_spec(urn, spec_file=None):
    if not isinstance(urn, str) or not URN.fullmatch(urn):
        raise EnrollmentError("An exact official MIoT device URN is required")
    if spec_file is None:
        spec = fetch(urn)
    else:
        p = Path(spec_file)
        if not stat.S_ISREG(p.lstat().st_mode) or p.stat().st_size > MAX_SPEC:
            raise EnrollmentError("Use a local regular model specification JSON file")
        spec = json.loads(p.read_bytes())
    if not isinstance(spec, dict) or spec.get("type") != urn:
        raise EnrollmentError("Specification does not match the requested URN")
    return spec


def map_spec(spec, model):
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise EnrollmentError("Supply the exact device model")
    urn = spec.get("type", "")
    if not isinstance(urn, str) or not URN.fullmatch(urn):
        raise EnrollmentError("Invalid device specification")
    fields = urn.split(":")
    kind, slug = fields[3], fields[5]
    if kind not in OPS and kind not in READ_TYPES:
        raise EnrollmentError("Only ordinary light/fan and supported read-only environmental devices are allowed")
    if not model_urn_matches(model,urn):
        raise EnrollmentError("Exact model and specification model ID do not match")
    r = inspect_spec(spec,extended_read=kind in READ_TYPES)
    rows = r["properties"]
    pairs = [(p["siid"], p["piid"]) for p in rows]
    if len(pairs) != len(set(pairs)):
        raise EnrollmentError("Duplicate or aliased specification properties")
    if any(not isinstance(s, dict) for s in spec["services"]):
        raise EnrollmentError("Invalid specification services")
    service_ids = [s.get("iid") for s in spec["services"]]
    if any(not integer(s, 1, 65535 if kind in READ_TYPES else 255) for s in service_ids) or len(service_ids) != len(set(service_ids)):
        raise EnrollmentError("Ambiguous or invalid specification services")
    power = [p for p in rows if p["service"] == kind and p["property"] == "on"]
    if kind in READ_TYPES:
        props=read_mapping_candidates(rows,kind)
        if kind in SENSOR_TYPES:
            if not props:raise EnrollmentError("No supported numeric environmental sensor metric")
            return runtime_kind(kind), None, {}, props
        if len(power)!=1 or power[0]["format"]!="bool":
            raise EnrollmentError("No unique supported read-only boolean power mapping")
        return runtime_kind(kind), [power[0]["siid"],power[0]["piid"]], {}, props
    if len(power) != 1 or not r["power_mapping_candidate"]:
        raise EnrollmentError("No unique supported read/write boolean power mapping")
    # Optional mappings must be unique; incompatible unit/range is omitted, never guessed.
    optional = {"brightness": "brightness", "color_temperature": "color-temperature", "percentage": "fan-level"}
    for op in OPS[kind]:
        candidates = [p for p in rows if p["service"] == kind and p["property"] == optional[op]]
        if len(candidates) > 1:
            raise EnrollmentError("Ambiguous optional-property mapping")
    return kind, r["power_mapping_candidate"]["power_property"], r["miot_properties_candidates"], None


def make_entry(root, ident, label, room, ip, model, filename, spec):
    if not isinstance(ident, str) or not ID_RE.fullmatch(ident):
        raise EnrollmentError("Invalid device ID")
    if not clean_text(label) or not clean_text(room):
        raise EnrollmentError("Use a short nonempty device name and room")
    ip = checked_ip(ip)
    token_path(root, filename)
    kind, power, props, metrics = map_spec(spec, model)
    entry = {
        "id": ident, "name": label, "room": room, "kind": kind, "ip": ip,
        "model": model, "device_token_file": filename,
        "power_property": power, "miot_properties": props, "allowed_ops": [],
    }
    if metrics is not None:
        entry.update(spec_urn=spec["type"],miot_read_properties=metrics)
        validate_extended(entry)
    return entry


def initial_config():
    return {
        "backend": "miot_lan", "experimental_mi_home": True,
        "allow_writes": False, "dashboard_enabled": False,
        "history_enabled": False, "allowed_hosts": ["127.0.0.1:9271", "localhost:9271"],
        "allowed_origins": [], "read_token_file": "read.token",
        "devices": [], "scenes": [], "clients": [],
    }


def validate_previous(root, basename):
    cfg = json.loads(private_file(root, basename, PREVIEW_NAME).read_bytes())
    expected = initial_config()
    if not isinstance(cfg, dict) or set(cfg) != set(expected) or any(cfg[k] != v for k, v in expected.items() if k != "devices"):
        raise EnrollmentError("Only append to an unchanged read-only MIoT enrollment preview")
    devices = cfg["devices"]
    if not isinstance(devices, list) or len(devices) >= MAX_DEVICES:
        raise EnrollmentError("Enrollment preview is malformed or full")
    ids, ips, files = set(), set(), set()
    for d in devices:
        base_keys={"id", "name", "room", "kind", "ip", "model", "device_token_file",
                   "power_property", "miot_properties", "allowed_ops"}
        extended=isinstance(d,dict) and "miot_read_properties" in d
        if not isinstance(d, dict) or set(d) != (base_keys | {"spec_urn","miot_read_properties"} if extended else base_keys) or d["allowed_ops"] != [] or not isinstance(d["kind"], str) or (not extended and d["kind"] not in OPS):
            raise EnrollmentError("Previously enrolled device must remain read-only")
        if not isinstance(d["id"], str) or not ID_RE.fullmatch(d["id"]) or not clean_text(d["name"]) or not clean_text(d["room"]) or not isinstance(d["model"], str) or not MODEL.fullmatch(d["model"]):
            raise EnrollmentError("Invalid previous enrollment identity")
        ip = checked_ip(d["ip"])
        token_path(root, d["device_token_file"])
        if d["id"] in ids or ip in ips or d["device_token_file"] in files:
            raise EnrollmentError("Duplicate previous enrollment")
        ids.add(d["id"]); ips.add(ip); files.add(d["device_token_file"])
        if extended:
            validate_extended(d)
            continue
        pair = d["power_property"]
        if not isinstance(pair, list) or len(pair) != 2 or not all(integer(i, 1, 255) for i in pair):
            raise EnrollmentError("Invalid previous power mapping")
        props = d["miot_properties"]
        if not isinstance(props, dict) or set(props) - OPS[d["kind"]]:
            raise EnrollmentError("Invalid previous property mappings")
        used = {tuple(pair)}
        for op, p in props.items():
            if not isinstance(p, dict) or set(p) != {"siid", "piid", "minimum", "maximum", "step"}:
                raise EnrollmentError("Invalid previous property mapping")
            lo, hi = (1800, 7000) if op == "color_temperature" else (1, 100)
            if not (integer(p["siid"], 1, 255) and integer(p["piid"], 1, 255) and
                    integer(p["minimum"], lo, hi) and integer(p["maximum"], p["minimum"], hi) and
                    integer(p["step"], 1, p["maximum"]-p["minimum"]+1)):
                raise EnrollmentError("Invalid previous property range")
            pp = p["siid"], p["piid"]
            if pp in used:
                raise EnrollmentError("Aliased previous mappings")
            used.add(pp)
    return cfg


def create_preview(root, entry, output, base=None, apply=False):
    if not PREVIEW_NAME.fullmatch(output):
        raise EnrollmentError("Output must be a new miot-*.json basename")
    path = root / output
    if path.exists() or path.is_symlink():
        raise EnrollmentError("Refusing to overwrite an existing file")
    gateway_token = secret_file(private_file(root, "read.token", TOKEN_NAME))
    if len(gateway_token) < 32 or gateway_token == secret_file(root / entry["device_token_file"]):
        raise EnrollmentError("Use a separate random gateway read token")
    cfg = validate_previous(root, base) if base else initial_config()
    for d in cfg["devices"]:
        if gateway_token == secret_file(root / d["device_token_file"]):
            raise EnrollmentError("Use separate gateway and device tokens")
        if any(d[k] == entry[k] for k in ("id", "ip", "device_token_file")):
            raise EnrollmentError("Duplicate device target, ID or token file")
    cfg["devices"].append(entry)
    if apply:
        write_private_new(path, json.dumps(cfg, ensure_ascii=False, indent=2))
        verify_private(path)
    return {"operation": "preview_only", "file_written": bool(apply),
            "output": output, "backend": "miot_lan", "enrolled": len(cfg["devices"]),
            "kind": entry["kind"], "power_mapping": entry["power_property"],
            "optional_mappings": sorted(entry["miot_properties"]),
            "read_only_metrics": sorted(entry.get("miot_read_properties",{})),
            "allow_writes": False, "requires_owner_review": True,
            "physical_verification": False, "official_cloud_authorization": False}


def probe(root, entry, confirmed=False):
    if not confirmed:
        raise EnrollmentError("Read-only network probe requires explicit owner confirmation")
    d = dict(entry, device_token_file=str(root / entry["device_token_file"]))
    adapter = MiotLanExtended([d])
    r = adapter.read(d)  # exact model info + get_property only
    return {"operation": "read_only_probe", "model_match": True,
            "reported_state": r["state"], "power_state": r["state"] if d["power_property"] is not None else None,
            "verified_read_metrics": sorted(set(r["attributes"]) & set(d.get("miot_read_properties",{}))),
            "verified_optional_ranges": sorted(r["verified_miot_ranges"]),
            "writes_sent": False, "official_cloud_authorization": False,
            "note": "Reported device state, not independent physical verification."}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for command in ("preview", "probe"):
        c = sub.add_parser(command)
        c.add_argument("--dir", required=True)
        c.add_argument("--id", required=True)
        c.add_argument("--name", required=True)
        c.add_argument("--room", required=True)
        c.add_argument("--ip", required=True)
        c.add_argument("--model", required=True)
        c.add_argument("--token-file", required=True, help="private local device *.token basename")
        c.add_argument("--urn", required=True, help="exact reviewed official MIoT spec URN")
        c.add_argument("--spec-file", help="local copy of the exact public specification; otherwise fetch public spec")
        if command == "preview":
            c.add_argument("--output", default="miot-preview.json")
            c.add_argument("--base", help="existing unchanged read-only preview basename")
            c.add_argument("--apply-preview", action="store_true", help="write a new private preview file only")
        else:
            c.add_argument("--confirm-owner-probe", action="store_true", help="confirm exact endpoint is owned and approved for read-only UDP")
    return p


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    try:
        if a.command == "probe" and not a.confirm_owner_probe:
            raise EnrollmentError("Read-only network probe requires explicit owner confirmation")
        root = private_dir(a.dir)
        s = get_spec(a.urn, a.spec_file)
        entry = make_entry(root, a.id, a.name, a.room, a.ip, a.model, a.token_file, s)
        result = (create_preview(root, entry, a.output, a.base, a.apply_preview)
                  if a.command == "preview" else probe(root, entry, a.confirm_owner_probe))
    except EnrollmentError as e:
        p.exit(2, str(e) + "\n")
    except (OSError, Rejected, PrivateFileError, ValueError, TypeError, KeyError, AttributeError):
        p.exit(2, "Enrollment or read-only probe unavailable; check local permissions, device identity and specification.\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
