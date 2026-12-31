#!/usr/bin/env python3
"""Offline, aggregate-only capability evidence matrix and snapshot comparison from private MHomeBento audit pages."""
import argparse
from collections import Counter, defaultdict
import hashlib
import hmac
import json
import math
import re
import secrets
from pathlib import Path
import sys

from community_backend import APPLIANCE_RULES, APPLIANCE_FIELDS, PURIFIER_READ_RULES, CATEGORIES, ENUM_FIELDS, METRICS, PROPS, HOME
from cloud_bridge import DID
try:
    from community_backend import PROVIDER_FAILURE_REASONS
except ImportError:  # older gateway builds did not publish secondary failure reasons
    PROVIDER_FAILURE_REASONS = frozenset()
try:
    from community_backend import PROVIDER_REASON_BASES
except ImportError:  # earlier audit schema does not carry basis receipts
    PROVIDER_REASON_BASES = frozenset()
from mhome import (DIAGNOSTIC_COUNTS, READ_REASONS, READ_REASON_STATUS, READ_FAILURE_CATEGORIES,
                   PROVIDER_READ_FAILURE_CATEGORIES, GATEWAY_AUDIT_FAILURE_CATEGORIES, PROVIDER_ERROR_FIELDS,
                   checked_field_diagnostics, property_receipt_fields)
from mhomebento import DOMAINS, OPS, ID_RE
from private_files import PrivateFileError, verify_private, write_private_new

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
PUBLIC_SPEC = re.compile(r"urn:miot-spec-v2:device:([a-z0-9-]+):[A-Fa-f0-9]{8}:([a-z0-9_-]{1,67}):([0-9]{1,5})(?::[A-Fa-f0-9]{8})?")
APPLIANCE_BOOLEAN_FIELDS = frozenset(rule[2] for rules in APPLIANCE_RULES.values() for rule in rules.values() if rule[1] in {"bool", "boolean"})
APPLIANCE_ENUM_FIELDS = frozenset(rule[2] for rules in (*APPLIANCE_RULES.values(), PURIFIER_READ_RULES) for rule in rules.values() if rule[1] == "enum")
# Offline, exact public-spec specimen (not a general model/firmware catalogue).
# https://miot-spec.org/miot-spec-v2/instance?type=urn%3Amiot-spec-v2%3Adevice%3Aair-purifier%3A0000A007%3Azhimi-v6%3A1
# Checked 2026-12-31: SIID 2, PIID 2 fan-level and PIID 3 mode, uint8,
# each value-list {0,1,2}. Do not extrapolate to another model or spec revision.
PURIFIER_ENUM_NAMES = frozenset({"purifier_fan_level_code", "purifier_mode_code"})
PURIFIER_EXACT_SPEC = ("fan", "air-purifier", "zhimi.airpurifier.v6",
                       "urn:miot-spec-v2:device:air-purifier:0000A007:zhimi-v6:1")
PURIFIER_EXACT_CODES = frozenset({0,1,2})
VERSION_LABEL = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")

class MatrixError(ValueError):
    pass

class AppChecklistError(MatrixError):
    """Finite, non-sensitive failure category for owner App reconciliation."""
    def __init__(self, category):
        super().__init__(category)
        self.category = category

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
        spec_version=None
        if valid_label:
            spec_category, maker_model, version = PUBLIC_SPEC.fullmatch(urn).groups()
            parts = model.split(".")
            valid_label = spec_category == category and maker_model.casefold() == (parts[0]+"-"+parts[-1]).casefold()
            if valid_label:spec_version=int(version)
        groups[ident] = (kind, category, model if valid_label else None, spec_version)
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
    if record["status"] in {"unavailable","query_failed"}:
        require(not attrs)
        return None  # no value sample; do not count absent attributes as missing readings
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
            if name in PURIFIER_ENUM_NAMES:
                valid=type(value) is int and -65536<=value<=65535
            if valid and (type(value) is bool or abs(value) <= 1e9) and record["status"] == "reported":
                found.add(name)
            considered.add(name)
    return found, considered, partial

def purifier_enum_exact_spec(device):
    return tuple(device.get(k) for k in ("kind","category","model","spec_type")) == PURIFIER_EXACT_SPEC

def purifier_enum_rechecks(row, exact_spec=False):
    """Recheck exported raw codes without fetching specs or retaining values.

    Even old samples without an exact receipt must satisfy the known enum.
    Unrecognized specs get shape-only evidence, never exact-spec credit.
    """
    if row is None:
        return {}
    observation=row.get("read_observation") or {}
    attrs=observation.get("attributes",{})
    evidence={}
    for field in sorted(PURIFIER_ENUM_NAMES & attrs.keys()):
        value=attrs[field]
        require(row["kind"]=="fan" and integer(value,-65536,65535))
        if exact_spec:
            require(value in PURIFIER_EXACT_CODES)
        if row["status"]=="reported":
            evidence[field]="exact_public_spec_enum_rechecked" if exact_spec else "shape_only_spec_not_rechecked"
    return evidence

def candidate_names(kind, category):
    """Static gateway candidates, not proof that a model declares a property."""
    if category=="air-purifier":return {rule[2] for rule in PURIFIER_READ_RULES.values()}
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

def receipt_counts(diagnostics,kind):
    result={k:diagnostics.get(k+"_"+kind+"_value",0) for k in ("valid","missing","null","invalid")}
    result["provider_error"]=diagnostics.get("provider_"+kind+"_read_error",0)
    result["total"]=sum(result.values())
    return result

def receipt_reconciliation(diagnostics, reasons, field_reasons):
    """Reconcile counted diagnostics, not the universe of possible fields.

    A provider error without a secondary reason is different from a
    classified reason with no exact field attribution (legacy/general reads).
    Never assign the latter to a channel by inference.
    """
    channel=receipt_counts(diagnostics,"channel")
    prop=receipt_counts(diagnostics,"property")
    metadata={k:diagnostics.get(k,0) for k in (
        "missing_or_ambiguous_property","unverified_numeric_metadata",
        "unverified_enum_metadata","unverified_appliance_metadata")}
    metadata["total"]=sum(metadata.values())
    by_scope={"channel":Counter(),"property":Counter(),"unattributed":Counter(reasons)}
    for f,counts in field_reasons.items():
        scope="channel" if f.startswith("switch_channel:") else "property"
        by_scope[scope].update(counts)
        by_scope["unattributed"].subtract(counts)
    require(all(v>=0 for v in by_scope["unattributed"].values()))
    errors=channel["provider_error"]+prop["provider_error"]
    classified=sum(reasons.values())
    require(classified<=errors)
    total=sum(diagnostics.values())
    require(total==channel["total"]+prop["total"]+metadata["total"])
    return {"counted_diagnostics_total":total,"channel_receipts_total":channel["total"],
            "property_receipts_total":prop["total"],"metadata_exclusions":metadata,
            "provider_errors_total":errors,"provider_errors_with_reason":classified,
            "provider_errors_without_reason":errors-classified,
            "provider_reasons_by_scope":{k:dict(sorted((r,n) for r,n in v.items() if n))
                                         for k,v in by_scope.items()}}

def basis_coverage(diagnostics,bases):
    errors=diagnostics.get("provider_property_read_error",0)+diagnostics.get("provider_channel_read_error",0)
    classified=sum(bases.values())
    require(classified<=errors)
    return {"counted_provider_errors":errors,"classified_basis_receipts":classified,
            "without_basis":errors-classified}

# One prioritized next check per audited row, not a root-cause claim. Counts
# at device scope are disjoint; provider reason/field counts remain separate.
COVERAGE_ACTIONS = (
    "check_gateway_environment", "review_owner_authorization",
    "review_gateway_or_provider_connection", "check_directory_offline",
    "review_provider_timeout", "review_provider_error",
    "review_public_spec_or_alias", "review_missing_or_invalid_receipt",
    "review_unclassified_or_legacy_evidence", "collect_typed_sample_when_authorized",
    "reported_without_counted_issue",
)
def coverage_action(member):
    status,_,_,obs,diag,reasons,fields,read_reason,failure=member
    if failure in {"gateway_dependency_missing","gateway_dependency_incompatible"}:
        return "check_gateway_environment"
    if failure=="authorization_unverified" or any(reasons.get(k) for k in (
        "reported_authorization_error","reported_permission_denied")):
        return "review_owner_authorization"
    if read_reason=="directory_reported_offline":
        return "check_directory_offline"
    if failure=="unclassified":
        return "review_unclassified_or_legacy_evidence"
    if failure=="provider_timeout" or reasons.get("reported_timeout"):
        return "review_provider_timeout"
    if failure is not None or status=="query_failed":
        return "review_gateway_or_provider_connection"
    if reasons or diag.get("provider_property_read_error") or diag.get("provider_channel_read_error"):
        return "review_provider_error"
    if read_reason=="no_verified_property" or any(diag.get(k) for k in (
        "missing_or_ambiguous_property","unverified_appliance_metadata",
        "unverified_numeric_metadata","unverified_enum_metadata")):
        return "review_public_spec_or_alias"
    if any(diag.get(k+"_"+kind+"_value") for k in ("missing","null","invalid") for kind in ("property","channel")):
        return "review_missing_or_invalid_receipt"
    if status!="reported":
        return "review_unclassified_or_legacy_evidence"
    if obs is None or not (obs[0] or obs[2]):
        return "collect_typed_sample_when_authorized"
    return "reported_without_counted_issue"

def coverage_review(counts,complete,matching_total,enrolled_total,audited):
    return {"scope_complete":complete and matching_total==enrolled_total,
            "audited_rows":audited,"unobserved_matching_rows":matching_total-audited,
            "outside_matching_scope_rows":enrolled_total-matching_total,
            "prioritized_row_counts":{k:counts.get(k,0) for k in COVERAGE_ACTIONS},
            "counts_are_disjoint":True,"action_is_advisory":True,
            "network_calls":0,"control_commands_sent":0,
            "physical_verification":False,
            "note":"One suggested next check per audited row; not proof of cause, health, authorization or unsupported hardware. No automatic retry, modification or device access."}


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
    exact_purifiers={d["id"] for d in config["devices"] if purifier_enum_exact_spec(d)} if config is not None else set()
    enum_rechecks=Counter()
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
        page_reasons = Counter();page_read_reasons=Counter();page_failures=Counter()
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
            if backend=="community_cloud":
                enum_rechecks.update(purifier_enum_rechecks(row,ident in exact_purifiers).values())
            require(backend == "community_cloud" or obs is None)
            raw_counts = row.get("read_diagnostic_counts", {})
            require(isinstance(raw_counts,dict))
            diag = {k:v for k,v in raw_counts.items() if k in DIAGNOSTIC_COUNTS and integer(v,0,10)}
            reasons = failure_reasons(row,diag)
            require(backend == "community_cloud" or not reasons)
            page_reasons.update(reasons)
            read_reason=row.get("read_reason")
            if read_reason is not None:
                require(backend=="community_cloud" and isinstance(read_reason,str) and read_reason in READ_REASONS)
                require(status==READ_REASON_STATUS[read_reason])
                page_read_reasons[read_reason]+=1
            failure_category=row.get("read_failure_category")
            if "read_failure_category" in row:
                require(backend=="community_cloud" and isinstance(failure_category,str)
                        and not any(diag.values()) and not reasons and (
                    (status=="unavailable" and read_reason=="unavailable_or_query_failed" and failure_category in PROVIDER_READ_FAILURE_CATEGORIES) or
                    (status=="query_failed" and read_reason=="gateway_query_failed" and failure_category in GATEWAY_AUDIT_FAILURE_CATEGORIES)))
                page_failures[failure_category]+=1
            fields={}
            if "field_diagnostics" in row:
                require(backend=="community_cloud" and status in {"reported","unknown"})
                fields=checked_field_diagnostics(row["field_diagnostics"],diag,reasons,kind)
                require(fields is not None)
                if configured is not None:
                    require(ident in configured)
                    cat=configured[ident][1]
                    expected=candidate_names(kind,cat)
                    if any(f.startswith("property:") for f in fields):
                        require(cat not in APPLIANCE_RULES and all(f in property_receipt_fields(kind,night_light=cat=="night-light") for f in fields))
                    else:
                        require(all(f.startswith("switch_channel:") if cat=="switch" else f in expected for f in fields))
                if obs is not None:
                    # Exact typed evidence cannot contradict the property receipt.
                    observed=obs[0]|obs[2]
                    for f,v in fields.items():
                        observation_field=f
                        if f.startswith("property:"):
                            # Compare only where gateway defines an explicit
                            # canonical observation mapping for the alias.
                            key=f[len("property:"):]
                            observation_field=METRICS.get(key,ENUM_FIELDS.get(key,{"on":"power_state","mute":"muted"}.get(key)))
                        if observation_field is not None:
                            valid=v["status"] in {"valid_channel_value","valid_property_value"}
                            if f.startswith("property:"):
                                # A valid provider value can still exceed the
                                # audit export's safe numeric bound: absence
                                # of a typed sample does not contradict it.
                                require(observation_field not in observed or valid)
                            else:
                                require(valid==(observation_field in observed))
                    if any(f.startswith("switch_channel:") for f in fields):
                        require(set(fields)=={f for f in obs[1] if f.startswith("switch_channel:")})
            if configured is not None:
                require(ident in configured and configured[ident][0] == kind)
                group = configured[ident]
            else:
                group = (kind,None,None,None)
            rows_by_group[group].append((status,detected,permitted,obs,diag,reasons,fields,read_reason,failure_category))
        if "provider_failure_reason_totals" in page:
            declared = page["provider_failure_reason_totals"]
            require(isinstance(declared,dict) and all(k in PROVIDER_FAILURE_REASONS and integer(v,1,100) for k,v in declared.items())
                    and declared == dict(page_reasons))
        if "read_reason_totals" in page:
            declared_read=page["read_reason_totals"]
            require(isinstance(declared_read,dict) and all(k in READ_REASONS and integer(v,1,5) for k,v in declared_read.items())
                    and declared_read==dict(page_read_reasons))
        if "read_failure_category_counts" in page:
            declared_failures=page["read_failure_category_counts"]
            require(backend=="community_cloud" and isinstance(declared_failures,dict)
                    and all(k in READ_FAILURE_CATEGORIES and integer(v,1,5) for k,v in declared_failures.items())
                    and declared_failures==dict(page_failures))
        counts = page.get("counts")
        require(isinstance(counts,dict) and all(integer(counts.get(k)) and counts[k] == actual_counts[k] for k in STATUS))
    groups = []
    all_counts = Counter()
    all_reasons = Counter();all_diagnostics=Counter();all_read_reasons=Counter();all_read_failures=Counter()
    all_field_reasons=defaultdict(Counter)
    all_bases=Counter();all_actions=Counter()
    for (kind,category,model,spec_version), members in sorted(rows_by_group.items(),key=lambda x: tuple(str(k) if k is not None else "" for k in x[0])):
        count = len(members)
        statuses = Counter(r[0] for r in members)
        all_counts.update(statuses)
        actions=Counter(coverage_action(r) for r in members) if backend=="community_cloud" else Counter()
        all_actions.update(actions)
        diagnosed = Counter()
        diagnosed_reasons = Counter()
        candidate_fields = candidate_names(kind,category) if backend == "community_cloud" else set()
        all_fields = set(candidate_fields)
        field_outcomes=defaultdict(Counter); field_details=defaultdict(Counter)
        field_reasons=defaultdict(Counter); field_bases=defaultdict(Counter)
        read_reasons=Counter(); read_failures=Counter(); bases=Counter()
        for _,_,_,obs,diag,reasons,fields,read_reason,failure_category in members:
            diagnosed.update(diag)
            diagnosed_reasons.update(reasons)
            if read_reason is not None:read_reasons[read_reason]+=1
            if failure_category is not None:read_failures[failure_category]+=1
            for f,v in fields.items():
                all_fields.add(f);field_outcomes[f][v["status"]]+=1
                if "detail" in v:field_details[f][v["detail"]]+=1
                if "provider_reason" in v:
                    field_reasons[f][v["provider_reason"]]+=1
                    all_field_reasons[f][v["provider_reason"]]+=1
                    if "provider_reason_basis" in v:
                        basis=v["provider_reason_basis"]
                        require(basis in PROVIDER_REASON_BASES)
                        field_bases[f][basis]+=1;bases[basis]+=1
            if obs is not None:
                all_fields.update(obs[0] | obs[1] | obs[2])
        props = {}
        for field in sorted(all_fields):
            # Generic property receipt keys are not canonical typed output
            # names. The raw key may not even have a public value mapping.
            receipt_field=field.startswith("property:")
            sampled = 0 if receipt_field else sum(r[3] is not None for r in members)
            observed = sum(r[3] is not None and field in r[3][0] for r in members) if not receipt_field else 0
            partial = sum(r[3] is not None and field in r[3][2] for r in members) if not receipt_field else 0
            props[field] = {"reported_typed_observation":observed,
                            "partial_typed_observation":partial,
                            "not_reported_in_sample":sampled-observed-partial,
                            "not_sampled":count-sampled,
                            "gateway_candidate":field in candidate_fields or receipt_field,
                            "declared_model_support":"unknown_from_audit",
                            **({"field_kind":"provider_property_receipt"} if receipt_field else {})}
        for field in sorted(field_outcomes):
            props[field]["field_diagnostic_counts"]=dict(sorted(field_outcomes[field].items()))
            props[field]["field_detail_counts"]=dict(sorted(field_details[field].items()))
            props[field]["field_provider_failure_reasons"]=dict(sorted(field_reasons[field].items()))
            props[field]["field_provider_failure_reason_basis_counts"]=dict(sorted(field_bases[field].items()))
            props[field]["field_provider_failure_reason_basis_coverage"]=basis_coverage(field_outcomes[field],field_bases[field])
            props[field]["field_diagnostic_sampled"]=sum(field_outcomes[field].values())
        # Keep status / channel receipts / property receipts distinct.
        # Legacy generic reasons cannot be assigned to channels by assumption.
        split={k:sum(v for f,c in field_reasons.items() if f.startswith("switch_channel:")==is_channel for v in c.values())
               for k,is_channel in (("channel",True),("property",False))}
        split["unattributed"]=sum(diagnosed_reasons.values())-sum(split.values())
        ops = {op:{"detected_in_current_state":sum(op in r[1] for r in members),
                   "not_detected_or_unchecked":sum(op not in r[1] for r in members),
                   "currently_verified_for_read_token":sum(op in r[2] for r in members),
                   "owner_control_permission":"not_inferred",
                   "physically_verified":0}
               for op in sorted(OPS.get(kind,()))}
        all_reasons.update(diagnosed_reasons);all_diagnostics.update(diagnosed);all_read_reasons.update(read_reasons);all_read_failures.update(read_failures);all_bases.update(bases)
        groups.append({"kind":kind,"category":category,"model":model,"spec_version":spec_version,
                       "model_source":"owner_selected_configuration_unverified_binding" if model else "not_available",
                       "audited_devices":count,"status_counts":{k:statuses[k] for k in STATUS},
                       **({"coverage_action_counts":dict(sorted(actions.items()))} if backend=="community_cloud" else {}),
                       "properties":props,"operations":ops,
                       "diagnostic_counts":dict(sorted(diagnosed.items())),
                       "provider_failure_reason_totals":dict(sorted(diagnosed_reasons.items())),
                       **({"provider_failure_reason_basis_counts":dict(sorted(bases.items())),
                           "provider_failure_reason_basis_coverage":basis_coverage(diagnosed,bases)} if backend=="community_cloud" else {}),
                       "provider_failure_reason_attribution_counts":split,
                       "channel_receipt_counts":receipt_counts(diagnosed,"channel"),
                       "property_receipt_counts":receipt_counts(diagnosed,"property"),
                       "receipt_reconciliation":receipt_reconciliation(diagnosed,diagnosed_reasons,field_reasons),
                       "read_reason_counts":dict(sorted(read_reasons.items())),
                       **({"read_failure_category_counts":dict(sorted(read_failures.items()))} if backend=="community_cloud" else {})})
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
            **({"provider_failure_reason_basis_counts":dict(sorted(all_bases.items())),
                "provider_failure_reason_basis_coverage":basis_coverage(all_diagnostics,all_bases),
                "coverage_review":coverage_review(all_actions,complete,total,enrolled,audited),
                "purifier_enum_recheck_counts":dict(sorted(enum_rechecks.items()))} if backend=="community_cloud" else {}),
            "diagnostic_counts":dict(sorted(all_diagnostics.items())),
            "channel_receipt_counts":receipt_counts(all_diagnostics,"channel"),
            "property_receipt_counts":receipt_counts(all_diagnostics,"property"),
            "receipt_reconciliation":receipt_reconciliation(all_diagnostics,all_reasons,all_field_reasons),
            "read_reason_counts":dict(sorted(all_read_reasons.items())),
            **({"read_failure_category_counts":dict(sorted(all_read_failures.items()))} if backend=="community_cloud" else {}),
            "provider_failure_reason_attribution_counts":{
                k:sum(g["provider_failure_reason_attribution_counts"][k] for g in groups)
                for k in ("channel","property","unattributed")},
            "groups":groups,"provider_coverage":summarize_coverage(coverage),
            "physical_verification":False,"control_commands_sent":0,
            "note":"Aggregate local audit evidence only. No device values, IDs, names or raw responses. "
                   "Use one household/credential and one sweep; page timestamps/identity consistency are not independently attested. "
                   "A missing observation is not proof of unsupported property. A read token cannot prove write permission or physical control."}

# Comparison deliberately consumes the original locally validated audit pages,
# not arbitrary pre-aggregated JSON or inferred identity from cohort names.
GROUP_KEYS=("kind","category","model","spec_version")
VALID_RECEIPTS=frozenset({"valid_channel_value","valid_property_value"})
FAILED_TIMEOUT="reported_timeout"

def group_key(group):
    return tuple(group[k] for k in GROUP_KEYS)

def sorted_keys(keys):
    return sorted(keys,key=lambda key:tuple(str(k) if k is not None else "" for k in key))

def count_delta(before,after):
    if before is None or after is None:return None
    return {k:after.get(k,0)-before.get(k,0) for k in sorted(set(before)|set(after))}

def snapshot_summary(matrix):
    return {k:matrix[k] for k in ("gateway_version","audited_devices","matching_total","enrolled_total",
                "missing_matching_rows","complete_for_matching_scope","complete_for_enrolled_scope",
                "all_audited_status_reported","status_counts","read_reason_counts",
                "provider_failure_reason_totals","channel_receipt_counts","property_receipt_counts",
                "provider_failure_reason_attribution_counts")}|{
                "read_failure_category_counts":matrix.get("read_failure_category_counts",{}),
                **({k:matrix[k] for k in ("provider_failure_reason_basis_counts","provider_failure_reason_basis_coverage")}
                    if "provider_failure_reason_basis_counts" in matrix else {})}

def cohort_summary(group):
    if group is None:return None
    return {k:group[k] for k in ("audited_devices","status_counts","read_reason_counts",
                                "provider_failure_reason_totals","channel_receipt_counts",
                                "property_receipt_counts","provider_failure_reason_attribution_counts")}|{
                                "read_failure_category_counts":group.get("read_failure_category_counts",{}),
                                **({k:group[k] for k in ("provider_failure_reason_basis_counts","provider_failure_reason_basis_coverage")}
                                    if "provider_failure_reason_basis_counts" in group else {})}

def timeout_field_summary(group,field):
    if group is None:return None
    d=group["properties"].get(field,{})
    sampled=d.get("field_diagnostic_sampled",0)
    return {"sampled_diagnostics":sampled,
            "timeout_receipts":d.get("field_provider_failure_reasons",{}).get(FAILED_TIMEOUT,0),
            "valid_receipts":sum(d.get("field_diagnostic_counts",{}).get(k,0) for k in VALID_RECEIPTS)}

def observed_timeout_class(before,after):
    # A zero count can be insufficient evidence, never proof of repair.
    if after and before:return "timeouts_observed_in_both_snapshots"
    if after:return "timeouts_observed_in_current_snapshot"
    if before:return "prior_timeout_not_observed_in_current_snapshot"
    return "no_timeout_receipts_reported"

def timeout_fields_delta(before,after):
    fields=set()
    for group in (before,after):
        if group is not None:
            fields.update(f for f,d in group["properties"].items() if d.get("field_provider_failure_reasons",{}).get(FAILED_TIMEOUT,0)>0)
    out={}
    for field in sorted(fields):
        a,b=timeout_field_summary(before,field),timeout_field_summary(after,field)
        a_count=a["timeout_receipts"] if a is not None else 0
        b_count=b["timeout_receipts"] if b is not None else 0
        out[field]={"previous":a,"current":b,
                    "classification":observed_timeout_class(a_count,b_count)}
    return out

def cohort_comparison(before,after):
    a,b=cohort_summary(before),cohort_summary(after)
    return {"previous":a,"current":b,
            "status_count_delta":None if a is None or b is None else count_delta(a["status_counts"],b["status_counts"]),
            "read_reason_count_delta":None if a is None or b is None else count_delta(a["read_reason_counts"],b["read_reason_counts"]),
            "whole_read_failure_count_delta":None if a is None or b is None else count_delta(a["read_failure_category_counts"],b["read_failure_category_counts"]),
            "provider_reason_count_delta":None if a is None or b is None else count_delta(a["provider_failure_reason_totals"],b["provider_failure_reason_totals"]),
            "cohort_size_changed":None if a is None or b is None else a["audited_devices"]!=b["audited_devices"],
            "timeout_classification":observed_timeout_class(
                 a["provider_failure_reason_totals"].get(FAILED_TIMEOUT,0) if a else 0,
                 b["provider_failure_reason_totals"].get(FAILED_TIMEOUT,0) if b else 0),
            "whole_read_timeout_classification":observed_timeout_class(
                 a["read_failure_category_counts"].get("provider_timeout",0) if a else 0,
                 b["read_failure_category_counts"].get("provider_timeout",0) if b else 0),
            "timeout_fields":timeout_fields_delta(before,after),
            # Counts are not instructions to rescan; the owner picks targets.
            "current_follow_up":None if b is None else {
                "directory_offline_rows":b["read_reason_counts"].get("directory_reported_offline",0),
                "unknown_rows":b["status_counts"]["unknown"],
                "unavailable_rows":b["status_counts"]["unavailable"],
                "query_failed_rows":b["status_counts"]["query_failed"],
                "whole_read_timeout_rows":b["read_failure_category_counts"].get("provider_timeout",0),
                "property_or_channel_timeout_receipts":b["provider_failure_reason_totals"].get(FAILED_TIMEOUT,0)
            }}

def private_bindings(config,matrix):
    # Exact matching is separately opt-in and uses no token/auth contents,
    # no directory calls, no account lookup and no persistent pseudonyms.
    require(config is not None and matrix["backend"]=="community_cloud")
    home=config.get("community_home_id")
    require(isinstance(home,str) and HOME.fullmatch(home))
    groups=public_groups(config)
    # Scoped or inconsistent configuration cannot substantiate owner-wide
    # enrollment correspondence. Partial pages of a consistent enrollment
    # are still permitted; only exact common sampled rows are compared.
    require(len(groups)==matrix["enrolled_total"])
    bindings={}
    seen_did=set()
    for d in config["devices"]:
        ident=d["id"];did=d.get("community_did");g=groups[ident]
        require(isinstance(did,str) and DID.fullmatch(did) and did not in seen_did
                and d.get("allowed_ops")==[])
        seen_did.add(did)
        # Incomplete/mismatched public model metadata is not strong enough
        # for a stable binding even if two opaque identifiers agree.
        bindings[ident]=(g,did,d["spec_type"]) if g[2] is not None and g[3] is not None else None
    return home,bindings

def sampled_rows(pages):
    # Called only after aggregate validated the page/row structure and unique
    # identifiers. Untrusted extra keys are never returned from the comparator.
    return {r["id"]:r for p in pages for r in p["devices"]}

def field_timeout_transition(previous,current):
    a=previous is not None and previous.get("provider_reason")==FAILED_TIMEOUT
    b=current is not None and current.get("provider_reason")==FAILED_TIMEOUT
    if a:
        if b:return "timeout_in_both_exact_fields"
        if current is None:return "prior_timeout_field_not_resampled"
        if current["status"] in VALID_RECEIPTS:return "timeout_then_valid_receipt"
        return "prior_timeout_then_nonvalid_field_diagnostic"
    if b:
        return "current_timeout_without_prior_field_evidence" if previous is None else "current_timeout_after_other_field_diagnostic"
    return None

def matched_counts():
    return {"matched_sampled_rows":0,"status_transitions":{},
            "reported_after_unknown_rows":0,"reported_after_unavailable_rows":0,
            "reported_after_explicit_directory_offline_rows":0,
            "whole_read_timeout_in_both_rows":0,"whole_read_timeout_then_reported_rows":0,
            "timeout_field_transitions":{}}

def increment(hist,k):
    hist[k]=hist.get(k,0)+1

def add_matched(result,a,b):
    result["matched_sampled_rows"]+=1
    previous,current=a["status"],b["status"]
    increment(result["status_transitions"],previous+"_to_"+current)
    if current=="reported":
        if previous=="unknown":result["reported_after_unknown_rows"]+=1
        if previous=="unavailable":result["reported_after_unavailable_rows"]+=1
        if a.get("read_reason")=="directory_reported_offline":result["reported_after_explicit_directory_offline_rows"]+=1
    if a.get("read_failure_category")=="provider_timeout":
        if b.get("read_failure_category")=="provider_timeout":result["whole_read_timeout_in_both_rows"]+=1
        if current=="reported":result["whole_read_timeout_then_reported_rows"]+=1
    fields_a,fields_b=a.get("field_diagnostics",{}),b.get("field_diagnostics",{})
    for f in sorted(set(fields_a)|set(fields_b)):
        transition=field_timeout_transition(fields_a.get(f),fields_b.get(f))
        if transition is not None:
            increment(result["timeout_field_transitions"].setdefault(f,{}),transition)

def canonical_matched_counts(counts):
    # Do not preserve even the ordering in which private IDs contributed to
    # histogram keys; order by the finite public classifications instead.
    return {**counts,"status_transitions":dict(sorted(counts["status_transitions"].items())),
            "timeout_field_transitions":{
                f:dict(sorted(values.items())) for f,values in sorted(counts["timeout_field_transitions"].items())}}

def exact_sampled_comparison(previous_pages,pages,previous_config,config,previous,current):
    require(previous_config is not None and config is not None)
    home_a,binding_a=private_bindings(previous_config,previous)
    home_b,binding_b=private_bindings(config,current)
    require(home_a==home_b)
    a,b=sampled_rows(previous_pages),sampled_rows(pages)
    common=set(a)&set(b)
    total=matched_counts();groups={}
    changed_or_unverifiable=0
    for ident in sorted(common):
        # Never join by device name, kind, numerical offsets, or model alone.
        left,right=binding_a.get(ident),binding_b.get(ident)
        if left is None or right is None or left!=right:
            changed_or_unverifiable+=1
            continue
        group=left[0]
        add_matched(total,a[ident],b[ident])
        add_matched(groups.setdefault(group,matched_counts()),a[ident],b[ident])
    require(total["matched_sampled_rows"]+changed_or_unverifiable==len(common))
    return {**canonical_matched_counts(total),
            "previous_only_sampled_rows":len(set(a)-set(b)),
            "current_only_sampled_rows":len(set(b)-set(a)),
            "common_id_changed_or_unverifiable_binding_rows":changed_or_unverifiable,
            "groups":[{**dict(zip(GROUP_KEYS,key)),**canonical_matched_counts(groups[key])} for key in sorted_keys(groups)],
            "identity_basis":"owner_attested_same_household_and_enrollment_exact_local_bindings_not_live_verified",
            "note":"Only exact common sampled row IDs with unchanged private DID and full configured specification "
                   "were joined locally. No identifier or persistent pseudonym is exported. "
                   "Status or receipt recovery is observed evidence, not proof of physical recovery or a fixed provider fault."}

def compare(previous_pages,pages,previous_config=None,config=None,*,match_same_enrollment=False):
    """Two independent local snapshots; comparison never reads a provider."""
    require((previous_config is None)==(config is None) and type(match_same_enrollment) is bool)
    require(not match_same_enrollment or config is not None)
    previous=aggregate(previous_pages,previous_config)
    current=aggregate(pages,config)
    require(previous["status"]==current["status"]=="aggregate_only")
    require(all(previous[k]==current[k] for k in ("backend","scope","simulation")))
    a={group_key(g):g for g in previous["groups"]}
    b={group_key(g):g for g in current["groups"]}
    report={"schema_version":1,"status":"comparison_only","backend":current["backend"],"scope":current["scope"],
            "simulation":current["simulation"],"previous":snapshot_summary(previous),"current":snapshot_summary(current),
            "gateway_version_changed":previous["gateway_version"]!=current["gateway_version"],
            "both_complete_for_enrolled_scope":previous["complete_for_enrolled_scope"] and current["complete_for_enrolled_scope"],
            "both_complete_for_matching_scope":previous["complete_for_matching_scope"] and current["complete_for_matching_scope"],
            "both_all_audited_status_reported":previous["all_audited_status_reported"] and current["all_audited_status_reported"],
            "status_count_delta":count_delta(previous["status_counts"],current["status_counts"]),
            "read_reason_count_delta":count_delta(previous["read_reason_counts"],current["read_reason_counts"]),
            "whole_read_failure_count_delta":count_delta(previous.get("read_failure_category_counts",{}),current.get("read_failure_category_counts",{})),
            "provider_reason_count_delta":count_delta(previous["provider_failure_reason_totals"],current["provider_failure_reason_totals"]),
            "cohorts":[{**dict(zip(GROUP_KEYS,key)),**cohort_comparison(a.get(key),b.get(key))}
                       for key in sorted_keys(set(a)|set(b))],
            "comparison_basis":"cohort_counts_only_no_same_device_correspondence",
            "exact_sampled_comparison":None,"physical_verification":False,"control_commands_sent":0,
            "note":"Raw observed count deltas have no denominator normalization or causal interpretation. "
                   "A missing cohort, incomplete scope, changed enrollment, missing field classification or gateway version change "
                   "can account for apparent improvement. Repeated cohort timeouts may concern different devices. "
                   "No new query, account access, appliance command, repair or App-parity claim."}
    if match_same_enrollment:
        report["exact_sampled_comparison"]=exact_sampled_comparison(previous_pages,pages,previous_config,config,previous,current)
        report["comparison_basis"]="cohort_counts_and_owner_attested_exact_local_sampled_matches"
    return report

# Owner-App comparison: a fixed checklist of UI FEATURES, never actual
# appliance values. Nothing here connects to an App/account/device/provider
# or invokes a write operation. Feature labels are review prompts, not
# declared capabilities of the manufacturer's model.
APP_DEVICE_STATES=("unreviewed","confirmed_same_device","not_found_in_app","identity_uncertain")
APP_FEATURE_STATES=("unreviewed","visible_in_app","not_seen_in_app")
APP_ONLY_KINDS=DOMAINS|{"unknown"}
APP_GROUP_KEYS=GROUP_KEYS+("app_feature_profile",)

def reading(field=None):
    return ("read",field,None)

def controlling(op=None):
    return ("control",None,op)

APP_PROFILES={
    "light":{"power_read":reading("power_state"),"brightness_read":reading("brightness_percent"),
             "color_temperature_read":reading("color_temperature_kelvin"),"power_control":controlling("power"),
             "brightness_control":controlling("brightness"),"color_temperature_control":controlling("color_temperature"),
             "color_effect_control":controlling()},
    "night-light":{"battery_read":reading("battery_level"),"ambient_light_read":reading("illumination_lux"),
                   "power_read":reading("power_state"),"power_control":controlling("power")},
    "fan":{"power_read":reading("power_state"),"fan_speed_read":reading(),"power_control":controlling("power"),
           "fan_speed_percentage_control":controlling("percentage"),"oscillation_control":controlling(),"mode_control":controlling()},
    "air-purifier":{"power_read":reading("power_state"),"pm25_read":reading("pm25"),"pm10_read":reading(),
                    "humidity_read":reading("humidity"),"filter_life_read":reading("filter_life_percent"),"fan_speed_read":reading("purifier_fan_level_code"),
                    "power_control":controlling("power"),"fan_speed_percentage_control":controlling("percentage"),
                    "purifier_mode_control":controlling(),"filter_reset_control":controlling()},
    "climate":{"power_read":reading("power_state"),"room_temperature_read":reading("temperature"),
               "target_temperature_read":reading("target_temperature"),"humidity_read":reading("humidity"),
               "hvac_mode_read":reading(),"fan_speed_read":reading(),"power_control":controlling(),
               "cooling_temperature_control":controlling("cool_temperature"),"hvac_mode_control":controlling(),
               "fan_speed_control":controlling(),"swing_control":controlling()},
    "cover":{"position_read":reading("position_percent"),"movement_status_read":reading(),
             "open_control":controlling(),"close_control":controlling(),"stop_control":controlling(),
             "position_control":controlling()},
    "vacuum":{"battery_read":reading("battery_level"),"cleaning_status_read":reading(),
              "cleaning_mode_read":reading(),"map_display":reading(),"consumables_read":reading(),
              "start_cleaning_control":controlling("vacuum_start"),"pause_cleaning_control":controlling("vacuum_pause"),
              "dock_control":controlling("vacuum_dock"),"mode_control":controlling()},
    "sensor":{"temperature_read":reading("temperature"),"humidity_read":reading("humidity"),
              "battery_read":reading("battery_level"),"pm25_read":reading("pm25"),"pm10_read":reading()},
    "binary_sensor":{"battery_read":reading("battery_level"),"contact_status_read":reading("contact_state_code"),
                     "occupancy_status_read":reading("occupancy_state_code"),"motion_status_read":reading("motion_state_code")},
    "switch":{"power_read":reading("power_state"),"multiple_channel_states_read":reading("@switch_channels"),
              "power_control":controlling(),"multiple_channel_controls":controlling()},
    "humidifier":{"power_read":reading("power_state"),"humidity_read":reading("humidity"),
                  "target_humidity_read":reading(),"power_control":controlling(),"target_humidity_control":controlling()},
    "media_player":{"power_read":reading("power_state"),"volume_read":reading("volume_percent"),
                    "playback_status_read":reading("playing_state_code"),"mute_read":reading("muted"),
                    "power_control":controlling(),"playback_control":controlling(),"volume_control":controlling()},
}
for _category,_rules in APPLIANCE_RULES.items():
    APP_PROFILES[_category]={rule[2]+"_read":reading(rule[2]) for rule in _rules.values()}
    APP_PROFILES[_category]["device_specific_controls"]=controlling()

def app_profile(kind,category):
    if category in APP_PROFILES:return category
    if kind=="air_purifier":return "air-purifier"
    if kind not in APP_PROFILES:
        raise AppChecklistError("app_profile_unsupported")
    return kind

def app_owner_context(pages,config):
    """Validate the selected read-only audit and owner's exact local roster.
    Never instantiate a Gateway (which might read credentials or network).
    """
    if not isinstance(config,dict) or type(config.get("allow_writes")) is not bool:
        raise AppChecklistError("app_owner_config_invalid")
    backend=config.get("backend")
    if not isinstance(backend,str) or backend not in BACKENDS:
        raise AppChecklistError("app_owner_config_invalid")
    devices=config.get("devices")
    if not isinstance(devices,list) or len(devices)>MAX_ROWS or any(not isinstance(d,dict) for d in devices):
        raise AppChecklistError("app_owner_config_invalid")
    for device in devices:
        kind=device.get("kind")
        if not isinstance(kind,str) or kind not in DOMAINS:
            raise AppChecklistError("app_enrollment_kind_unsupported")
        if backend=="community_cloud":
            category=device.get("category")
            if not isinstance(category,str) or CATEGORIES.get(category)!=kind:
                raise AppChecklistError("app_enrollment_category_kind_mismatch")
    try:
        matrix=aggregate(pages,config if backend=="community_cloud" else None)
    except (ValueError,TypeError,KeyError,AttributeError):
        raise AppChecklistError("app_audit_or_enrollment_invalid") from None
    if matrix["status"]!="aggregate_only" or matrix["backend"]!=backend:
        raise AppChecklistError("app_audit_scope_mismatch")
    if len(devices)!=matrix["enrolled_total"] or matrix["matching_total"]!=matrix["enrolled_total"]:
        raise AppChecklistError("app_audit_scope_mismatch")
    try:
        return app_owner_roster(pages,config,matrix)
    except AppChecklistError:
        raise
    except (ValueError,TypeError,KeyError,AttributeError):
        raise AppChecklistError("app_enrollment_binding_invalid") from None

def app_owner_roster(pages,config,matrix):
    backend=matrix["backend"]
    if backend=="community_cloud":
        # Same checks as the opt-in exact local snapshot matching. Validate
        # unique DIDs and the selected home; no private fields reach results.
        private_bindings(config,matrix)
        grouped=public_groups(config)
    elif backend=="mijia_cloud":
        require(config["allow_writes"] is False)
        grouped={}
    else:
        grouped={}
    rows=sampled_rows(pages)
    roster={}
    targets=set()
    for d in config["devices"]:
        require(isinstance(d,dict))
        ident,kind=d.get("id"),d.get("kind")
        require(isinstance(ident,str) and ID_RE.fullmatch(ident) and ident not in roster
                and isinstance(kind,str) and kind in DOMAINS)
        ops=valid_operation_list(d.get("allowed_ops",[]),kind)
        if backend in {"community_cloud","mijia_cloud"}:
            require(not ops)
        if backend=="miot_lan" and "miot_read_properties" in d:
            require(not ops)
        target=d.get("community_did") if backend=="community_cloud" else d.get("cloud_did") if backend=="mijia_cloud" else d.get("entity_id") if backend=="ha" else d.get("ip") if backend=="miot_lan" else ident
        require(isinstance(target,str) and 1<=len(target)<=120 and target not in targets)
        if backend=="ha":require(re.fullmatch(kind+r"\.[a-z0-9_]+",target))
        if backend in {"community_cloud","mijia_cloud"}:require(DID.fullmatch(target))
        targets.add(target)
        group=grouped.get(ident,(kind,None,None,None))
        if ident in rows:require(rows[ident]["kind"]==kind)
        profile=app_profile(kind,group[1])
        # Keep only explicitly selected enrollment identity metadata. Do not
        # touch token files/paths, credentials, names, addresses from readings,
        # or serialise arbitrary private config or provider state.
        identity_metadata={"backend":backend,"target":target,"kind":kind,
                           "group":group+(profile,),"allowed_ops":sorted(ops),
                           "owner_config_global_writes_enabled":config["allow_writes"],
                           "extended_read_only":backend=="miot_lan" and "miot_read_properties" in d}
        if backend=="community_cloud":identity_metadata["selected_home"]=config["community_home_id"]
        for key in ("model","spec_type","spec_urn","ha_device_id"):
            value=d.get(key)
            require(value is None or isinstance(value,str) and 1<=len(value)<=512)
            identity_metadata[key]=value
        if backend=="ha" and identity_metadata["ha_device_id"] is not None:
            require(re.fullmatch("[a-fA-F0-9]{32}",identity_metadata["ha_device_id"]))
        roster[ident]={"group":group+(profile,),"features":APP_PROFILES[profile],"allowed_ops":ops,
                       "extended_read_only":identity_metadata["extended_read_only"],
                       "identity_metadata":identity_metadata}
    require(set(rows)<=set(roster))
    return matrix,roster,rows

def app_binding_receipt(salt,ident,item):
    # Salt is fresh for each worksheet; this is a stale-enrollment consistency
    # check in a PRIVATE file, not an authentication mechanism or shareable
    # pseudonym. No secret/credential is read, and no digest is published.
    data=json.dumps([salt,ident,item["identity_metadata"]],sort_keys=True,
                    ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()

def app_profile_counts(roster):
    """Static prompts for every enrolled row; not hardware capability claims."""
    return dict(sorted(Counter(item["group"][-1] for item in roster.values()).items()))

def app_worksheet(matrix,roster,*,binding_salt=None):
    # The worksheet remains on the owner's local private disk: IDs are
    # limited to the local enrollment keys, never upstream DIDs or names.
    salt=binding_salt if binding_salt is not None else secrets.token_hex(16)
    require(isinstance(salt,str) and re.fullmatch("[0-9a-f]{32}",salt))
    records=[]
    for ident in sorted(roster):
        item=roster[ident]
        records.append({"id":ident,**dict(zip(APP_GROUP_KEYS,item["group"])),
                        "local_binding_receipt":app_binding_receipt(salt,ident,item),
                        "app_device_status":"unreviewed",
                        "features":{f:"unreviewed" for f in sorted(item["features"])}})
    return {"schema_version":1,"record_type":"owner_mi_home_app_checklist",
            "backend":matrix["backend"],"scope":matrix["scope"],"simulation":matrix["simulation"],
            "binding_salt":salt,"owner_attested_same_household_and_enrollment":False,
            "app_inventory_review_complete":False,"app_only_kind_counts":{},"devices":records}

def validate_app_worksheet(worksheet,matrix,roster):
    require(isinstance(worksheet,dict) and isinstance(worksheet.get("binding_salt"),str)
            and re.fullmatch("[0-9a-f]{32}",worksheet["binding_salt"]))
    expected=app_worksheet(matrix,roster,binding_salt=worksheet["binding_salt"])
    require(set(worksheet)==set(expected))
    for k in ("schema_version","record_type","backend","scope","simulation"):
        require(type(worksheet[k]) is type(expected[k]) and worksheet[k]==expected[k])
    attested=worksheet["owner_attested_same_household_and_enrollment"]
    complete=worksheet["app_inventory_review_complete"]
    require(type(attested) is bool and type(complete) is bool)
    app_only=worksheet["app_only_kind_counts"]
    require(isinstance(app_only,dict) and all(k in APP_ONLY_KINDS and integer(v,1,MAX_ROWS) for k,v in app_only.items())
            and sum(app_only.values())<=MAX_ROWS)
    require(attested or not complete and not app_only)
    rows=worksheet["devices"]
    require(isinstance(rows,list) and len(rows)==len(roster))
    identities={row["id"]:row for row in expected["devices"]}
    reviewed={}
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get("id"),str)
                and row["id"] in identities and row["id"] not in reviewed)
        blank=identities[row["id"]]
        require(set(row)==set(blank))
        for k in APP_GROUP_KEYS:
            require(type(row[k]) is type(blank[k]) and row[k]==blank[k])
        receipt=row["local_binding_receipt"]
        require(isinstance(receipt,str) and re.fullmatch("[0-9a-f]{64}",receipt)
                and hmac.compare_digest(receipt,blank["local_binding_receipt"]))
        device_status=row["app_device_status"]
        features=row["features"]
        require(isinstance(device_status,str) and device_status in APP_DEVICE_STATES)
        require(isinstance(features,dict) and set(features)==set(blank["features"])
                and all(isinstance(v,str) and v in APP_FEATURE_STATES for v in features.values()))
        require(attested or device_status=="unreviewed")
        # No App feature assertion on an unreviewed, missing, or ambiguously
        # matched row. "Visible" is only owner-reported UI existence, no tap.
        require(device_status=="confirmed_same_device" or all(v=="unreviewed" for v in features.values()))
        if complete:require(device_status in {"confirmed_same_device","not_found_in_app"})
        reviewed[row["id"]]=row
    return reviewed

def app_read_evidence(backend,kind,category,row,field):
    if backend!="community_cloud":
        # Current non-community audit omits property-level observations and
        # receipts; detected operation is not a state readback.
        return "property_detail_not_audited_for_backend"
    if field is None:return "read_not_implemented_in_current_community_gateway"
    possible=candidate_names(kind,category)
    if category=="night-light":
        # The provider also permits ordinary light properties if declared.
        possible=possible|candidate_names("light",None)
    # The exact multi-channel mapping in the community backend is reserved
    # for switch-category devices (not outlets, even though they share a kind).
    channel=field=="@switch_channels" and kind=="switch" and category=="switch"
    mapped=channel or field in possible
    if row is None:return "property_not_sampled" if mapped else "read_not_implemented_in_current_community_gateway"
    obs=observations(row)
    fields=row.get("field_diagnostics",{})
    channel_fields={f:d for f,d in fields.items() if f.startswith("switch_channel:")}
    observed_channel_fields={f for f in (obs[1] if obs is not None else ()) if f.startswith("switch_channel:")}
    if field=="power_state" and kind=="switch" and (channel_fields or observed_channel_fields):
        # Multi-channel measurement never implies a whole-device power state,
        # regardless of whether every observed channel agrees.
        return "device_wide_power_not_established_by_channel_receipts"
    if field=="@switch_channels" and not channel:
        return "read_not_implemented_in_current_community_gateway"
    if obs is not None:
        found,_,partial=obs
        if channel:
            # Require at least two distinct exact tuple labels and matching
            # receipts before the App comparison credits multichannel evidence.
            if observed_channel_fields:
                if len(observed_channel_fields)<2:return "multiple_channel_mapping_not_established"
                valid={f for f in (found|partial) if f in observed_channel_fields}
                if valid:
                    if (set(channel_fields)!=observed_channel_fields or
                        any(channel_fields[f]["status"]!="valid_channel_value" for f in valid)):
                        return "channel_observation_without_complete_receipts"
                    if len(valid)==len(observed_channel_fields) and row["status"]=="reported":
                        return "typed_observation_reported"
                    return "partial_typed_observation"
        elif field in found:
            if field=="purifier_fan_level_code":
                # Same v1 App feature key, but a verified raw enum is not
                # percentage, RPM, human-readable mode or physical parity.
                return ("raw_level_code_reported_not_percentage"
                        if fields.get(field,{}).get("status")=="valid_property_value"
                        else "raw_level_observation_without_exact_receipt")
            return "typed_observation_reported"
        elif field in partial:return "partial_typed_observation"
    if not mapped:return "read_not_implemented_in_current_community_gateway"
    if row["status"]=="unavailable":return "gateway_unavailable"
    if row["status"]=="query_failed":return "gateway_query_failed"
    if channel:
        if len(channel_fields)<2:
            return "multiple_channel_mapping_not_established"
        diagnostics=list(channel_fields.values())
    else:
        aliases={k for k,v in METRICS.items() if v==field}|{k for k,v in ENUM_FIELDS.items() if v==field}
        if field=="power_state":aliases.add("on")
        if field=="muted":aliases.add("mute")
        keys={field}|{"property:"+key for key in aliases}
        diagnostics=[v for f,v in fields.items() if f in keys]
    if diagnostics:
        outcomes={d["status"] for d in diagnostics}
        if len(outcomes&VALID_RECEIPTS) and len(outcomes-VALID_RECEIPTS):
            return "mixed_field_receipts"
        if outcomes&VALID_RECEIPTS:return "valid_receipt_without_typed_observation"
        if outcomes&PROVIDER_ERROR_FIELDS:return "provider_field_read_error"
        if any(d.get("detail")=="public_readable_property_not_declared" for d in diagnostics):
            return "property_not_declared_in_checked_public_spec"
        if outcomes&{"missing_or_ambiguous_property","unverified_numeric_metadata","unverified_enum_metadata","unverified_appliance_metadata"}:
            return "metadata_excluded_or_ambiguous"
        return "nonvalid_field_receipt"
    if row["status"]=="unknown":return "gateway_unknown"
    return "property_not_reported_in_sample" if obs is not None else "property_not_sampled"

def app_control_evidence(backend,kind,item,row,op,writes_enabled):
    if op is None or op not in OPS.get(kind,()):
        return "control_not_implemented","operation_not_implemented"
    if backend in {"community_cloud","mijia_cloud"}:
        return "backend_strictly_read_only","backend_read_only_no_permission"
    if backend=="miot_lan" and (kind not in {"light","fan"} or item["extended_read_only"]):
        return "control_not_implemented_for_backend_mapping","backend_mapping_read_only"
    permission=("configured_allowlisted_global_writes_enabled_unverified" if writes_enabled else
                "configured_allowlisted_global_writes_disabled") if op in item["allowed_ops"] else "not_allowlisted_in_owner_config"
    if row is None:return "operation_not_sampled",permission
    if row["status"]=="unavailable":return "gateway_unavailable",permission
    if row["status"]=="query_failed":return "gateway_query_failed",permission
    if row["status"]=="unknown":return "gateway_unknown",permission
    if op in row["detected_operations"]:return "operation_detected_in_sample",permission
    return "operation_not_detected_in_sample",permission

def new_app_group():
    return {"enrolled_devices":0,"audited_devices":0,"gateway_device_status_counts":Counter(),
            "owner_app_device_status_counts":Counter(),"device_status_cross_counts":defaultdict(Counter),
            "features":{}}

def add_app_group(group,backend,item,row,review,writes_enabled):
    group["enrolled_devices"]+=1
    if row is not None:group["audited_devices"]+=1
    gw_status=row["status"] if row is not None else "not_sampled"
    app_status=review["app_device_status"]
    group["gateway_device_status_counts"][gw_status]+=1
    group["owner_app_device_status_counts"][app_status]+=1
    group["device_status_cross_counts"][app_status][gw_status]+=1
    kind,category=item["group"][:2]
    for feature,(mode,field,op) in item["features"].items():
        owner_status=review["features"][feature]
        if mode=="read":
            evidence=app_read_evidence(backend,kind,category,row,field)
            permission="not_applicable_read"
        else:
            evidence,permission=app_control_evidence(backend,kind,item,row,op,writes_enabled)
        f=group["features"].setdefault(feature,{"feature_kind":mode,"owner_app_visibility_counts":Counter(),
                 "gateway_evidence_counts":Counter(),"owner_config_permission_counts":Counter(),
                 "app_visibility_gateway_cross_counts":defaultdict(Counter)})
        require(f["feature_kind"]==mode)
        f["owner_app_visibility_counts"][owner_status]+=1
        f["gateway_evidence_counts"][evidence]+=1
        f["owner_config_permission_counts"][permission]+=1
        f["app_visibility_gateway_cross_counts"][owner_status][evidence]+=1

def canonical_app_group(group):
    """Only aggregate counters; never retain an ID-derived order."""
    result={k:group[k] for k in ("enrolled_devices","audited_devices")}
    for k in ("gateway_device_status_counts","owner_app_device_status_counts"):
        require(sum(group[k].values())==group["enrolled_devices"])
        result[k]=dict(sorted(group[k].items()))
    result["device_status_cross_counts"]={k:dict(sorted(v.items())) for k,v in sorted(group["device_status_cross_counts"].items())}
    result["features"]={}
    for name,f in sorted(group["features"].items()):
        n=sum(f["owner_app_visibility_counts"].values())
        require(sum(f["gateway_evidence_counts"].values())==n==sum(f["owner_config_permission_counts"].values()))
        result["features"][name]={"feature_kind":f["feature_kind"],"applicable_enrolled_rows":n,
                                   "current_read_token_verified_control_rows":0,"physically_verified_rows":0}
        for k in ("owner_app_visibility_counts","gateway_evidence_counts","owner_config_permission_counts"):
            result["features"][name][k]=dict(sorted(f[k].items()))
        result["features"][name]["app_visibility_gateway_cross_counts"]={
            k:dict(sorted(v.items())) for k,v in sorted(f["app_visibility_gateway_cross_counts"].items())}
    return result

def app_parity(pages,config,worksheet):
    matrix,roster,rows=app_owner_context(pages,config)
    try:
        reviewed=validate_app_worksheet(worksheet,matrix,roster)
    except (ValueError,TypeError,KeyError,AttributeError):
        raise AppChecklistError("app_worksheet_stale_or_invalid") from None
    groups={}
    total=new_app_group()
    for ident,item in roster.items():
        group=groups.setdefault(item["group"],new_app_group())
        for target in (total,group):
            add_app_group(target,matrix["backend"],item,rows.get(ident),reviewed[ident],config["allow_writes"])
    result=canonical_app_group(total)
    complete=worksheet["app_inventory_review_complete"]
    owner_devices=result["owner_app_device_status_counts"]
    confirmed=owner_devices.get("confirmed_same_device",0)
    return {"schema_version":1,"status":"owner_app_reconciliation_only","backend":matrix["backend"],
            "scope":matrix["scope"],"simulation":matrix["simulation"],"gateway_version":matrix["gateway_version"],
            "owner_attested_same_household_and_enrollment":worksheet["owner_attested_same_household_and_enrollment"],
            "app_inventory_review_complete":complete,
            "owner_reported_app_inventory_total":confirmed+sum(worksheet["app_only_kind_counts"].values()) if complete else None,
            "owner_reported_app_only_kind_counts":dict(sorted(worksheet["app_only_kind_counts"].items())),
            "owner_app_confirmed_rows":confirmed,
            **({"purifier_enum_recheck_counts":matrix["purifier_enum_recheck_counts"]} if "purifier_enum_recheck_counts" in matrix else {}),
            "app_feature_profile_counts":app_profile_counts(roster),
            "audit_complete_for_enrolled_scope":matrix["complete_for_enrolled_scope"],
            "owner_config_global_writes_enabled":config["allow_writes"],
            "owner_app_all_confirmed_features_reviewed":bool(confirmed) and all(
                v!="unreviewed" for r in reviewed.values() if r["app_device_status"]=="confirmed_same_device" for v in r["features"].values()),
            **result,"groups":[{**dict(zip(APP_GROUP_KEYS,key)),**canonical_app_group(groups[key])} for key in sorted_keys(groups)],
            "physical_verification":False,"control_commands_sent":0,
            "owner_app_evidence_only":True,"app_account_accessed":False,
            "note":"Owner-reported Mi Home App visibility only; no value, button press, actual feature execution or "
                   "physical verification. Exact IDs were used locally to reconcile the selected enrollment roster and "
                   "sampled audit; the owner attests App identity. Missing/incomplete App inventory is not a deficiency. "
                   "A visible App feature does not establish device capability, mapping, authorization, permission or control. "
                   "Unsupported labels describe the current gateway path, not manufacturer hardware. "
                   "Owner config grant evidence is not effective control access; audit used read-only token. No provider query."}

def create_app_worksheet(path,pages,config):
    matrix,roster,_=app_owner_context(pages,config)
    path=Path(path)
    require(path.is_absolute() and path.parent.resolve(strict=True)==path.parent
            and not str(path).startswith("\\") and not path.exists() and not path.is_symlink())
    verify_private(path.parent,directory=True)
    # Exclusive create; never replace/chmod an existing user file.
    worksheet=app_worksheet(matrix,roster)
    payload=json.dumps(worksheet,ensure_ascii=False,indent=2,allow_nan=False)
    require(len(payload.encode("utf-8"))<=MAX_FILE)
    write_private_new(path,payload)
    verify_private(path)
    return {"schema_version":1,"status":"private_app_checklist_created",
            "enrolled_rows":len(roster),"template_contains_private_local_ids":True,
            "app_feature_profile_counts":app_profile_counts(roster),
            "physical_verification":False,"control_commands_sent":0,
            "note":"Blank local worksheet only; review App without pressing controls. "
                   "Keep it private. No identifier, path, value or account evidence exported."}

# Private worklist: the same validated audit and optional existing v1 App
# worksheet, no credentials, provider, network, or action execution.
REVIEW_ORDER = (
    "check_gateway_environment", "review_owner_authorization",
    "review_gateway_or_provider_connection", "check_directory_offline",
    "review_provider_timeout", "review_provider_error",
    "review_public_spec_or_alias", "review_missing_or_invalid_receipt",
    "review_unclassified_or_legacy_evidence", "collect_typed_sample_when_authorized",
    "not_sampled", "reported_without_counted_issue",
)

def review_member(row):
    if row is None:
        return "not_sampled"
    # aggregate/app_owner_context already validated all row counts and the
    # finite field classification. Use the SAME decision rule as the matrix.
    diag={k:v for k,v in row.get("read_diagnostic_counts",{}).items()
          if k in DIAGNOSTIC_COUNTS and integer(v,0,10)}
    return coverage_action((row["status"],None,None,observations(row),diag,
                            row.get("provider_failure_reasons",{}),
                            row.get("field_diagnostics",{}),row.get("read_reason"),
                            row.get("read_failure_category")))

def review_worklist(pages,config,worksheet=None):
    matrix,roster,rows=app_owner_context(pages,config)
    require(matrix["backend"]=="community_cloud")
    if worksheet is not None:
        try:
            reviewed=validate_app_worksheet(worksheet,matrix,roster)
        except (ValueError,TypeError,KeyError,AttributeError):
            raise AppChecklistError("app_worksheet_stale_or_invalid") from None
    else:
        reviewed={}
    tasks=[]
    counts=Counter()
    app_states=Counter()
    app_progress=Counter()
    confirmed_features=Counter()
    read_evidence=Counter()
    control_evidence=Counter()
    for ident,item in roster.items():
        row=rows.get(ident)
        action=review_member(row)
        counts[action]+=1
        review=reviewed.get(ident)
        state=review["app_device_status"] if review is not None else "worksheet_not_supplied"
        app_states[state]+=1
        # Progress counts device rows, not features; count feature visibility
        # only after the owner confirms the same device.
        progress=state
        if state=="confirmed_same_device":
            pending=any(v=="unreviewed" for v in review["features"].values())
            progress="confirmed_features_pending" if pending else "confirmed_features_reviewed"
            confirmed_features.update(review["features"].values())
        app_progress[progress]+=1
        exact=purifier_enum_exact_spec({"kind":item["group"][0],"category":item["group"][1],
                    "model":item["identity_metadata"]["model"],"spec_type":item["identity_metadata"]["spec_type"]})
        entry={"id":ident,"kind":item["group"][0],"category":item["group"][1],
               "model":item["group"][2],"spec_version":item["group"][3],
               "app_feature_profile":item["group"][4],
               "audit_status":row["status"] if row is not None else "not_sampled",
               "next_check":action,"app_device_review":state,"app_review_progress":progress,
               "purifier_enum_recheck":purifier_enum_rechecks(row,exact),
               "field_issues":{},"unreviewed_app_features":[],
               "app_visible_read_evidence":{},"app_visible_control_evidence":{}}
        if row is not None:
            for f,d in sorted(row.get("field_diagnostics",{}).items()):
                if d["status"] in VALID_RECEIPTS:
                    continue
                # Only enumerations validated by checked_field_diagnostics;
                # deliberately no values or raw provider error text.
                entry["field_issues"][f]={k:d[k] for k in
                    ("status","detail","provider_reason","provider_reason_basis") if k in d}
            if row.get("read_failure_category") is not None:
                entry["read_failure_category"]=row["read_failure_category"]
            if row.get("read_reason") is not None:
                entry["read_reason"]=row["read_reason"]
            if row.get("provider_failure_reasons"):
                entry["provider_failure_reason_counts"]=dict(sorted(row["provider_failure_reasons"].items()))
        if state=="confirmed_same_device":
            for feature,(mode,field,op) in sorted(item["features"].items()):
                app_state=review["features"][feature]
                if app_state=="unreviewed":
                    entry["unreviewed_app_features"].append(feature)
                elif app_state=="visible_in_app":
                    if mode=="read":
                        evidence=app_read_evidence(matrix["backend"],item["group"][0],item["group"][1],row,field)
                        entry["app_visible_read_evidence"][feature]=evidence
                        read_evidence[evidence]+=1
                    else:
                        evidence,_=app_control_evidence(matrix["backend"],item["group"][0],item,row,op,False)
                        entry["app_visible_control_evidence"][feature]=evidence
                        control_evidence[evidence]+=1
        tasks.append(entry)
    tasks.sort(key=lambda e:(REVIEW_ORDER.index(e["next_check"]),e["id"]))
    require(sum(counts.values())==len(roster)==sum(app_states.values())==sum(app_progress.values()))
    require(Counter(v for t in tasks for v in t["purifier_enum_recheck"].values()) ==
            Counter(matrix["purifier_enum_recheck_counts"]))
    require(counts["not_sampled"]==matrix["enrolled_total"]-matrix["audited_devices"])
    require(all(counts[k]==matrix["coverage_review"]["prioritized_row_counts"][k]
                for k in COVERAGE_ACTIONS))
    summary={"schema_version":1,"status":"private_device_review_worklist_created",
             "enrolled_rows":len(roster),"audited_rows":matrix["audited_devices"],
             "audit_complete_for_enrolled_scope":matrix["complete_for_enrolled_scope"],
             "next_check_counts":{k:counts[k] for k in REVIEW_ORDER},
             "owner_app_device_review_counts":dict(sorted(app_states.items())),
             "owner_app_review_progress_counts":dict(sorted(app_progress.items())),
             "owner_app_confirmed_feature_counts":{k:confirmed_features[k] for k in APP_FEATURE_STATES},
             "purifier_enum_recheck_counts":matrix["purifier_enum_recheck_counts"],
             "owner_app_worksheet_supplied":worksheet is not None,
             "owner_app_inventory_review_complete":bool(worksheet and worksheet["app_inventory_review_complete"]),
             "app_visible_read_evidence_counts":dict(sorted(read_evidence.items())),
             "app_visible_control_evidence_counts":dict(sorted(control_evidence.items())),
             "network_calls":0,"control_commands_sent":0,"physical_verification":False,
             "note":"Offline advisory worklist only. Counts describe captured audit and owner-reported App visibility, not failure root cause or live capability. No automatic retry, control, or configuration edit."}
    private={**summary,"record_type":"owner_private_device_review_worklist",
             "devices":tasks,"template_contains_private_local_ids":True}
    return summary,private

def create_review_worklist(path,pages,config,worksheet=None):
    # Exclusive guarded local output; do not overwrite worksheets, configs,
    # or existing audit pages, and never print this private file's contents.
    path=Path(path)
    require(path.is_absolute() and path.parent.resolve(strict=True)==path.parent
            and not str(path).startswith(chr(92)) and not path.exists() and not path.is_symlink())
    verify_private(path.parent,directory=True)
    summary,private=review_worklist(pages,config,worksheet)
    payload=json.dumps(private,ensure_ascii=False,indent=2,allow_nan=False)
    require(len(payload.encode("utf-8"))<=MAX_FILE)
    write_private_new(path,payload)
    verify_private(path)
    return summary

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit", action="append",type=Path,required=True,
                   help="Repeat for private absolute JSON audit page paths (one household/sweep)")
    p.add_argument("--community-config",type=Path,help="Optional explicitly selected owner-private community config; public model labels only")
    p.add_argument("--coverage",type=Path,help="Optional separate private provider coverage snapshot")
    p.add_argument("--previous-audit",action="append",type=Path,
                   help="Compare with a separate earlier private audit sweep; repeat for all previous pages")
    p.add_argument("--previous-community-config",type=Path,
                   help="Earlier sweep's separately selected private config (required if comparison has current config)")
    p.add_argument("--match-same-enrollment",action="store_true",
                   help="Owner attests same home and enrollment identity; compare exact unchanged local bindings without exporting identifiers")
    p.add_argument("--app-owner-config",type=Path,help="Private selected owner enrollment config for App reconciliation")
    app=p.add_mutually_exclusive_group()
    app.add_argument("--new-app-checklist",type=Path,help="Create a blank worksheet in a new owner-private local file")
    app.add_argument("--app-checklist",type=Path,help="Compare completed owner-private App worksheet with audit; aggregate output only")
    app.add_argument("--new-review-worklist",type=Path,help="Create a prioritized, private offline device review worklist in a NEW file")
    p.add_argument("--review-app-checklist",type=Path,help="Optional existing v1 private App worksheet for the new review worklist")
    args = p.parse_args()
    try:
        require(1 <= len(args.audit) <= MAX_PAGES)
        app_mode=any(f is not None for f in (args.new_app_checklist,args.app_checklist,args.new_review_worklist))
        require(args.review_app_checklist is None or args.new_review_worklist is not None)
        require(app_mode==(args.app_owner_config is not None))
        if app_mode:
            require(not args.previous_audit and args.previous_community_config is None and not args.match_same_enrollment
                    and args.coverage is None and args.community_config is None)
        if args.previous_audit:
            require(1<=len(args.previous_audit)<=MAX_PAGES and args.coverage is None
                    and (args.previous_community_config is None)==(args.community_config is None)
                    and (not args.match_same_enrollment or args.community_config is not None))
            require(not ({f.resolve(strict=True) for f in args.audit}&{f.resolve(strict=True) for f in args.previous_audit}))
        else:
            require(args.previous_community_config is None and not args.match_same_enrollment)
        paths = args.audit + (args.previous_audit or []) + [
            f for f in (args.community_config,args.previous_community_config,args.coverage,args.app_owner_config,args.app_checklist,args.review_app_checklist) if f is not None]
        require(sum(f.stat().st_size for f in paths) <= MAX_INPUT_BYTES)
        pages=[read_private_json(f) for f in args.audit]
        config=read_private_json(args.community_config) if args.community_config else None
        if app_mode:
            owner=read_private_json(args.app_owner_config)
            if args.new_review_worklist:
                review=read_private_json(args.review_app_checklist) if args.review_app_checklist else None
                report=create_review_worklist(args.new_review_worklist,pages,owner,review)
                ok=True
            elif args.new_app_checklist:
                report=create_app_worksheet(args.new_app_checklist,pages,owner)
                ok=True
            else:
                report=app_parity(pages,owner,read_private_json(args.app_checklist))
                ok=report["app_inventory_review_complete"] and report["audit_complete_for_enrolled_scope"] and report["owner_app_all_confirmed_features_reviewed"]
        elif args.previous_audit:
            report=compare([read_private_json(f) for f in args.previous_audit],pages,
                           read_private_json(args.previous_community_config) if args.previous_community_config else None,
                           config,match_same_enrollment=args.match_same_enrollment)
            ok=report["both_complete_for_matching_scope"] and report["both_all_audited_status_reported"]
        else:
            report=aggregate(pages,config,read_private_json(args.coverage) if args.coverage else None)
            ok=report["complete_for_matching_scope"] and report["all_audited_status_reported"]
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        return 0 if ok else 1
    except AppChecklistError as exc:
        print("Capability matrix refused: "+exc.category+". Use consistent, private owner-local audit/enrollment/worksheet files.",file=sys.stderr)
        return 2
    except (OSError,UnicodeError,ValueError,TypeError,KeyError,AttributeError,OverflowError,PrivateFileError):
        print("Capability matrix refused: use consistent, private owner-local audit and optional community evidence files.",file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
