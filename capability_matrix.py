#!/usr/bin/env python3
"""Offline, aggregate-only capability evidence matrix from private MHomeBento audit pages."""
import argparse
from collections import Counter, defaultdict
import json
import math
import re
from pathlib import Path
import sys

from community_backend import APPLIANCE_RULES, APPLIANCE_FIELDS, CATEGORIES, ENUM_FIELDS, METRICS, PROPS
try:
    from community_backend import PROVIDER_FAILURE_REASONS
except ImportError:  # older gateway builds did not publish secondary failure reasons
    PROVIDER_FAILURE_REASONS = frozenset()
from mhome import DIAGNOSTIC_COUNTS
from mhomebento import DOMAINS, OPS
from private_files import PrivateFileError, verify_private

MAX_FILE = 2 * 1024 * 1024
MAX_ROWS = 10000
MAX_PAGES = 1024
MAX_INPUT_BYTES = 32 * 1024 * 1024
STATUS = ("reported", "unknown", "unavailable", "query_failed")
BACKENDS = {"demo", "ha", "miot_lan", "mijia_cloud", "community_cloud"}
SCOPES = {"simulation", "xiaomi_home_only", "experimental_mi_home"}
FIELD_NAMES = frozenset(METRICS.values()) | frozenset(ENUM_FIELDS.values()) | APPLIANCE_FIELDS | {"muted", "power_state"}
CHANNEL = re.compile(r"[1-9][0-9]{0,4}:[1-9][0-9]{0,4}")
PUBLIC_MODEL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}(?:\.[A-Za-z0-9_-]{1,32}){2,4}")
PUBLIC_SPEC = re.compile(r"urn:miot-spec-v2:device:([a-z0-9-]+):[A-Fa-f0-9]{8}:([a-z0-9_-]{1,67}):[0-9]{1,5}(?::[A-Fa-f0-9]{8})?")
APPLIANCE_BOOLEAN_FIELDS = frozenset(rule[2] for rules in APPLIANCE_RULES.values() for rule in rules.values() if rule[1] in {"bool", "boolean"})
APPLIANCE_ENUM_FIELDS = frozenset(rule[2] for rules in APPLIANCE_RULES.values() for rule in rules.values() if rule[1] == "enum")
VERSION_LABEL = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")

class MatrixError(ValueError):
    pass

def require(condition):
    if not condition:
        raise MatrixError("Invalid or inconsistent evidence")

def integer(x, lo=0, hi=MAX_ROWS):
    return type(x) is int and lo <= x <= hi

def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj)
        obj[key] = value
    return obj

def read_private_json(path):
    # Inputs can contain private household identifiers. Read only explicitly
    # selected owner-local files with the existing permission guard.
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path)
    verify_private(path.parent, directory=True)
    verify_private(path)
    require(path.stat().st_nlink == 1 and path.stat().st_size <= MAX_FILE)
    with path.open("rb") as f:
        raw = f.read(MAX_FILE + 1)
    require(len(raw) <= MAX_FILE)
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                     parse_constant=lambda _: (_ for _ in ()).throw(MatrixError("Invalid number")))
    require(isinstance(obj, dict))
    return obj

def public_groups(config):
    """Optional configured model metadata, not a second live identity check.

    Do not follow credential paths or read any other configuration files.
    Only model labels agreeing with the structured public-looking URN are
    emitted. All other strings (including DID and raw URN) are omitted.
    """
    require(isinstance(config, dict) and config.get("backend") == "community_cloud"
            and config.get("allow_writes") is False)
    devices = config.get("devices")
    require(isinstance(devices, list) and len(devices) <= MAX_ROWS)
    groups = {}
    for row in devices:
        require(isinstance(row, dict))
        ident, kind, category, model, urn = (row.get(k) for k in ("id", "kind", "category", "model", "spec_type"))
        require(isinstance(ident, str) and ident not in groups and kind in DOMAINS)
        require(isinstance(category, str) and CATEGORIES.get(category) == kind)
        valid_label = (isinstance(model, str) and PUBLIC_MODEL.fullmatch(model)
                       and isinstance(urn, str) and PUBLIC_SPEC.fullmatch(urn))
        if valid_label:
            spec_category, maker_model = PUBLIC_SPEC.fullmatch(urn).groups()
            parts = model.split(".")
            valid_label = spec_category == category and maker_model.casefold() == (parts[0]+"-"+parts[-1]).casefold()
        groups[ident] = (kind, category, model if valid_label else None)
    return groups

def valid_operation_list(obj, kind):
    require(isinstance(obj, list) and all(isinstance(x, str) and x in OPS.get(kind, ()) for x in obj))
    require(len(obj) == len(set(obj)))
    return frozenset(obj)

def observations(record):
    if "read_observation" not in record:
        return None  # audit did not sample this field payload (or request failed)
    o = record["read_observation"]
    require(isinstance(o, dict))
    if not o:
        return None
    attrs = o.get("attributes")
    require(isinstance(attrs, dict) and o.get("state") in {"on","off","measurement","unknown","unavailable"})
    found, considered, partial = set(), set(), set()
    if o["state"] in {"on", "off"} and record["status"] == "reported":
        found.add("power_state")
    for name, value in attrs.items():
        if name == "switch_channel_states":
            require(isinstance(value, dict) and 1 <= len(value) <= 8)
            for key, state in value.items():
                require(isinstance(key, str) and CHANNEL.fullmatch(key)
                        and (type(state) is bool or state is None))
                field = "switch_channel:" + key
                considered.add(field)
                if type(state) is bool and record["status"] == "reported":
                    found.add(field)
                elif type(state) is bool and record["status"] == "unknown" and o["state"] == "unknown" and record["kind"] == "switch":
                    partial.add(field)
        elif name in FIELD_NAMES - {"power_state"}:
            # The original audit sanitizes the value. Revalidate only shape and
            # discard it immediately; no values reach this report.
            boolean = name == "muted" or name in APPLIANCE_BOOLEAN_FIELDS
            enum = name in ENUM_FIELDS.values() or name in APPLIANCE_ENUM_FIELDS or name.endswith("_code")
            valid = type(value) is bool if boolean else type(value) in (int,bool) if enum else (
                type(value) in (int, float) and math.isfinite(value) and abs(value) <= 1e9)
            if valid and (type(value) is bool or abs(value) <= 1e9) and record["status"] == "reported":
                found.add(name)
            considered.add(name)
    return found, considered, partial

def candidate_names(kind, category):
    """Static gateway candidates, not proof that a model declares a property."""
    if category in APPLIANCE_RULES:
        return {rule[2] for rule in APPLIANCE_RULES[category].values()}
    if category == "night-light":
        return {"battery_level", "illumination_lux"}
    names = set()
    for prop in PROPS.get(kind, ()):
        if prop in METRICS:
            names.add(METRICS[prop])
        elif prop in ENUM_FIELDS:
            names.add(ENUM_FIELDS[prop])
        elif prop == "on":
            names.add("power_state")
        elif prop == "mute":
            names.add("muted")
    return names

def summarize_coverage(coverage):
    if coverage is None:
        return None
    require(isinstance(coverage, dict) and coverage.get("physical_verification") is False
            and coverage.get("independent_cloud_control_verified") is False)
    counts = coverage.get("counts")
    keys = ("supported_candidates","unsupported_category","invalid_identity","outside_selected_home","unknown_home","invalid_row")
    require(isinstance(counts, dict) and all(integer(counts.get(k)) for k in keys))
    total, selected = coverage.get("returned_rows"), coverage.get("selected_home_rows")
    require(integer(total) and integer(selected) and sum(counts[k] for k in keys) == total)
    require(sum(counts[k] for k in keys[:3]) == selected)
    return {"provider_returned_rows":total, "selected_home_rows":selected,
            "counts":{k:counts[k] for k in keys},
            "note":"Separate provider directory snapshot; not full App inventory or matched to audit rows."}

def failure_reasons(row, diagnostics):
    """Validate optional secondary error counts; they never add devices/errors."""
    raw = row.get("provider_failure_reasons", {})
    require(isinstance(raw, dict))
    if not raw:
        return {}
    primary = diagnostics.get("provider_property_read_error",0) + diagnostics.get("provider_channel_read_error",0)
    require(all(k in PROVIDER_FAILURE_REASONS and integer(v,1,10) for k,v in raw.items()))
    require(sum(raw.values()) == primary)
    return raw

def aggregate(pages, config=None, coverage=None):
    require(isinstance(pages, list) and 1 <= len(pages) <= MAX_PAGES)
    if len(pages) == 1 and isinstance(pages[0], dict) and pages[0].get("status") == "awaiting_authorization":
        p = pages[0]
        require(p.get("backend") == "standalone" and p.get("scope") == "awaiting_official_authorization"
                and p.get("physical_verification") is False and p.get("control_commands_sent") == 0
                and p.get("matching_total") is None and p.get("devices") == [] and config is None and coverage is None)
        return {"schema_version":1,"status":"awaiting_authorization","matching_total":None,
                "complete_for_matching_scope":False,"complete_for_enrolled_scope":False,
                "all_audited_status_reported":False,"groups":[],"physical_verification":False,"control_commands_sent":0}
    rows_by_group = defaultdict(list)
    seen_ids, seen_offsets, page_starts = set(), set(), set()
    first = pages[0]
    require(isinstance(first, dict))
    meta = (first.get("backend"), first.get("scope"), first.get("simulation"),
            first.get("version"), first.get("matching_total"), first.get("enrolled_total"))
    backend, scope, sim, version, total, enrolled = meta
    require(isinstance(backend,str) and backend in BACKENDS and scope in SCOPES
            and type(sim) is bool and sim == (backend == "demo")
            and scope == ("simulation" if backend == "demo" else "xiaomi_home_only" if backend == "ha" else "experimental_mi_home")
            and isinstance(version,str) and VERSION_LABEL.fullmatch(version)
            and integer(total) and integer(enrolled) and total <= enrolled)
    if config is not None or coverage is not None:
        require(backend == "community_cloud")
    configured = public_groups(config) if config is not None else None
    for page in pages:
        require(isinstance(page, dict) and page.get("status") == "page_checked"
                and page.get("physical_verification") is False and type(page.get("control_commands_sent")) is int
                and page["control_commands_sent"] == 0)
        require(tuple(page.get(k) for k in ("backend","scope","simulation","version","matching_total","enrolled_total")) == meta)
        offset, limit, rows = page.get("offset"), page.get("limit"), page.get("devices")
        require(integer(offset,0,total) and integer(limit,1,5) and isinstance(rows,list))
        require(len(rows) == min(limit,total-offset))
        require(page.get("next_offset") == (offset+limit if offset+limit < total else None))
        require(offset not in page_starts)
        page_starts.add(offset)
        positions = set(range(offset,offset+len(rows)))
        require(not (seen_offsets & positions))
        seen_offsets.update(positions)
        actual_counts = Counter()
        page_reasons = Counter()
        for row in rows:
            require(isinstance(row,dict))
            ident, kind, status = (row.get(k) for k in ("id","kind","status"))
            require(isinstance(ident,str) and 1 <= len(ident) <= 120 and ident not in seen_ids)
            require(isinstance(kind,str) and kind in (DOMAINS | {"unknown"}) and status in STATUS)
            seen_ids.add(ident)
            actual_counts[status] += 1
            detected = valid_operation_list(row.get("detected_operations"),kind)
            permitted = valid_operation_list(row.get("currently_verified_operations"),kind)
            require(permitted <= detected and not permitted) # input must be read-only audit
            require(status == "reported" or not detected)
            if backend in {"community_cloud","mijia_cloud"}:
                require(not detected)
            obs = observations(row)
            require(backend == "community_cloud" or obs is None)
            raw_counts = row.get("read_diagnostic_counts", {})
            require(isinstance(raw_counts,dict))
            diag = {k:v for k,v in raw_counts.items() if k in DIAGNOSTIC_COUNTS and integer(v,0,10)}
            reasons = failure_reasons(row,diag)
            require(backend == "community_cloud" or not reasons)
            page_reasons.update(reasons)
            if configured is not None:
                require(ident in configured and configured[ident][0] == kind)
                group = configured[ident]
            else:
                group = (kind,None,None)
            rows_by_group[group].append((status,detected,permitted,obs,diag,reasons))
        if "provider_failure_reason_totals" in page:
            declared = page["provider_failure_reason_totals"]
            require(isinstance(declared,dict) and all(k in PROVIDER_FAILURE_REASONS and integer(v,1,100) for k,v in declared.items())
                    and declared == dict(page_reasons))
        counts = page.get("counts")
        require(isinstance(counts,dict) and all(integer(counts.get(k)) and counts[k] == actual_counts[k] for k in STATUS))
    groups = []
    all_counts = Counter()
    all_reasons = Counter()
    for (kind,category,model), members in sorted(rows_by_group.items(),key=lambda x: tuple(k or "" for k in x[0])):
        count = len(members)
        statuses = Counter(r[0] for r in members)
        all_counts.update(statuses)
        diagnosed = Counter()
        diagnosed_reasons = Counter()
        candidate_fields = candidate_names(kind,category) if backend == "community_cloud" else set()
        all_fields = set(candidate_fields)
        for _,_,_,obs,diag,reasons in members:
            diagnosed.update(diag)
            diagnosed_reasons.update(reasons)
            if obs is not None:
                all_fields.update(obs[0] | obs[1] | obs[2])
        props = {}
        for field in sorted(all_fields):
            sampled = sum(r[3] is not None for r in members)
            observed = sum(r[3] is not None and field in r[3][0] for r in members)
            partial = sum(r[3] is not None and field in r[3][2] for r in members)
            props[field] = {"reported_typed_observation":observed,
                            "partial_typed_observation":partial,
                            "not_reported_in_sample":sampled-observed-partial,
                            "not_sampled":count-sampled,
                            "gateway_candidate":field in candidate_fields,
                            "declared_model_support":"unknown_from_audit"}
        ops = {op:{"detected_in_current_state":sum(op in r[1] for r in members),
                   "not_detected_or_unchecked":sum(op not in r[1] for r in members),
                   "currently_verified_for_read_token":sum(op in r[2] for r in members),
                   "owner_control_permission":"not_inferred",
                   "physically_verified":0}
               for op in sorted(OPS.get(kind,()))}
        all_reasons.update(diagnosed_reasons)
        groups.append({"kind":kind,"category":category,"model":model,
                       "model_source":"owner_selected_configuration_unverified_binding" if model else "not_available",
                       "audited_devices":count,"status_counts":{k:statuses[k] for k in STATUS},
                       "properties":props,"operations":ops,
                       "diagnostic_counts":dict(sorted(diagnosed.items())),
                       "provider_failure_reason_totals":dict(sorted(diagnosed_reasons.items()))})
    audited = len(seen_ids)
    complete = audited == total and seen_offsets == set(range(total))
    return {"schema_version":1,"status":"aggregate_only",
            "backend":backend,"scope":scope,"simulation":sim,"gateway_version":version,
            "matching_total":total,"enrolled_total":enrolled,"audited_devices":audited,
            "missing_matching_rows":total-audited,
            "complete_for_matching_scope":complete,
            "complete_for_enrolled_scope":complete and total == enrolled,
            "all_audited_status_reported":bool(audited) and audited == all_counts["reported"],
            "status_counts":{k:all_counts[k] for k in STATUS},
            "provider_failure_reason_totals":dict(sorted(all_reasons.items())),
            "groups":groups,"provider_coverage":summarize_coverage(coverage),
            "physical_verification":False,"control_commands_sent":0,
            "note":"Aggregate local audit evidence only. No device values, IDs, names or raw responses. "
                   "Use one household/credential and one sweep; page timestamps/identity consistency are not independently attested. "
                   "A missing observation is not proof of unsupported property. A read token cannot prove write permission or physical control."}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit", action="append",type=Path,required=True,
                   help="Repeat for private absolute JSON audit page paths (one household/sweep)")
    p.add_argument("--community-config",type=Path,help="Optional explicitly selected owner-private community config; public model labels only")
    p.add_argument("--coverage",type=Path,help="Optional separate private provider coverage snapshot")
    args = p.parse_args()
    try:
        require(1 <= len(args.audit) <= MAX_PAGES)
        paths = args.audit + ([args.community_config] if args.community_config else []) + ([args.coverage] if args.coverage else [])
        require(sum(f.stat().st_size for f in paths) <= MAX_INPUT_BYTES)
        report = aggregate([read_private_json(f) for f in args.audit],
                           read_private_json(args.community_config) if args.community_config else None,
                           read_private_json(args.coverage) if args.coverage else None)
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        return 0 if report["complete_for_matching_scope"] and report["all_audited_status_reported"] else 1
    except (OSError,UnicodeError,ValueError,TypeError,KeyError,AttributeError,OverflowError,PrivateFileError):
        print("Capability matrix refused: use consistent, private owner-local audit and optional community evidence files.",file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
