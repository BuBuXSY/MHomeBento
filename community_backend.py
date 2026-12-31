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
import time
import unicodedata
from pathlib import Path

from private_files import verify_private
from cloud_bridge import (DID, MODEL, CATEGORIES as LEGACY_CATEGORIES, BridgeError,
                          check_gateway_mcp_runtime, bridge_failure_category)

PROVIDER_VERSION = "5.0.0"

def check_community_mcp_runtime():
    """Local-only preflight for the community gateway; not a provider probe."""
    check_gateway_mcp_runtime()

SPEC = re.compile(r"^urn:miot-spec-v2:device:([a-z0-9-]+):[A-Za-z0-9_.:-]{1,200}$")
HOME = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
# New categories are independent-community read-only candidates, not legacy
# or HA control grants. A supported directory row may still be event-only.
CATEGORIES = {**LEGACY_CATEGORIES, "switch":"switch", "outlet":"switch",
              "night-light":"light", "occupancy-sensor":"binary_sensor",
              "magnet-sensor":"binary_sensor", "motion-sensor":"binary_sensor",
              "television":"media_player",
              "airer":"sensor", "pet-drinking-fountain":"sensor", "water-dispenser":"sensor", "gateway":"sensor"}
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
    "media_player": ("on", "volume", "playing-state", "mute"),
    "switch": ("on",),
    "binary_sensor": ("battery-level", "contact-state", "occupancy-status", "occupancy-state", "motion-state"),
}
METRICS = {
    "temperature": "temperature", "relative-humidity": "humidity",
    "battery-level": "battery_level", "pm2.5-density": "pm25",
    "brightness":"brightness_percent", "current-position":"position_percent",
    "illumination":"illumination_lux", "target-temperature":"target_temperature", "color-temperature":"color_temperature_kelvin", "volume":"volume_percent",
}
# Public-spec-verified purifier profile: public specifications declare each
# property separately; no fan percentage, reset, heater, UV or other commands.
PURIFIER_READ_RULES = {
    "on": ("air-purifier", "enum", "power_state", None),
    "fan-level": ("air-purifier", "enum", "purifier_fan_level_code", None),
    "mode": ("air-purifier", "enum", "purifier_mode_code", None),
    "relative-humidity": ("environment", "numeric", "humidity", "percentage"),
    "temperature": ("environment", "numeric", "temperature", "celsius"),
    "pm2.5-density": ("environment", "numeric", "pm25", "ug/m3"),
    "filter-life-level": ("filter", "numeric", "filter_life_percent", "percentage"),
    "filter-used-time": ("filter", "numeric", "filter_used_hours", "hours"),
}
PURIFIER_FIELDS = frozenset(rule[2] for rule in PURIFIER_READ_RULES.values())

# Public MIoT appliance specifications: strict service/property allowlists.
# These are sensor-only inventory candidates, never power/actuator mappings.
# Do not read IPs, Wi-Fi details, child devices, UV/heater/motor controls,
# lock state, account metadata, or vendor arbitrary properties.
APPLIANCE_RULES = {
    # Only benign indicator/illumination observations; never light control,
    # child-device enumeration, network settings, gateway status or alarm.
    "gateway": {
        "on": ("indicator-light", "enum", "gateway_indicator_code", None),
        "illumination": ("illumination-sensor", "numeric", "illumination_lux", "lux"),
    },
    "airer": {
        "fault": ("airer", "enum", "appliance_fault_code", None),
        "status": ("airer", "enum", "appliance_status_code", None),
        "current-position": ("airer", "enum", "airer_position_code", None),
        "left-time": ("airer", "numeric", "remaining_minutes", "minutes"),
    },
    "pet-drinking-fountain": {
        "fault": ("pet-drinking-fountain", "enum", "appliance_fault_code", None),
        "mode": ("pet-drinking-fountain", "enum", "appliance_mode_code", None),
        "filter-left-time": ("filter", "numeric", "filter_remaining_days", "days"),
    },
    "water-dispenser": {
        "fault": ("water-dispenser", "enum", "appliance_fault_code", None),
        "status": ("water-dispenser", "enum", "appliance_status_code", None),
        "temperature": ("water-dispenser", "numeric", "temperature", "celsius"),
        "target-temperature": ("water-dispenser", "numeric", "target_temperature", "celsius"),
        "filter-life-level": ("filter", "numeric", "filter_life_percent", "percentage"),
    },
}
SENSOR_APPLIANCE_FIELDS = frozenset(rule[2] for rules in APPLIANCE_RULES.values() for rule in rules.values())
APPLIANCE_FIELDS = SENSOR_APPLIANCE_FIELDS | PURIFIER_FIELDS
APPLIANCE_PROPS = frozenset(key for rules in APPLIANCE_RULES.values() for key in rules) | frozenset(PURIFIER_READ_RULES)
MAX_RESULT = 512 * 1024
CHANNEL_NAME = re.compile(r"^on-([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?$")
MAX_CHANNELS = 8
# This explicit owner diagnostic is narrower than ordinary channel reads.
SWITCH_COMPARE_MAX_CHANNELS = 3
SWITCH_COMPARE_TIMEOUT = 90
NIGHT_LIGHT_PROPS = ("battery-level", "illumination")
METRIC_UNITS = {"temperature":{"celsius","°C"},"relative-humidity":{"percentage","%"},
                "battery-level":{"percentage","%"},"pm2.5-density":{"ug/m3","µg/m³"},
                "brightness":{"percentage","%"},"current-position":{"percentage","%"},
                "target-temperature":{"celsius","°C"},"color-temperature":{"kelvin","K"},"volume":{"percentage","%"}, "illumination":{"lux","lx"}}

# Enum codes retain the exact public property meaning. Do not guess that an
# integer 0/1 represents open/closed, presence/absence or playback on/off.
ENUM_FIELDS={"contact-state":"contact_state_code", "occupancy-status":"occupancy_state_code",
             "motion-state":"motion_state_code", "playing-state":"playing_state_code", "occupancy-state":"occupancy_raw_state_code"}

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


def public_enum_values(urn, prop, key):
    method=prop["method"]
    hits=[x for x in public_spec_metadata(urn) if x["siid"]==method["siid"] and x["piid"]==method["piid"] and x["property"]==key]
    if len(hits)!=1:return None
    source=hits[0]; fmt=source.get("format")
    if not isinstance(fmt,str) or not (fmt==prop.get("type") or (prop.get("type") in {"int","uint"} and fmt.startswith(prop["type"]))):return None
    if fmt=="bool" and prop.get("type")=="bool":return frozenset({False,True})
    def codes(rows):
        if not isinstance(rows,list) or not 1<=len(rows)<=32:return None
        values=[r.get("value") if isinstance(r,dict) else None for r in rows]
        if any(type(v) is not int or not -65536<=v<=65535 for v in values) or len(set(values))!=len(values):return None
        return frozenset(values)
    expected=codes(source.get("values"));actual=codes(prop.get("value-list"))
    return expected if expected and expected==actual else None


def verified_switch_channels(urn, entries):
    """Resolve a complete one-to-one public switch/on tuple map, never device-wide power.

    Provider 5.0.0 exposes distinct hyphenated alias names for duplicate on
    properties. Reject alias collisions, duplicate tuples, mixed services,
    omitted public channels, and non-boolean metadata. Do not infer order.
    """
    related=[p for p in entries if isinstance(p,dict) and isinstance(p.get("name"),str)
             and (p["name"]=="on" or p["name"].startswith(("on-","on_")))]
    if not 2<=len(related)<=MAX_CHANNELS or any(not CHANNEL_NAME.fullmatch(p["name"]) for p in related):return {}
    pub=[p for p in public_spec_metadata(urn) if p.get("property")=="on"]
    if len(pub)!=len(related) or any(p.get("service")!="switch" or p.get("format")!="bool" for p in pub):
        return {}
    expected={(p["siid"],p["piid"]) for p in pub}
    if len(expected)!=len(pub) or len({x[0] for x in expected})!=len(expected):return {}
    mapped={}
    for p in related:
        name=p["name"]; alias=CHANNEL_NAME.fullmatch(name); m=p.get("method")
        if not alias or not isinstance(m,dict) or p.get("type")!="bool" or p.get("rw") not in {"r","rw"}:
            return {}
        sid,pid=m.get("siid"),m.get("piid")
        if type(sid) is not int or type(pid) is not int or not (1<=sid<=65535 and 1<=pid<=65535):
            return {}
        if int(alias[1])!=sid or (alias[2] is not None and int(alias[2])!=pid) or (sid,pid) not in expected or name in mapped:
            return {}
        mapped[name]=(sid,pid)
    return mapped if set(mapped.values())==expected and len(mapped)==len(expected) else {}


# Public MIoT error meanings, limited to known code values observed in the
# pinned provider's documented contract. Reasons are provider reports, NOT
# verified causes or physical device states. See COMMUNITY_CLOUD.md.
PROVIDER_FAILURE_CODES = {
    -704042011: "reported_device_offline",
    -10007: "reported_device_offline_or_missing",
    -704042001: "reported_device_missing",
    -704090001: "reported_device_missing",
    -704014006: "reported_description_missing",
    -706014006: "reported_description_missing",
    -704040002: "reported_service_missing",
    -704040003: "reported_property_missing",
    -704030013: "reported_property_unreadable",
    -705201013: "reported_property_unreadable",
    -706012013: "reported_property_unreadable",
    -704053036: "reported_timeout",
    -704083036: "reported_timeout",
    -10006: "reported_timeout",
    -10005: "reported_permission_denied",
    -10020: "reported_authorization_error",
    -10030: "reported_authorization_error",
    -704010000: "reported_authorization_error",
    -10001: "reported_service_unavailable",
    -704053100: "reported_device_state_restriction",
    # Verified against the pinned provider's published error code table and
    # XiaoMi's corresponding MIoT error messages. Deliberately omit codes
    # reporting unknown causes and write/action/event/subscribe-only errors.
    -10002: "reported_invalid_request_parameters",
    -10003: "reported_insufficient_resources",
    -10004: "reported_internal_error",
    -10040: "reported_invalid_message_format",
    -10050: "reported_invalid_certificate",
    -704040999: "reported_feature_unavailable",
    -704220008: "reported_invalid_id",
    -704220043: "reported_property_value_error",
    -706012043: "reported_property_value_error",
}
PROVIDER_FAILURE_REASONS = frozenset(PROVIDER_FAILURE_CODES.values()) | {"unclassified"}

# A basis describes the recognized evidence shape, never a second failure or
# a cause. Unclassified remains unclassified even when a code was present.
PROVIDER_REASON_MAPPED_BASES=frozenset({"exact_named_code","generic_code"})
PROVIDER_REASON_UNCLASSIFIED_BASES=frozenset({
    "exact_named_unclassified_code","generic_unclassified_code",
    "named_identity_mismatch","malformed_or_unsupported_envelope",
    "unsafe_envelope","binding_unavailable",
})
PROVIDER_REASON_BASES=PROVIDER_REASON_MAPPED_BASES | PROVIDER_REASON_UNCLASSIFIED_BASES
_PROVIDER_CODE_SUFFIX=re.compile(r"(0|-?[1-9][0-9]{0,8}), message: [^<>]{1,160}>")
_PROVIDER_NAMED_SHAPE=re.compile(
    r"<读取失败: 获取设备 '[^<>]{1,120}' 的属性 '[^<>]{1,120}' 时失败, code: "
    r"(?:0|-?[1-9][0-9]{0,8}), message: [^<>]{1,160}>"
)


def _unsafe_provider_text(value):
    return any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value)


def classify_provider_failure_evidence(value,name,key):
    """Bounded exact error envelope -> (reported reason, evidence basis).

    Never output the raw numerical code, provider message or names. A
    canonical integer in the documented shape does not establish its meaning
    unless allowlisted, and never authenticates the provider's root cause.
    """
    if not isinstance(value,str):
        return "unclassified","malformed_or_unsupported_envelope"
    if len(value)>512 or _unsafe_provider_text(value):
        return "unclassified","unsafe_envelope"
    if (not isinstance(name,str) or not 1<=len(name)<=120 or _unsafe_provider_text(name) or
            not isinstance(key,str) or not 1<=len(key)<=120 or _unsafe_provider_text(key)):
        return "unclassified","binding_unavailable"
    prefix=f"<读取失败: 获取设备 '{name}' 的属性 '{key}' 时失败, code: "
    generic="<读取失败: code: "
    if value.startswith(prefix):
        match=_PROVIDER_CODE_SUFFIX.fullmatch(value[len(prefix):])
        if not match:return "unclassified","malformed_or_unsupported_envelope"
        reason=PROVIDER_FAILURE_CODES.get(int(match[1]),"unclassified")
        return reason,"exact_named_code" if reason!="unclassified" else "exact_named_unclassified_code"
    if value.startswith(generic):
        # API-level errors carry no device/property label. Only classify the
        # code in this exact requested receipt context, not global account state.
        match=_PROVIDER_CODE_SUFFIX.fullmatch(value[len(generic):])
        if not match:return "unclassified","malformed_or_unsupported_envelope"
        reason=PROVIDER_FAILURE_CODES.get(int(match[1]),"unclassified")
        return reason,"generic_code" if reason!="unclassified" else "generic_unclassified_code"
    if _PROVIDER_NAMED_SHAPE.fullmatch(value):
        # The documented envelope exists but the named binding differs.
        return "unclassified","named_identity_mismatch"
    return "unclassified","malformed_or_unsupported_envelope"


def classify_provider_failure(value,name,key):
    """Reason-only compatibility helper."""
    return classify_provider_failure_evidence(value,name,key)[0]


def channel_receipt(props,alias,name):
    """Classify one requested verified alias, leaving actual values private."""
    value=props.get(alias)
    if type(value) is bool:status="valid_channel_value"
    elif alias not in props:status="missing_channel_value"
    elif value is None:status="null_channel_value"
    elif isinstance(value,str) and value.startswith("<读取失败: ") and value.endswith(">"):
        status="provider_channel_read_error"
    else:status="invalid_channel_value"
    observation={"status":status}
    if status=="provider_channel_read_error":
        reason,basis=classify_provider_failure_evidence(value,name,alias)
        observation.update(provider_reason=reason,provider_reason_basis=basis)
    return observation


def switch_compare_arm(fields):
    """Aggregate only the received channel diagnostics; no Boolean states."""
    return {
        "field_diagnostics":fields,
        "channel_receipt_counts":dict(sorted(Counter(x["status"] for x in fields.values()).items())),
        "provider_failure_reasons":dict(sorted(Counter(x["provider_reason"] for x in fields.values()
                                                       if "provider_reason" in x).items())),
        "provider_reason_basis_counts":dict(sorted(Counter(x["provider_reason_basis"] for x in fields.values()
                                                            if "provider_reason_basis" in x).items())),
        "sampled_channels":len(fields),
    }


# Authorization or explicit service refusal is not a basis for a second
# request shape. A compare command is never a permission workaround.
SWITCH_COMPARE_STOP_REASONS=frozenset({
    "reported_authorization_error","reported_permission_denied","reported_service_unavailable",
})
SWITCH_COMPARE_ADDITIONAL_STOP_REASONS=frozenset({
    "reported_invalid_certificate","reported_insufficient_resources","reported_feature_unavailable",
    "reported_invalid_request_parameters","reported_invalid_message_format","reported_invalid_id",
    "reported_property_value_error","reported_internal_error",
})


def switch_compare_stop_reason(fields):
    reasons={x.get("provider_reason") for x in fields}
    if reasons & SWITCH_COMPARE_STOP_REASONS:
        return "provider_reported_permission_or_service_failure"
    if reasons & SWITCH_COMPARE_ADDITIONAL_STOP_REASONS:
        return "provider_reported_request_or_service_restriction"
    return None


def record_value_diagnostic(props,key,valid,counts,reasons,name):
    status=value_diagnostic(props,key,valid)
    counts[status]+=1
    observation={"status":status}
    if status=="provider_property_read_error":
        reason,basis=classify_provider_failure_evidence(props[key],name,key)
        reasons[reason]+=1
        observation.update(provider_reason=reason,provider_reason_basis=basis)
    return observation


def value_diagnostic(props, key, valid):
    """Classify missing/failed/malformed readings without exporting raw strings."""
    if key not in props:return "missing_property_value"
    value=props[key]
    if value is None:return "null_property_value"
    if isinstance(value,str) and value.startswith("<读取失败: ") and value.endswith(">"):
        return "provider_property_read_error"
    return "valid_property_value" if valid else "invalid_property_value"


def purifier_alias(entries, exact, key):
    """Accept a single exact tuple and pinned-provider alias, never indicator on.
    Plain property names remain unambiguous; duplicate names require the
    provider's documented SIID[/PIID] suffix and unique name/tuple.
    """
    sid,pid=exact["siid"],exact["piid"]
    aliases={key,f"{key}-{sid}",f"{key}-{sid}-{pid}"}
    related=[e for e in entries if isinstance(e,dict) and isinstance(e.get("name"),str)
             and (e["name"]==key or e["name"].startswith((key+"-",key+"_")))]
    exact_tuple=[e for e in entries if isinstance(e,dict) and isinstance(e.get("method"),dict)
                 and e["method"].get("siid")==sid and e["method"].get("piid")==pid]
    if not related:return None,"provider_alias_missing"
    if len(exact_tuple)!=1:return None,"provider_alias_ambiguous"
    item=exact_tuple[0]; alias=item.get("name")
    if alias not in aliases or sum(e.get("name")==alias for e in related)!=1:
        return None,"provider_alias_ambiguous"
    if alias==key and len(related)!=1:return None,"provider_alias_ambiguous"
    return item,None


def appliance_contract(urn, entries, category):
    """Require an unambiguous flattened property and exact public readable tuple.
    Return only approved numeric/enum interpretation; no writable capability.
    """
    rules=PURIFIER_READ_RULES if category=="air-purifier" else APPLIANCE_RULES[category]
    public=public_spec_metadata(urn)
    verified={};counts=Counter();fields={}
    def reject(field,status,detail=None):
        counts[status]+=1
        fields[field]={"status":status}
        if detail:fields[field]["detail"]=detail
    for key,(service,kind,field,unit) in rules.items():
        # The public specification can establish a property is absent from
        # its readable contract, not that the actual appliance lacks hardware.
        exact=[x for x in public if x.get("service")==service and x.get("property")==key]
        if not exact:
            reject(field,"missing_or_ambiguous_property","public_readable_property_not_declared");continue
        if len(exact)!=1:
            reject(field,"missing_or_ambiguous_property","public_property_ambiguous");continue
        related=[p for p in entries if isinstance(p,dict) and isinstance(p.get("name"),str)
                 and (p["name"]==key or p["name"].startswith((key+"-",key+"_")))]
        if (category=="gateway" and key=="on" and
            urn=="urn:miot-spec-v2:device:gateway:0000A019:lumi-mgl03:1"):
            # The pinned public MGL03 v1 spec has indicator/on at (6,6),
            # and a DISTINCT vendor accidental-deletion/on-off at (7,1).
            # The latter is not a flattened duplicate alias and is NEVER read.
            # Do not generalize this exception to models or other aliases.
            related=[p for p in related if not (p["name"]=="on-off" and
                p.get("method")=={"siid":7,"piid":1} and p.get("type")=="uint")]
        if category=="air-purifier":
            p,detail=purifier_alias(entries,exact[0],key)
            if p is None:
                reject(field,"missing_or_ambiguous_property",detail);continue
        else:
            if len(related)!=1 or related[0]["name"]!=key:
                reject(field,"missing_or_ambiguous_property","provider_alias_missing" if not related else "provider_alias_ambiguous");continue
            p=related[0]
        m=p.get("method");fmt=p.get("type")
        if not isinstance(m,dict) or p.get("rw") not in {"r","rw"} or any(type(m.get(k)) is not int or not 1<=m[k]<=65535 for k in ("siid","piid")):
            reject(field,"unverified_appliance_metadata");continue
        # Also ensure provider target tuple isn't claimed by another alias.
        same_tuple=[entry for entry in entries if isinstance(entry,dict) and isinstance(entry.get("method"),dict)
                    and entry["method"].get("siid")==m["siid"] and entry["method"].get("piid")==m["piid"]]
        hits=[x for x in public if x["siid"]==m["siid"] and x["piid"]==m["piid"]]
        if len(hits)!=1 or (category in {"gateway","air-purifier"} and len(same_tuple)!=1):
            reject(field,"unverified_appliance_metadata");continue
        x=hits[0];pf=x.get("format")
        if x.get("service")!=service or x.get("property")!=key or not isinstance(pf,str) or not (pf==fmt or (fmt in {"int","uint"} and pf.startswith(fmt))):
            reject(field,"unverified_appliance_metadata");continue
        if kind=="enum":
            if fmt not in {"int","uint","bool"} or (field=="power_state" and fmt!="bool") or (field.startswith("purifier_") and fmt not in {"int","uint"}):
                reject(field,"unverified_enum_metadata");continue
            values=public_enum_values(urn,p,key)
            if not values:
                reject(field,"unverified_enum_metadata");continue
            verified[p["name"]]=(field,fmt,values,None)
        else:
            bounds=p.get("range")
            if (fmt not in {"int","uint","float"} or x.get("unit")!=unit or p.get("unit",unit)!=unit or
                x.get("range")!=bounds or not isinstance(bounds,list) or len(bounds)!=3 or
                not all(type(b) in (float,int) and math.isfinite(b) for b in bounds) or bounds[0]>bounds[1] or bounds[2]<=0 or
                (category=="air-purifier" and unit=="percentage" and not 0<=bounds[0]<=bounds[1]<=100) or
                (category=="air-purifier" and unit=="hours" and not 0<=bounds[0]<=bounds[1]<=1000000)):
                reject(field,"unverified_numeric_metadata");continue
            verified[p["name"]]=(field,fmt,None,bounds)
    return verified,counts,fields


def appliance_values(props, verified, counts, reasons, name, fields):
    attributes={}
    for key,(field,fmt,values,bounds) in verified.items():
        v=props.get(key)
        valid=False
        if values is not None:
            valid=type(v) is (bool if fmt=="bool" else int) and v in values
        elif type(v) in ((int,float) if fmt=="float" else (int,)):
            try:valid=math.isfinite(v) and bounds[0]<=v<=bounds[1]
            except OverflowError:pass
        fields[field]=record_value_diagnostic(props,key,valid,counts,reasons,name)
        if valid:attributes[field]=v
    return attributes


def safe_label(value, fallback):
    if (not isinstance(value, str) or not value.strip() or len(value) > 120
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
        return fallback
    return value


def decode_json_result(result):
    """FastMCP versions can wrap a string result in structuredContent.result."""
    if result.isError:
        raise BridgeError("Community provider call failed; check local provider","provider_read_failed")
    payload = result.structuredContent
    if isinstance(payload, dict) and set(payload) == {"result"}:
        payload = payload["result"]
    if not isinstance(payload, (str, list, dict)):
        texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if len(texts) != 1:
            raise BridgeError("Unexpected provider response","provider_response_invalid")
        payload = texts[0]
    if isinstance(payload, str):
        if len(payload.encode()) > MAX_RESULT:
            raise BridgeError("Provider response exceeds safety bound","provider_response_invalid")
        try:
            payload = json.loads(payload)
        except ValueError:
            raise BridgeError("Provider response was not valid JSON","provider_response_invalid") from None
    if not isinstance(payload, (dict, list)) or len(json.dumps(payload, ensure_ascii=False).encode()) > MAX_RESULT:
        raise BridgeError("Unexpected or oversized provider response","provider_response_invalid")
    return payload


def catalog_coverage(raw, home):
    """Account for every returned row without disclosing excluded device details.

    Only exact selected-home rows with unique identifiers can be candidates.
    Coverage is a directory count, never a claim of physical functionality.
    """
    if not isinstance(raw, list):
        raise BridgeError("Provider directory response not a list","provider_response_invalid")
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
                raise BridgeError("Duplicate provider device identity; directory ambiguous","provider_response_invalid")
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
            "_online": x.get("isOnline") if type(x.get("isOnline")) is bool else None,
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
            raise BridgeError("Create owner-only provider directory/auth.json using local upstream sign-in","authorization_unverified") from None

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
                    or not props or len(props)>10 or any(not isinstance(p, str) or not (any(p in v for v in PROPS.values()) or p in NIGHT_LIGHT_PROPS or p in APPLIANCE_PROPS or CHANNEL_NAME.fullmatch(p) or any(re.fullmatch(re.escape(k)+r"-[1-9][0-9]{0,4}(?:-[1-9][0-9]{0,4})?",p) for k in PURIFIER_READ_RULES)) for p in props)):
                raise BridgeError("Invalid provider property request")
    def call(self, name, args):
        self._validate_call(name, args)
        with self._lock:
            self._private()
            try:
                return asyncio.run(self._call(name, args))
            except BridgeError:
                raise
            except Exception as exc:
                raise BridgeError("Community provider read failed; check local provider",bridge_failure_category(exc)) from None

    async def _session_steps(self, steps, timeout):
        """One bounded, isolated subprocess per logical read transaction.
        
        The generator chooses the next allowed call only after validating its
        previous result. Never share sessions between clients/homes or cache
        device membership, online state, values, authorization or credentials.
        A bounded page may sequentially read two devices in this same isolated session; each read still calls the directory.
        """
        check_community_mcp_runtime()
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import anyio
        params = StdioServerParameters(command=str(self.exe), args=["mcp", "-p", str(self.auth.absolute())],
                                       cwd=str(self.state.absolute()), env={"MIJIA_LOG_LEVEL":"ERROR"})
        timings={"session_ms":0,"directory_ms":0,"spec_ms":0,"property_ms":0,"local_validation_ms":0}
        started=time.monotonic()
        buckets={"list_devices":"directory_ms","list_homes":"directory_ms","get_device_spec":"spec_ms","get_device_properties":"property_ms"}
        def elapsed(t):return max(0,round((time.monotonic()-t)*1000))
        try:
            with open(os.devnull, "w") as err, anyio.fail_after(timeout):
                async with stdio_client(params, errlog=err) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        listed = await session.list_tools()
                        timings["session_ms"]=elapsed(started)
                        result = None
                        while True:
                            tick=time.monotonic()
                            try:
                                name, args = steps.send(result)
                            except StopIteration as done:
                                timings["local_validation_ms"]+=elapsed(tick)
                                value=done.value
                                if isinstance(value,dict) and isinstance(value.get("read_diagnostics"),dict):
                                    value["read_diagnostics"]["timing_ms"]={**timings,"total_ms":elapsed(started)}
                                if isinstance(value,dict) and "batch_states" in value:
                                    value["batch_timing_ms"]={**timings,"total_ms":elapsed(started)}
                                return value
                            timings["local_validation_ms"]+=elapsed(tick)
                            self._validate_call(name, args)
                            self._private()
                            matches = [t for t in listed.tools if t.name == name]
                            schema=getattr(matches[0],"inputSchema",None) if len(matches)==1 else None
                            properties=schema.get("properties",{}) if isinstance(schema,dict) else None
                            if not isinstance(properties,dict) or not set(args)<=set(properties):
                                raise BridgeError("Expected provider tool contract changed","provider_contract_mismatch")
                            tick=time.monotonic()
                            result = decode_json_result(await session.call_tool(name, args))
                            timings[buckets[name]]+=elapsed(tick)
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

    def read_many(self, devices):
        """At most two exact enrolled targets in one request; no state cache,
        no cross-client reuse, fresh directory and privacy check per device.
        A transport failure invalidates the whole response, never retries.
        """
        if not isinstance(devices,list) or not 1<=len(devices)<=2:
            raise BridgeError("Community page must contain one or two devices")
        for d in devices:check_identity(d)
        if len({d["community_did"] for d in devices})!=len(devices):
            raise BridgeError("Duplicate community page target")
        def steps():
            rows=[]
            for d in devices:
                rows.append((yield from self._read_steps(d)))
            return {"batch_states":rows}
        with self._lock:
            self._private()
            try:return asyncio.run(self._session_steps(steps(),36))
            except BridgeError:raise
            except Exception as exc:raise BridgeError("Community page unavailable; no partial response or retry",bridge_failure_category(exc)) from None

    def owner_homes(self):
        """Local setup only; never publish through an MCP/API endpoint."""
        homes = self.call("list_homes", {})
        if not isinstance(homes, list):
            raise BridgeError("Provider household directory unavailable","provider_response_invalid")
        out, seen = [], set()
        for x in homes:
            if not isinstance(x, dict):
                continue
            ident = x.get("id")
            if not isinstance(ident, str) or not HOME.fullmatch(ident):
                continue
            if ident in seen:
                raise BridgeError("Duplicate household identity","provider_response_invalid")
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
            except Exception as exc:
                raise BridgeError("Community provider read failed; check local provider",bridge_failure_category(exc)) from None

    def _fresh_identity_steps(self,d):
        # Revalidate live enrollment before each read. No fuzzy name lookups
        # and no cached permission/online evidence.
        rows=candidate_rows((yield "list_devices", {"home_id":self.home}),self.home)
        matched=next((x for x in rows if x["community_did"]==d["community_did"]),None)
        if not matched or any(matched[k]!=d[k] for k in ("model","spec_type","category","kind")):
            raise BridgeError("Community provider device no longer matches exact enrollment","provider_read_failed")
        return matched

    def _fresh_spec_steps(self,d):
        spec=yield "get_device_spec", {"spec_type":d["spec_type"]}
        if not isinstance(spec,dict) or spec.get("spec_type")!=d["spec_type"] or not isinstance(spec.get("properties"),list):
            raise BridgeError("Provider specification identity not verified","provider_response_invalid")
        return spec["properties"]

    def compare_switch_reads(self,d):
        """Explicit owner-local diagnostic only; never exposed as an MCP tool.

        Compare a single grouped verified channel request to one request per
        identical channel, all sequential in one isolated provider session.
        Only two/three-channel switches are eligible. The comparison is not a
        retry policy; no automatic calls follow a transport failure.
        """
        check_identity(d)
        if d["category"]!="switch" or d["kind"]!="switch":
            raise BridgeError("Select an exact enrolled multichannel switch")
        with self._lock:
            self._private()
            try:
                return asyncio.run(self._session_steps(self._switch_compare_steps(d),SWITCH_COMPARE_TIMEOUT))
            except BridgeError:raise
            except Exception as exc:
                raise BridgeError("Switch diagnostic stopped; no repeat or partial transport result",
                                  bridge_failure_category(exc)) from None

    def _switch_compare_steps(self,d):
        report={
            "status":"not_comparable","comparison_complete":False,
            "mode":"one_device_property_request_shape","selected_devices":1,
            "channel_count":None,"provider_property_requests":{"grouped":0,"individual":0},
            "arms":{},"physical_verification":False,"root_cause_verified":False,
            "control_commands_sent":0,
            "note":"Sequential provider receipt comparison only; different times and request shapes do not identify a root cause. No state values returned."
        }

        def stop(reason):
            report["reason"]=reason
            return report

        def contract():
            matched=yield from self._fresh_identity_steps(d)
            if matched["_online"] is not True:
                return None,None,"directory_reported_offline" if matched["_online"] is False else "directory_online_unknown"
            entries=yield from self._fresh_spec_steps(d)
            try:channels=verified_switch_channels(d["spec_type"],entries)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                return None,None,"public_spec_unavailable"
            if not channels:
                return None,None,"no_verified_channel_contract"
            if not 2<=len(channels)<=SWITCH_COMPARE_MAX_CHANNELS:
                return None,None,"channel_count_outside_diagnostic_limit"
            return matched,channels,None

        matched,channels,reason=yield from contract()
        if reason:return stop(reason)
        report["channel_count"]=len(channels)
        aliases=sorted(channels)

        # Arm 1: one list of exactly the verified aliases.
        report["provider_property_requests"]["grouped"]+=1
        props=yield "get_device_properties",{"did":d["community_did"],"prop_names":aliases}
        if not isinstance(props,dict):
            raise BridgeError("Unexpected comparison property response","provider_response_invalid")
        grouped={f"switch_channel:{sid}:{pid}":channel_receipt(props,alias,matched["name"])
                 for alias,(sid,pid) in channels.items()}
        report["arms"]["grouped"]=switch_compare_arm(grouped)
        restriction=switch_compare_stop_reason(grouped.values())
        if restriction:return stop(restriction)

        # Arm 2: repeat identity/online/spec checks immediately before
        # each individual request. At most 4 property calls + 4 directory
        # calls + 4 spec calls in this isolated session, never new aliases.
        individual={}
        for alias in aliases:
            next_matched,next_channels,reason=yield from contract()
            if reason or next_channels!=channels:
                if individual:report["arms"]["individual"]=switch_compare_arm(individual)
                return stop(reason or "verified_channel_contract_changed")
            report["provider_property_requests"]["individual"]+=1
            props=yield "get_device_properties",{"did":d["community_did"],"prop_names":[alias]}
            if not isinstance(props,dict):
                raise BridgeError("Unexpected comparison property response","provider_response_invalid")
            sid,pid=channels[alias]
            outcome=channel_receipt(props,alias,next_matched["name"])
            individual[f"switch_channel:{sid}:{pid}"]=outcome
            restriction=switch_compare_stop_reason([outcome])
            if restriction:
                report["arms"]["individual"]=switch_compare_arm(individual)
                return stop(restriction)
        report["arms"]["individual"]=switch_compare_arm(individual)

        # Compare receipt quality, not the private returned Boolean values.
        comparison={"valid_in_both":0,"grouped_only_valid":0,"individual_only_valid":0,
                    "neither_valid":0,"same_status_and_reason":0}
        for field,x in grouped.items():
            y=individual[field]
            gx=x["status"]=="valid_channel_value"
            iy=y["status"]=="valid_channel_value"
            key=("valid_in_both" if gx and iy else "grouped_only_valid" if gx else
                 "individual_only_valid" if iy else "neither_valid")
            comparison[key]+=1
            comparison["same_status_and_reason"]+=int(
                x["status"]==y["status"] and x.get("provider_reason")==y.get("provider_reason"))
        report.update(status="complete",reason="comparison_complete",comparison_complete=True,comparison=comparison)
        return report

    def _read_steps(self, d):
        matched=yield from self._fresh_identity_steps(d)
        if matched["_online"] is not True:
            reason="directory_reported_offline" if matched["_online"] is False else "directory_online_unknown"
            return {"state":"unavailable","attributes":{},"read_diagnostics":{"reason":reason,"counts":{}}}
        entries=yield from self._fresh_spec_steps(d)
        if d["category"] in APPLIANCE_RULES or d["category"]=="air-purifier":
            rules=PURIFIER_READ_RULES if d["category"]=="air-purifier" else APPLIANCE_RULES[d["category"]]
            try:
                contract,counts,fields=appliance_contract(d["spec_type"],entries,d["category"])
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
                contract={}
                fields={rule[2]:{"status":"unverified_appliance_metadata","detail":"public_spec_unavailable"}
                        for rule in rules.values()}
                counts=Counter({"unverified_appliance_metadata":len(fields)})
            attrs={}
            reasons=Counter()
            if contract:
                props=yield "get_device_properties",{"did":d["community_did"],"prop_names":list(contract)}
                if not isinstance(props,dict):raise BridgeError("Unexpected appliance properties","provider_response_invalid")
                attrs=appliance_values(props,contract,counts,reasons,matched["name"],fields)
            power=attrs.pop("power_state",None) if d["category"]=="air-purifier" else None
            state=("on" if power else "off") if type(power) is bool else "measurement" if attrs else "unknown"
            return {"state":state,"attributes":attrs,
                    "source":"community_provider_read_only","read_diagnostics":{
                        "reason":"reported" if state!="unknown" else "no_valid_value" if contract else "no_verified_property",
                        "counts":dict(counts),"provider_failure_reasons":dict(reasons),"field_diagnostics":fields}}
        verified = {}
        enum_values = {}
        failures = Counter()
        reasons = Counter()
        generic_fields={}
        def reject_property(key,status):
            failures[status]+=1
            generic_fields["property:"+key]={"status":status}
        public_fetch_failed = False
        channel_map={}
        if d["category"]=="switch":
            try:channel_map=verified_switch_channels(d["spec_type"],entries)
            except (OSError,ValueError,TypeError,KeyError,AttributeError):channel_map={}
        keys=PROPS[d["kind"]] + (NIGHT_LIGHT_PROPS if d["category"]=="night-light" else ())
        for key in keys:
            if key=="on" and channel_map:
                continue
            # The provider flattens services, and suffixes duplicate property names.
            # Refuse even a single exact match if a suffixed sibling exists.
            related = [p for p in entries if isinstance(p,dict) and isinstance(p.get("name"),str)
                       and (p["name"] == key or p["name"].startswith(key+"_") or p["name"].startswith(key+"-"))]
            if len(related) != 1 or related[0]["name"] != key:
                reject_property(key,"missing_or_ambiguous_property")
                continue
            prop = related[0]
            if prop.get("rw") not in ("r","rw") or not isinstance(prop.get("method"),dict):
                continue
            method = prop["method"]
            if any(type(method.get(k)) is not int or method[k] <= 0 for k in ("siid","piid")):
                continue
            if key in {"on","mute"} and prop.get("type") == "bool":
                verified[key] = prop
            elif key in ENUM_FIELDS and prop.get("type") in {"int","uint","bool"}:
                try: codes=public_enum_values(d["spec_type"],prop,key) if not public_fetch_failed else None
                except (OSError,ValueError,TypeError,KeyError,AttributeError):
                    codes=None;public_fetch_failed=True
                if codes:
                    verified[key]=prop;enum_values[key]=codes
                else:reject_property(key,"unverified_enum_metadata")
            # v5.0.0 omits units in flattened specs. Never infer them from
            # the name: match explicit metadata or the exact public tuple.
            elif key in METRICS and prop.get("type") in ("int","uint","float"):
                bounds=prop.get("range")
                unit = prop.get("unit")
                require_public=d["category"]=="night-light" and key in NIGHT_LIGHT_PROPS
                if (unit is None or require_public) and not public_fetch_failed:
                    try:
                        checked=public_numeric_metadata(d["spec_type"], prop, key)
                        unit=checked if unit is None or (checked is not None and unit==checked) else None
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        unit = None
                        public_fetch_failed = True
                elif require_public:
                    unit=None
                if (isinstance(unit,str) and unit in METRIC_UNITS.get(key,set()) and isinstance(bounds,list) and len(bounds) == 3
                    and all(type(b) in (int,float) and math.isfinite(b) for b in bounds) and bounds[0] <= bounds[1] and bounds[2] > 0):
                    verified[key] = prop
                else:
                    reject_property(key,"unverified_numeric_metadata")
        if channel_map:
            # No device-wide power inference. Only read actual aliases validated
            # against the entire public channel map; never request other props.
            props=yield "get_device_properties", {"did":d["community_did"],"prop_names":sorted(channel_map)}
            if not isinstance(props,dict):raise BridgeError("Unexpected channel properties","provider_response_invalid")
            channels={};fields={}
            for alias,(sid,pid) in channel_map.items():
                # Per exact channel outcome; missing/null/invalid are not
                # provider error envelopes and cannot be called timeouts.
                receipt=channel_receipt(props,alias,matched["name"])
                status=receipt["status"]
                failures[status]+=1
                fields[f"switch_channel:{sid}:{pid}"]=receipt
                if "provider_reason" in receipt:reasons[receipt["provider_reason"]]+=1
                v=props.get(alias)
                channels[f"{sid}:{pid}"]=v if type(v) is bool else None
            complete=all(type(x) is bool for x in channels.values())
            return {"state":"measurement" if complete else "unknown",
                    "attributes":{"switch_channel_states":channels},"source":"community_provider_read_only",
                    "read_diagnostics":{"reason":"reported" if complete else "no_valid_value","counts":dict(failures),
                                        "provider_failure_reasons":dict(reasons),"field_diagnostics":fields}}
        if not verified:
            return {"state":"unknown","attributes":{},"source":"community_provider_read_only",
                    "read_diagnostics":{"reason":"no_verified_property","counts":dict(failures),
                                        **({"field_diagnostics":generic_fields} if generic_fields else {})}}
        props = (yield "get_device_properties", {"did":d["community_did"], "prop_names":list(verified)})
        if not isinstance(props, dict):
            raise BridgeError("Unexpected provider properties","provider_response_invalid")
        power = props.get("on") if "on" in verified else None
        state = ("on" if power else "off") if type(power) is bool else "unknown"
        attributes = {}
        for key, prop in verified.items():
            v = props.get(key)
            before=len(attributes)
            if key in enum_values and type(v) is (bool if prop.get("type")=="bool" else int) and v in enum_values[key]:
                attributes[ENUM_FIELDS[key]]=v
            elif key=="mute" and type(v) is bool:
                attributes["muted"]=v
            elif key in METRICS and type(v) in (int,float):
                try:
                    if math.isfinite(v) and prop["range"][0] <= v <= prop["range"][1]:
                        attributes[METRICS[key]] = v
                except OverflowError:
                    pass
            generic_fields["property:"+key]=record_value_diagnostic(
                props,key,(key=="on" and type(power) is bool) or len(attributes)>before,failures,reasons,matched["name"])
        # A verified numeric observation is a reported measurement, not a
        # power state. Never convert it to on/off.
        if state == "unknown" and attributes:
            state = "measurement"
        return {"state":state, "attributes":attributes, "source":"community_provider_read_only",
                "read_diagnostics":{"reason":"reported" if state != "unknown" else "no_valid_value",
                                    "counts":dict(failures),"provider_failure_reasons":dict(reasons),
                                    "field_diagnostics":generic_fields}}


    def set(self, d, op, value):
        raise BridgeError("Community provider does not verify ownership; writes disabled")
