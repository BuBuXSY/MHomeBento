#!/usr/bin/env python3
"""MHomeBento terminal: use the same authenticated Mi Home MCP gateway as AI clients."""
import argparse
import json
import math
import re
import sys
import time
import unicodedata
from pathlib import Path
from mcp_client import LinkError, ReadLink
from mhomebento import VERSIONS, OPS, VERSION

OPERATIONS=sorted(set().union(*OPS.values()))
ICON={"light":"💡","fan":"🌀","climate":"❄️","sensor":"🌡️","binary_sensor":"📟","vacuum":"🤖","cover":"🪟","humidifier":"💧","air_purifier":"🌬️","media_player":"🎵","switch":"🔌"}
READ_COMMANDS={"home":"get_gateway_info","rooms":"list_rooms","devices":"find_devices",
               "state":"get_device_state","compat":"get_device_compatibility","scenes":"list_scenes",
               "auth":"get_connection_status","profile":"get_device_profile","room":"get_room_overview","history":"get_device_history","overview":"get_home_snapshot"}
def safe(value):
    """Untrusted names/states cannot emit terminal escape sequences or control lines."""
    return "".join(ch if unicodedata.category(ch) not in {"Cc","Cf","Cs"} else "�" for ch in str(value))[:180]

AUTH_PATH_LABELS={
    "awaiting_official_authorization":"尚未接入独立官方家庭授权",
    "provider_read_only":"社区后端仅允许读取",
    "simulation_only":"仅模拟，不连接真实设备",
    "no_visible_enrollment":"当前范围无登记设备",
    "gateway_writes_disabled":"网关写入未启用",
    "credential_read_only":"当前凭证仅允许读取",
    "no_visible_operation_grants":"当前范围无设备操作许可",
    "live_device_preflight_required":"已有配置许可，仍须逐设备实时预检",
}

def auth_path_text(data):
    path=data.get("authorization_path")
    if not isinstance(path,dict) or type(path.get("schema_version")) is not int or path["schema_version"]!=1:
        return "授权路径摘要不可用（旧网关或未知回执）"
    status=path.get("status")
    if not isinstance(status,str):
        return "授权路径摘要不可用（未知回执）"
    return AUTH_PATH_LABELS.get(status,"授权路径摘要不可用（未知回执）")

def pretty(command,data):
    if command=="home":
        if data.get("scope")=="awaiting_official_authorization":
            return "🏠 MHomeBento "+safe(data.get("version","?"))+"｜独立运行（无需 HA）\n🔌 MCP 已连接\n🔐 米家官方授权尚未接入；真实设备、房间、场景均未核实。"
        return "\n".join(["🏠 MHomeBento "+safe(data.get("version","?")),
            "🔗 "+safe(data.get("backend","?"))+" · "+safe(data.get("scope","?")),
            "🔒 "+safe(data.get("mode","?")),
            "🧭 "+auth_path_text(data),
            "📦 "+safe(data.get("devices",0))+" 台已登记设备 · "+safe(data.get("rooms",0))+" 个房间 · "+safe(data.get("scenes",0))+" 个固定场景",
            "ℹ️ 配置概要，不代表所有设备在线。"])
    if command=="rooms":
        lines=["🏡 已登记房间"]
        lines += ["  "+safe(r.get("room","?"))+" · "+safe(r.get("devices",0))+" 台" for r in data.get("rooms",[])]
    elif command=="devices":
        lines=["🎛️ 已登记设备（精确 ID）"]
        lines += ["  "+ICON.get(d.get("kind"),"📦")+" "+safe(d.get("name","?"))+"｜"+safe(d.get("room","?"))+"｜"+safe(d.get("id","?")) for d in data.get("devices",[])]
    elif command=="scenes":
        lines=["🎬 已登记固定场景"]
        lines += ["  "+safe(s.get("name","?"))+"｜"+safe(s.get("id","?"))+" · "+safe(s.get("action_count",0))+" 项" for s in data.get("scenes",[])]
    elif command=="state":
        lines=["📡 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("state","unknown"))]
        lines += ["  "+safe(k)+": "+safe(v) for k,v in data.get("attributes",{}).items()]
        lines += ["ℹ️ 设备回执，不代表独立物理验证。"]
    elif command=="auth":
        if data.get("xiaomi_account_status")=="awaiting_official_authorization":
            return "🔐 MCP 凭证已通过｜独立模式\n⏳ 米家官方账号授权尚未接入；未连接真实设备，不提供家电控制。"
        lines=["🔐 MCP 凭证已通过｜"+safe(data.get("backend","?")),
               "📡 设备目录："+safe(data.get("directory_status","unknown")),
               "🧭 "+auth_path_text(data),
               "  已验证登记设备："+safe(data.get("enrolled_verified","—"))+" / "+safe(data.get("enrolled_total","—")),
               "ℹ️ 目录访问不等于账号授权或物理验证；社区后端需单独确认实际设备。"]
    elif command=="profile":
        lines=["🧩 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("read_status","unknown")),
               "  "+safe(data.get("metadata_source","?"))]
        lines += ["  "+safe(k)+": "+safe(v) for k,v in data.get("metadata",{}).items()]
        lines += ["  检测能力："+safe(", ".join(data.get("detected_operations",{})) or "无")]
    elif command in {"room","overview"}:
        lines=["🏡 "+safe(data.get("room","全屋已登记设备"))+" · "+safe(data.get("total",0))+" 台已登记设备",
               "  当前页：已回执 "+safe(data.get("page_status",{}).get("reported",0))+" · 不可用 "+safe(data.get("page_status",{}).get("unavailable",0))+" · 未知 "+safe(data.get("page_status",{}).get("unknown",0))]
        lines += ["  "+ICON.get(x.get("device",{}).get("kind"),"📦")+" "+safe(x.get("device",{}).get("room","?"))+" / "+safe(x.get("device",{}).get("name","?"))+"｜"+safe(x.get("state","unknown"))+"｜"+safe(x.get("device",{}).get("id","?")) for x in data.get("devices",[])]
        if data.get("next_offset") is not None:lines.append("  下一页：--offset "+safe(data["next_offset"]))
    elif command=="history":
        lines=["📜 本次服务运行内的最近记录" if data.get("enabled") else "📜 历史记录未启用"]
        lines += ["  "+safe(x.get("received_at"))+"｜"+safe(x.get("event"))+"｜"+safe(x.get("status"))+" "+safe(x.get("operation",x.get("state","")))+" "+safe(x.get("value",""))+safe(x.get("unit","")) for x in data.get("events",[])]
        lines += ["ℹ️ 按需查询和命令尝试记录，非完整米家历史；重启清空。"]
    elif command=="compat":
        lines=["🧩 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("read_status","unknown")),
               "  "+safe(data.get("backend_limit","")),
               "  检测能力："+safe(", ".join(data.get("detected_operations",{})) or "无已验证控制能力"),
               "  当前授权可验证操作："+safe(", ".join(data.get("currently_verified_operations",{})) or "无"),
               "ℹ️ 未知/不可用绝不等于关闭。"]
    else:raise LinkError("Unknown terminal command")
    if len(lines)==1:lines.append("  暂无记录")
    return "\n".join(lines)

def read_command(link,command,args):
    if command not in READ_COMMANDS:raise LinkError("Unknown terminal command")
    if link.info and link.info.get("scope")=="awaiting_official_authorization" and command not in {"home","auth"}:
        raise LinkError("Official Mi Home authorization pending; no device tools")
    return link.decode_tool(link.remote_tool(READ_COMMANDS[command],args))


TIMING_FIELDS={"session_ms","directory_ms","spec_ms","property_ms","local_validation_ms","total_ms"}
DIAGNOSTIC_COUNTS={"missing_or_ambiguous_property","unverified_numeric_metadata","unverified_enum_metadata",
                   "valid_channel_value","missing_channel_value","null_channel_value",
                   "provider_channel_read_error","invalid_channel_value",
                   "unverified_appliance_metadata","valid_property_value","missing_property_value",
                   "null_property_value","provider_property_read_error","invalid_property_value"}

READ_REASON_STATUS={"reported":"reported","no_verified_property":"unknown","no_valid_value":"unknown",
    "unavailable_or_query_failed":"unavailable","directory_reported_offline":"unavailable",
    "directory_online_unknown":"unavailable","gateway_query_failed":"query_failed"}
READ_REASONS=frozenset(READ_REASON_STATUS)
# Categories are coarse, per affected device row; never accept free-form provider
# details and never infer expired credentials or an offline appliance.
PROVIDER_READ_FAILURE_CATEGORIES=frozenset({"gateway_dependency_missing","gateway_dependency_incompatible",
    "authorization_unverified","provider_timeout","provider_unreachable","provider_contract_mismatch",
    "provider_response_invalid","provider_read_failed","unclassified"})
GATEWAY_AUDIT_FAILURE_CATEGORIES=frozenset({"gateway_read_failed","gateway_reply_invalid"})
READ_FAILURE_CATEGORIES=PROVIDER_READ_FAILURE_CATEGORIES | GATEWAY_AUDIT_FAILURE_CATEGORIES

class InvalidAuditResponse(LinkError):
    """A received response failed local identity/shape validation."""
    pass
FIELD_DETAIL={
    "missing_or_ambiguous_property":{"public_readable_property_not_declared","public_property_ambiguous",
                                      "provider_alias_missing","provider_alias_ambiguous"},
    "unverified_appliance_metadata":{"public_spec_unavailable"},
}
CHANNEL_DIAGNOSTICS=frozenset(k for k in DIAGNOSTIC_COUNTS if "_channel_" in k)
PROPERTY_DIAGNOSTICS=frozenset(k for k in DIAGNOSTIC_COUNTS if k not in CHANNEL_DIAGNOSTICS)
GENERIC_PROPERTY_DIAGNOSTICS=PROPERTY_DIAGNOSTICS-{"unverified_appliance_metadata"}
PROVIDER_ERROR_FIELDS={"provider_property_read_error","provider_channel_read_error"}

def property_receipt_fields(kind, *, night_light=False):
    """Exact static ordinary property labels; receipts are not typed output."""
    try:
        from community_backend import PROPS, NIGHT_LIGHT_PROPS
    except ImportError:
        return frozenset()
    keys=PROPS.get(kind,()) + (NIGHT_LIGHT_PROPS if kind=="light" and night_light else ())
    return frozenset("property:"+key for key in keys)

def checked_field_diagnostics(raw,counts,reasons,kind):
    """Only finite typed evidence from the exact current read; all counts
    must reconcile. None denotes invalid or unrecognized payload, not success."""
    from collections import Counter
    try:
        from community_backend import (SENSOR_APPLIANCE_FIELDS,PURIFIER_FIELDS,PROVIDER_FAILURE_REASONS,
                                       PROVIDER_REASON_MAPPED_BASES,PROVIDER_REASON_UNCLASSIFIED_BASES)
    except ImportError:
        return None
    if not isinstance(raw,dict) or not 1<=len(raw)<=10:return None
    actual=Counter();actual_reasons=Counter()
    receipt_fields=property_receipt_fields(kind,night_light=True)
    # Each generic property set has its own finite namespace. A provider
    # cannot mix generic aliases into a verified channel/appliance field map.
    if any(isinstance(f,str) and f.startswith("property:") for f in raw) and not all(f in receipt_fields for f in raw):
        return None
    for field,entry in raw.items():
        if not isinstance(field,str) or not isinstance(entry,dict):return None
        channel=re.fullmatch(r"switch_channel:[1-9][0-9]{0,4}:[1-9][0-9]{0,4}",field)
        if not (channel and kind=="switch" or field in SENSOR_APPLIANCE_FIELDS and kind=="sensor" or field in PURIFIER_FIELDS and kind=="fan" or field in receipt_fields):return None
        if channel and any(int(v)>65535 for v in field.split(":")[1:]):return None
        status=entry.get("status")
        statuses=CHANNEL_DIAGNOSTICS if channel else GENERIC_PROPERTY_DIAGNOSTICS if field in receipt_fields else PROPERTY_DIAGNOSTICS
        if not isinstance(status,str) or status not in statuses:return None
        if set(entry)-{"status","detail","provider_reason","provider_reason_basis"}:return None
        if "detail" in entry:
            detail=entry["detail"]
            if field in receipt_fields or not isinstance(detail,str) or detail not in FIELD_DETAIL.get(status,set()):return None
        if status in PROVIDER_ERROR_FIELDS:
            reason=entry.get("provider_reason")
            if not isinstance(reason,str) or reason not in PROVIDER_FAILURE_REASONS:return None
            if "provider_reason_basis" in entry:
                basis=entry["provider_reason_basis"]
                allowed=PROVIDER_REASON_UNCLASSIFIED_BASES if reason=="unclassified" else PROVIDER_REASON_MAPPED_BASES
                if not isinstance(basis,str) or basis not in allowed:return None
            actual_reasons[reason]+=1
        elif "provider_reason" in entry or "provider_reason_basis" in entry:return None
        actual[status]+=1
    if dict(actual)!={k:v for k,v in counts.items() if v} or dict(actual_reasons)!=reasons:return None
    return raw


def audit_values(observed):
    """Optional private local numeric/boolean observations, never arbitrary
    strings or raw provider output. Do not share this output without review."""
    if not isinstance(observed,dict):return {}
    attributes=observed.get("attributes")
    if not isinstance(attributes,dict):return {}
    out={}
    from community_backend import METRICS, ENUM_FIELDS, APPLIANCE_FIELDS
    for key in set(METRICS.values())|set(ENUM_FIELDS.values())|APPLIANCE_FIELDS|{"muted"}:
        x=attributes.get(key)
        if type(x) in (bool,int,float) and abs(x)<=1e9 and math.isfinite(x):out[key]=x
    channels=attributes.get("switch_channel_states")
    if isinstance(channels,dict) and 1<=len(channels)<=8 and all(
          isinstance(k,str) and re.fullmatch(r"[1-9][0-9]{0,4}:[1-9][0-9]{0,4}",k)
          and (type(v) is bool or v is None) for k,v in channels.items()):
        out["switch_channel_states"]=channels
    state=observed.get("state")
    return {"state":state if state in ("on","off","measurement","unknown","unavailable") else "unknown","attributes":out}

def audit_timing(raw):
    return {k:v for k,v in raw.items() if k in TIMING_FIELDS and type(v) is int and 0<=v<=120000} if isinstance(raw,dict) else {}

def audit_record(row, data, *, values=False, community=False):
    result={"id":row["id"],"kind":row.get("kind") if row.get("kind") in ICON else "unknown",
            "status":"query_failed","detected_operations":[],"currently_verified_operations":[]}
    if (data.get("device",{}).get("id")!=row["id"] or data.get("read_status") not in {"reported","unknown","unavailable"}
        or data.get("physical_verification") is not False):
        raise InvalidAuditResponse("Unexpected compatibility response")
    result["status"]=data["read_status"]
    diagnostic=data.get("read_diagnostics")
    reason=diagnostic.get("reason") if isinstance(diagnostic,dict) else None
    if isinstance(reason,str) and READ_REASON_STATUS.get(reason)==result["status"]:
        result["read_reason"]=reason
        if community and result["status"]=="unavailable" and result["read_reason"]=="unavailable_or_query_failed":
            category=diagnostic.get("failure_category")
            result["read_failure_category"]=(category if isinstance(category,str) and category in PROVIDER_READ_FAILURE_CATEGORIES else "unclassified")
        raw_counts=diagnostic.get("counts",{}) if "read_failure_category" not in result else {}
        if isinstance(raw_counts,dict):result["read_diagnostic_counts"]={k:v for k,v in raw_counts.items() if k in DIAGNOSTIC_COUNTS and type(v) is int and 0<=v<=10}
        raw_reasons=diagnostic.get("provider_failure_reasons",{})
        errors=sum(result.get("read_diagnostic_counts",{}).get(k,0) for k in ("provider_property_read_error","provider_channel_read_error"))
        if errors and isinstance(raw_reasons,dict) and raw_reasons:
            try:
                from community_backend import PROVIDER_FAILURE_REASONS
            except ImportError:
                # Minimal HA/Demo container omits the optional provider.
                PROVIDER_FAILURE_REASONS=frozenset()
            reasons={k:v for k,v in raw_reasons.items() if k in PROVIDER_FAILURE_REASONS and type(v) is int and 1<=v<=10}
            # An inconsistent response cannot add phantom error reasons.
            if reasons and sum(reasons.values())==errors:
                result["provider_failure_reasons"]=reasons
        if "field_diagnostics" in diagnostic and "read_failure_category" not in result:
            fields=checked_field_diagnostics(diagnostic["field_diagnostics"],result.get("read_diagnostic_counts",{}),
                result.get("provider_failure_reasons",{}),result["kind"])
            if fields is not None:result["field_diagnostics"]=fields
        timing=diagnostic.get("timing_ms")
        if isinstance(timing,dict):result["provider_timing_ms"]=audit_timing(timing)
    for field in ("detected_operations","currently_verified_operations"):
        caps=data.get(field,{})
        if not isinstance(caps,dict):raise InvalidAuditResponse("Invalid capability result")
        if result["status"]=="reported":result[field]=sorted(set(caps)&set(OPERATIONS))
    if values:result["read_observation"]=audit_values(data.get("read_observation"))
    return result

def audit(link, offset=0, limit=5, room=None, *, batch=False, values=False, progress=None):
    """Bounded read-only compatibility report through the actual MCP client."""
    if type(offset) is not int or not 0 <= offset <= 10000 or type(limit) is not int or not 1 <= limit <= 5:
        raise LinkError("Audit page must contain 1–5 devices")
    if not isinstance(link.info, dict) or link.info.get("mode") != "read_only":
        raise LinkError("Audit requires the read-only token")
    gateway = link.info
    community=gateway.get("backend")=="community_cloud"
    if (batch or values) and gateway.get("backend")!="community_cloud":
        raise LinkError("--batch and --values require a read-only independent community gateway")
    if batch and gateway.get("client_id")!="owner":raise LinkError("Batch audit is limited to the owner read token; scoped clients use ordinary reads")
    audit_started=time.monotonic()
    report = {"version": gateway.get("version"), "backend": gateway.get("backend"),
              "simulation": gateway.get("simulated") is True, "scope": gateway.get("scope"),
              "offset": offset, "limit": limit, "enrolled_total": None,
              "matching_total": None, "next_offset": None, "devices": [],
              "physical_verification": False, "control_commands_sent": 0}
    if gateway.get("scope") == "awaiting_official_authorization":
        report["status"] = "awaiting_authorization"
        report["note"] = "MCP connection only; no home or device directory."
        return report
    rows = read_command(link, "devices", {"room": room} if room else {}).get("devices")
    if not isinstance(rows, list) or len(rows) > 10000:
        raise LinkError("Invalid device directory")
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] in ids:
            raise LinkError("Ambiguous enrolled device directory")
        ids.add(row["id"])
    report["enrolled_total"] = gateway.get("devices")
    report["matching_total"] = len(rows)
    report["next_offset"] = offset + limit if offset + limit < len(rows) else None
    counts = {"reported": 0, "unavailable": 0, "unknown": 0, "query_failed": 0}
    page=rows[offset:offset+limit]
    batch_timings={}
    chunk_timings={}
    def add_timing(target,timing):
        for k,v in timing.items():
            agg=target.setdefault(k,{"sum_ms":0,"samples":0})
            agg["sum_ms"]+=v;agg["samples"]+=1
    def failed(row,exc):
        result={"id":row["id"],"kind":row.get("kind") if row.get("kind") in ICON else "unknown",
                "status":"query_failed","detected_operations":[],"currently_verified_operations":[]}
        if community:
            # These failures are from the local link or reply validation, not
            # evidence that an upstream account expired or appliances went offline.
            result["read_reason"]="gateway_query_failed"
            result["read_failure_category"]=("gateway_reply_invalid" if isinstance(exc,(InvalidAuditResponse,ValueError,KeyError,TypeError,AttributeError)) else "gateway_read_failed")
        return result
    if batch:
        # Bounded chunks of two, serialized. Same exact page identities as
        # the ordinary directory; a changed/mismatched result fails closed.
        for i in range(0,len(page),2):
            chunk=page[i:i+2]; tick=time.monotonic()
            args={"offset":offset+i,"limit":len(chunk)}
            if room:args["room"]=room
            timing={}
            timing_source="missing"
            try:
                reply=read_command(link,"overview",args)
                returned=reply.get("devices")
                if (reply.get("total")!=len(rows) or not isinstance(returned,list) or
                    len(returned)!=len(chunk) or any(x.get("device",{}).get("id")!=r["id"] for x,r in zip(returned,chunk))):
                    raise InvalidAuditResponse("Snapshot page identity or size changed")
                records=[]
                for r,x in zip(chunk,returned):
                    if x.get("state") not in {"on","off","measurement","unknown","unavailable","offline"}:
                        raise InvalidAuditResponse("Unexpected community state")
                    status=("unknown" if x["state"]=="unknown" else "unavailable" if x["state"] in {"unavailable","offline"} else "reported")
                    # This independent backend cannot grant or detect write operations.
                    records.append(audit_record(r,{"device":x["device"],"read_status":status,"physical_verification":False,
                        "read_diagnostics":x.get("read_diagnostics",{}),"read_observation":x},values=values,community=community))
                if len(chunk)>1:
                    timing=audit_timing(reply.get("provider_batch_timing_ms"))
                    if timing:
                        timing_source="shared_session"
                        add_timing(batch_timings,timing)
                else:
                    # The gateway deliberately reads the final singleton via
                    # its ordinary per-device transaction; count it once in
                    # the all-chunk aggregate, not the shared-session aggregate.
                    timing=records[0].get("provider_timing_ms",{})
                    if timing:timing_source="single_device"
                add_timing(chunk_timings,timing)
            except (LinkError,ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
                records=[failed(r,exc) for r in chunk]
            elapsed=max(0,round((time.monotonic()-tick)*1000))
            # The duration belongs to the chunk, not to each row independently.
            report.setdefault("batch_elapsed_ms",[]).append(elapsed)
            report.setdefault("batch_chunks",[]).append({
                "size":len(chunk),"elapsed_ms":elapsed,"timing_source":timing_source,
                "provider_timing_ms":timing,
                "reported":sum(x["status"]=="reported" for x in records),
                "unknown":sum(x["status"]=="unknown" for x in records),
                "unavailable":sum(x["status"]=="unavailable" for x in records),
                "query_failed":sum(x["status"]=="query_failed" for x in records)})
            for result in records:
                counts[result["status"]]+=1;report["devices"].append(result)
            if progress:progress(len(report["devices"]),len(page),counts.copy())
    else:
        for row in page:
            row_started=time.monotonic()
            try:
                data=read_command(link,"compat",{"device_id":row["id"]})
                result=audit_record(row,data,values=values,community=community)
            except (LinkError,ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
                result=failed(row,exc)
            result["elapsed_ms"]=max(0,round((time.monotonic()-row_started)*1000))
            counts[result["status"]]+=1;report["devices"].append(result)
            if progress:progress(len(report["devices"]),len(page),counts.copy())
    if batch:
        report["provider_batch_timing_aggregate"]=batch_timings
        report["provider_chunk_timing_aggregate"]=chunk_timings
        report["provider_chunk_timing_coverage"]={
            "expected":len(report.get("batch_chunks",[])),
            "reported":sum(bool(x["provider_timing_ms"]) for x in report.get("batch_chunks",[])),
            "shared_expected":sum(x["size"]>1 for x in report.get("batch_chunks",[])),
            "shared_reported":sum(x["timing_source"]=="shared_session" for x in report.get("batch_chunks",[]))}

    timings={}
    for result in report["devices"]:
        for key,value in result.get("provider_timing_ms",{}).items():
            agg=timings.setdefault(key,{"sum_ms":0,"samples":0})
            agg["sum_ms"]+=value;agg["samples"]+=1
    report["provider_timing_aggregate"]=timings
    totals={}
    for row in report["devices"]:
        for key,value in row.get("read_diagnostic_counts",{}).items():
            totals[key]=totals.get(key,0)+value
    report["read_diagnostic_totals"]=totals
    reason_totals={}
    for row in report["devices"]:
        for key,value in row.get("provider_failure_reasons",{}).items():
            reason_totals[key]=reason_totals.get(key,0)+value
    report["provider_failure_reason_totals"]=reason_totals
    report["read_reason_totals"]={}
    for row in report["devices"]:
        reason=row.get("read_reason")
        if reason is not None:
            report["read_reason_totals"][reason]=report["read_reason_totals"].get(reason,0)+1
    if community:
        categories={}
        for row in report["devices"]:
            category=row.get("read_failure_category")
            if category is not None:categories[category]=categories.get(category,0)+1
        report["read_failure_category_counts"]=dict(sorted(categories.items()))
    report.update(status="page_checked", counts=counts, elapsed_ms=max(0,round((time.monotonic()-audit_started)*1000)),
                  all_page_reported=bool(report["devices"]) and counts["reported"]==len(report["devices"]),
                  note="State and capability reports only. Read-token permissions are not owner control permissions. Compare against the Mi Home app; unlisted devices and physical actions are not verified.")
    return report


def pretty_audit(report):
    if report["status"] == "awaiting_authorization":
        return "🔐 MCP 已连接，但暂无米家授权及设备目录。"
    counts=report["counts"]
    lines=["🧪 设备兼容性验收｜"+safe(report["backend"]),
           "📋 已登记筛选 "+safe(report["matching_total"])+" 台，本页 "+safe(len(report["devices"]))+" 台",
           "📡 有回执 "+safe(counts["reported"])+"｜不可用 "+safe(counts["unavailable"])+"｜未知 "+safe(counts["unknown"])+"｜失败 "+safe(counts["query_failed"])]
    for row in report["devices"]:
        lines.append("  "+safe(row["id"])+" · "+safe(row["status"])+" · 检测能力 "+safe(", ".join(row["detected_operations"]) or "无"))
        if "read_observation" in row:
            lines.append("    🔎 "+safe(row["read_observation"]))
    if report.get("provider_failure_reason_totals"):
        labels={"reported_device_offline":"上游报告离线","reported_device_offline_or_missing":"上游报告离线或不存在",
                "reported_device_missing":"上游未找到设备","reported_description_missing":"上游缺设备描述",
                "reported_service_missing":"上游未找到服务","reported_property_missing":"上游未找到属性",
                "reported_property_unreadable":"上游属性不可读","reported_timeout":"上游超时",
                "reported_permission_denied":"上游权限不足","reported_authorization_error":"上游授权异常",
                "reported_service_unavailable":"上游服务不可用","reported_device_state_restriction":"上游状态限制",
                "reported_invalid_request_parameters":"上游报告请求参数无效",
                "reported_insufficient_resources":"上游报告资源不足","reported_internal_error":"上游报告内部错误",
                "reported_invalid_message_format":"上游报告消息格式无效","reported_invalid_certificate":"上游报告证书无效",
                "reported_feature_unavailable":"上游报告功能不可用","reported_invalid_id":"上游报告 ID 无效",
                "reported_property_value_error":"上游报告属性值错误",
                "unclassified":"原因未分类"}
        reasons=report["provider_failure_reason_totals"]
        lines.append("  🧭 上游错误原因（属性次数，非设备状态确认）：")
        lines.extend("     "+labels[key]+" "+safe(reasons[key]) for key in labels if key in reasons)
    if report.get("read_failure_category_counts"):
        lines.append("  🛠️ 读取失败分类（受影响设备行数，非失败事件数）：")
        lines.extend("     "+safe(key)+" "+safe(value) for key,value in sorted(report["read_failure_category_counts"].items()))
    if report["next_offset"] is not None:
        lines.append("➡️ 下一页 --offset "+safe(report["next_offset"]))
    lines.append("🔒 仅只读核验；未发送家电命令，未验证物理功能。")
    return "\n".join(lines)

class ManualControlLink(ReadLink):
    """Only for foreground terminal confirmation. Never available to stdio bridge."""
    def check_manual(self):
        init=self.rpc("initialize",{"protocolVersion":VERSIONS[0],"capabilities":{},"clientInfo":{"name":"MHomeBento-terminal","version":VERSION}})
        if init.get("protocolVersion") not in VERSIONS or init.get("serverInfo",{}).get("name")!="MHomeBento":
            raise LinkError("Endpoint is not MHomeBento")
        self.protocol=init["protocolVersion"]
        self.send({"jsonrpc":"2.0","method":"notifications/initialized"})
        info=self.decode_tool(self.remote_tool("get_gateway_info"))
        local_experimental=(info.get("scope")=="experimental_mi_home" and info.get("backend")=="miot_lan")
        if info.get("mode")!="control" or not (info.get("scope") in {"xiaomi_home_only","simulation"} or local_experimental):
            raise LinkError("Manual control requires the separately authorized control token and a supported owner-approved backend")
        tools=self.rpc("tools/list").get("tools",[])
        if not any(isinstance(x,dict) and x.get("name")=="set_device" for x in tools):
            raise LinkError("Gateway has no authorized set_device")
        return info
    def control_once(self,device,operation,value,confirm):
        self.check_manual()
        report=self.decode_tool(self.remote_tool("get_device_compatibility",{"device_id":device}))
        target=report.get("device",{})
        cap=report.get("currently_verified_operations",{}).get(operation)
        if target.get("id")!=device or report.get("read_status")!="reported" or not isinstance(cap,dict):
            raise LinkError("Exact device/operation not currently verified; no action")
        if cap.get("type")=="boolean":
            valid=type(value) is bool and ("const" not in cap or value is cap["const"])
        elif cap.get("type")=="integer":
            valid=type(value) is int and cap["minimum"]<=value<=cap["maximum"] and not (value-cap["minimum"])%cap.get("step",1)
        else:valid=False
        if not valid:raise LinkError("Value outside verified device constraints; no action")
        prompt=f"⚠️ {safe(target.get('room'))} / {safe(target.get('name'))} [{safe(device)}] · {safe(operation)} = {safe(value)}"
        if not confirm(prompt):return {"status":"cancelled","message":"No command sent"}
        # Do not retry, even on transport error. Gateway revalidates identity and current capability.
        return self.decode_tool(self.rpc("tools/call",{"name":"set_device","arguments":{"device_id":device,"operation":operation,"value":value}}))

    def batch_once(self,actions,confirm):
        self.check_manual()
        if not isinstance(actions,list) or not 1<=len(actions)<=5:raise LinkError("Batch needs 1–5 exact actions")
        # The gateway performs full target/capability checks; the response is compared
        # to the requested values before presenting a human confirmation.
        preview=self.decode_tool(self.rpc("tools/call",{"name":"preview_batch","arguments":{"actions":actions}}))
        rows=preview.get("actions")
        ticket=preview.get("preview_id")
        if not isinstance(rows,list) or len(rows)!=len(actions) or not isinstance(ticket,str):
            raise LinkError("Invalid batch preview")
        requested=[{k:a[k] for k in ("device_id","operation","value")} for a in actions]
        actual=[{k:a[k] for k in ("device_id","operation","value")} for a in rows]
        if json.dumps(actual,sort_keys=True)!=json.dumps(requested,sort_keys=True):raise LinkError("Batch preview differs from the request")
        lines=["⚠️ 批量操作预览，仅普通灯具/风扇："]
        for a in actual:lines.append("  "+safe(a["device_id"])+" · "+safe(a["operation"])+" = "+safe(a["value"]))
        if not confirm("\n".join(lines)):return {"status":"cancelled","message":"No command sent"}
        return self.decode_tool(self.rpc("tools/call",{"name":"run_batch","arguments":{"preview_id":ticket}}))

def menu_layout(control_available=False):
    """Presentation only: stable menu numbers, no escape sequences or hidden control."""
    sections = [
        "",
        "━━━━━━━━━━ 🏠 MHomeBento ━━━━━━━━━━",
        "  🌐 家庭空间  /  HOME",
        "  1 🏡 房间       2 🎛️ 设备",
        "  7 🧭 房间概览   10 📊 全屋状态",
        "",
        "  📡 设备诊断  /  DEVICES",
        "  3 📡 状态       4 🧩 能力",
        "  6 🪪 型号       8 📜 历史",
        "",
        "  🔐 场景与认证  /  ACCESS",
        "  5 🎬 场景       9 🔑 认证",
    ]
    if control_available:
        sections.append("  11 🛡️ 手动控制（需本人确认）")
    else:
        sections.append("  🔒 当前为只读菜单")
    sections += ["  0 🚪 退出", "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"]
    return "\n".join(sections)

def menu(link, control_link=None):
    if not sys.stdin.isatty():raise LinkError("Interactive menu requires a terminal; use a read subcommand instead")
    print(pretty("home",read_command(link,"home",{})))
    if link.info and link.info.get("scope")=="awaiting_official_authorization":
        print(pretty("auth",read_command(link,"auth",{})))
        return
    while True:
        print(menu_layout(bool(control_link)))
        choice=input("选择：").strip()
        if choice=="0":return
        if choice=="11" and control_link:
            try:
                device=input("精确设备 ID：").strip()
                report=control_link.decode_tool(control_link.remote_tool("get_device_compatibility",{"device_id":device}))
                caps=report.get("currently_verified_operations",{})
                if not isinstance(caps,dict) or not caps:
                    print("🛑 当前无可验证控制能力。");continue
                print("可选操作："+safe(", ".join(caps)))
                operation=input("精确操作：").strip()
                if operation not in caps:raise LinkError("Unknown or unauthorized operation")
                value=json.loads(input("值（JSON true/false 或整数）："))
                result=control_link.control_once(device,operation,value,lambda prompt:(print(prompt),input("确认执行请输入 YES：").strip()=="YES")[1])
                print("🔎 "+safe(result.get("status","uncertain")))
            except (LinkError,ValueError,KeyError,TypeError):
                print("⚠️ 请求失败或结果不确定；请检查实际状态，不自动重试。")
            continue
        cmd={"1":"rooms","2":"devices","3":"state","4":"compat","5":"scenes","6":"profile","7":"room","8":"history","9":"auth","10":"overview"}.get(choice)
        if not cmd:print("请选择有效菜单项");continue
        args={}
        if cmd=="devices":
            room=input("房间（回车全部）：").strip()
            if room:args["room"]=room
        if cmd in {"state","compat","profile","history"}:args["device_id"]=input("精确设备 ID：").strip()
        if cmd=="room":args["room"]=input("精确房间名：").strip()
        if cmd=="overview":
            room=input("房间（回车全部）：").strip()
            if room:args["room"]=room
            off=input("分页偏移（回车为0）：").strip()
            if off:
                if not off.isdigit():print("无效偏移");continue
                args["offset"]=int(off)
        try:print(pretty(cmd,read_command(link,cmd,args)))
        except LinkError:print("⚠️ 读取失败，请检查设备或网关；没有发送控制命令。")

def main():
    p=argparse.ArgumentParser(description="🏠 MHomeBento · 米家终端（默认只读）")
    p.add_argument("--url",default="http://127.0.0.1:9271/mcp")
    p.add_argument("--token-file",type=Path,default=Path("./config/read.token"))
    p.add_argument("--json",action="store_true",help="机器可读输出；菜单除外")
    sub=p.add_subparsers(dest="command",required=True)
    for name in ("home","rooms","scenes","auth"):sub.add_parser(name)
    menu_parser=sub.add_parser("menu")
    menu_parser.add_argument("--control-token-file",type=Path,help="Optional, owner-approved foreground manual control")
    audit_parser=sub.add_parser("audit",help="只读分页验收设备回执与可检测能力")
    audit_parser.add_argument("--progress",action="store_true",help="只在 stderr 输出每批已完成数量与回执统计，不含设备身份");audit_parser.add_argument("--batch",action="store_true",help="独立社区后端有界双设备查询（仍逐台核对目录）");audit_parser.add_argument("--values",action="store_true",help="本地私有验收已核实读值，分享前脱敏");audit_parser.add_argument("--room");audit_parser.add_argument("--offset",type=int,default=0);audit_parser.add_argument("--limit",type=int,default=5)
    overview=sub.add_parser("overview")
    overview.add_argument("--room");overview.add_argument("--offset",type=int,default=0);overview.add_argument("--limit",type=int,default=5)
    d=sub.add_parser("devices");d.add_argument("--room");d.add_argument("--name");d.add_argument("--kind",choices=sorted(ICON))
    for name in ("state","compat","profile"):sub.add_parser(name).add_argument("device")
    room=sub.add_parser("room");room.add_argument("room");room.add_argument("--offset",type=int,default=0);room.add_argument("--limit",type=int,default=5)
    hist=sub.add_parser("history");hist.add_argument("device");hist.add_argument("--limit",type=int,default=20)
    s=sub.add_parser("set",help="仅现场用户手动控制；单独控制凭证、终端确认")
    s.add_argument("device");s.add_argument("operation",choices=OPERATIONS);s.add_argument("value",help="JSON boolean or integer")
    s.add_argument("--control-token-file",type=Path,required=True)
    b=sub.add_parser("batch",help="Foreground-only exact action list with preview and confirmation")
    b.add_argument("--actions-file",required=True,type=Path);b.add_argument("--control-token-file",type=Path,required=True)
    a=p.parse_args()
    try:
        if a.command in {"set","batch"}:
            if not sys.stdin.isatty() or not sys.stdout.isatty():raise LinkError("Manual control requires an interactive terminal; no automatic confirmation")
            link=ManualControlLink(a.url,a.control_token_file)
            def confirm(prompt):
                print(prompt);return input("确认执行请输入 YES：").strip()=="YES"
            if a.command=="batch":
                if a.actions_file.stat().st_size>16384:raise LinkError("Action file too large")
                actions=json.loads(a.actions_file.read_text(encoding="utf-8"))
                result=link.batch_once(actions,confirm)
            else:
                value=json.loads(a.value)
                if type(value) not in {bool,int}:raise LinkError("Use JSON true/false or an integer")
                result=link.control_once(a.device,a.operation,value,confirm)
            print(json.dumps(result,ensure_ascii=False,allow_nan=False))
            return 0 if result.get("status") in {"state_matches","all_reported_states_match","cancelled"} else 1
        link=ReadLink(a.url,a.token_file);link.check()
        if a.command=="menu":
            control=None
            if a.control_token_file:
                if not sys.stdin.isatty() or not sys.stdout.isatty():raise LinkError("Manual menu requires an interactive terminal")
                control=ManualControlLink(a.url,a.control_token_file)
                control.check_manual()
            menu(link,control);return 0
        if a.command=="audit":
            def page_progress(done,total,counts):
                print(f"📡 回执进度 {done}/{total} · 已报告 {counts['reported']} · 未知 {counts['unknown']} · 不可用 {counts['unavailable']} · 失败 {counts['query_failed']}",file=sys.stderr,flush=True)
            result=audit(link,a.offset,a.limit,a.room,batch=a.batch,values=a.values,progress=page_progress if a.progress else None)
            print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2) if a.json else pretty_audit(result))
            return 0 if result.get("all_page_reported") else 1
        args={}
        if a.command=="devices":args={k:v for k,v in (("room",a.room),("name",a.name),("kind",a.kind)) if v}
        if a.command in {"state","compat","profile","history"}:args["device_id"]=a.device
        if a.command=="history":args["limit"]=a.limit
        if a.command=="room":args={"room":a.room,"offset":a.offset,"limit":a.limit}
        if a.command=="overview":args={"offset":a.offset,"limit":a.limit,**({"room":a.room} if a.room else {})}
        result=read_command(link,a.command,args)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2) if a.json else pretty(a.command,result))
        return 0
    except (LinkError,ValueError,KeyError,TypeError,AttributeError,OSError,EOFError):
        # A failure after dispatch can be uncertain; never retry automatically.
        print("❌ 请求失败或结果不确定。检查网关、授权及设备实际状态；不要自动重试。",file=sys.stderr)
        return 1

if __name__=="__main__":sys.exit(main())
