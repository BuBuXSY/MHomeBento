#!/usr/bin/env python3
"""Owner-local favorites, aliases and historical daily review; strictly offline.

A sidecar never changes gateway configuration, permissions, credentials or
appliances. Audit/record inputs are owner-supplied historical evidence, not a
live cache, proof of freshness, or independently verified physical state.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import unicodedata

from maintenance import (MaintenanceError, file_open, fd_signature, file_signature,
                         new_file, no_links, safe_rel)
from private_files import PrivateFileError, verify_private
from mhomebento import DOMAINS, ID_RE

SCHEMA = "mhomebento-local-daily-profile-v1"
MAX_CONFIG = 1024 * 1024
MAX_PROFILE = 128 * 1024
MAX_PAGE = 2 * 1024 * 1024
MAX_PAGES = 500
MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_DEVICES = 500
MAX_ALIASES = 500
BACKENDS = {"demo":"simulation", "ha":"xiaomi_home_only",
            "miot_lan":"experimental_mi_home", "mijia_cloud":"experimental_mi_home",
            "community_cloud":"experimental_mi_home", "standalone":"awaiting_official_authorization"}
STATUS = frozenset({"reported", "unavailable", "unknown", "query_failed"})
REVIEW_STATES = ("reported", "directory_reported_offline", "other_unavailable",
                 "unknown", "query_failed", "unsampled")
FILTER_RULES = {
    "water-dispenser": ("filter_life_percent", 100, 20, "low_reported_filter_percentage"),
    "air-purifier": ("filter_life_percent", 100, 20, "low_reported_filter_percentage"),
    "pet-drinking-fountain": ("filter_remaining_days", 36500, 7, "low_reported_filter_days"),
}
VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")


class DailyError(ValueError):
    """Fixed local diagnostic, never raw private input."""


def require(ok, message="Invalid or inconsistent local profile evidence"):
    if not ok:
        raise DailyError(message)


def local_path(path):
    p = Path(path)
    require(p.is_absolute() and p != p.parent and ".." not in p.parts
            and not str(p).startswith(("//", "\\\\"))
            and (os.name != "nt" or ":" not in str(p)[2:]),
            "Use an absolute local physical private file path")
    no_links(p)
    require(p.parent.resolve(strict=True) == p.parent,
            "Use an absolute local physical private directory")
    verify_private(p.parent, directory=True)
    return p


def read_private(path, max_bytes):
    p = local_path(path)
    verify_private(p)
    f, sig = file_open(p)
    with f:
        raw = f.read(max_bytes + 1)
        require(len(raw) <= max_bytes and fd_signature(f.fileno()) == sig,
                "Private input is too large or changed while reading")
    require(file_signature(p) == sig, "Private input changed while reading")
    verify_private(p)
    return p, raw


def pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def nonfinite(_):
    raise DailyError("Nonfinite JSON value")


def read_json(raw):
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=nonfinite)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise DailyError("Invalid private JSON object") from None
    require(isinstance(obj, dict))
    return obj


def is_id(value):
    return isinstance(value, str) and ID_RE.fullmatch(value) is not None


def local_label(value, max_chars=120):
    return (isinstance(value, str) and 1 <= len(value) <= max_chars and
            bool(value.strip()) and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
                                              for c in value))


def canonical(value):
    # Compatibility normalization plus casefold and collapsed ASCII spaces;
    # no substring matching or automatic targeting.
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def alias_key(label):
    require(local_label(label, 64) and label == label.strip(), "Invalid alias label")
    normalized = unicodedata.normalize("NFKC", label)
    require(1 <= len(normalized) <= 64 and normalized == normalized.strip()
            and all(c in {" ", "-", "_"} or unicodedata.category(c)[0] in {"L", "M", "N"}
                    for c in normalized), "Alias must contain letters, numbers, spaces, - or _")
    result = canonical(label)
    require(1 <= len(result) <= 96, "Invalid normalized alias")
    return result


def load_config(path):
    p, raw = read_private(path, MAX_CONFIG)
    cfg = read_json(raw)
    mode = cfg.get("backend")
    rows = cfg.get("devices")
    require(isinstance(mode, str) and mode in BACKENDS and isinstance(rows, list)
            and len(rows) <= MAX_DEVICES and type(cfg.get("allow_writes")) is bool,
            "Invalid configured enrollment")
    require(mode != "standalone" or not rows, "Standalone has no enrolled devices")
    if mode in {"miot_lan", "community_cloud", "mijia_cloud"}:
        require(cfg.get("experimental_mi_home") is True, "Experimental backend requires explicit opt-in")
    if mode in {"community_cloud", "mijia_cloud", "standalone"}:
        require(cfg["allow_writes"] is False, "Read-only backend configuration required")
    devices = {}
    targets = set()
    reserved = set()
    for row in rows:
        require(isinstance(row, dict), "Invalid enrolled device")
        ident, kind, name, room = (row.get(k) for k in ("id", "kind", "name", "room"))
        require(is_id(ident) and ident not in devices and isinstance(kind, str)
                and kind in DOMAINS and local_label(name) and local_label(room),
                "Invalid or duplicate enrolled device")
        key = {"ha":"entity_id", "miot_lan":"ip", "community_cloud":"community_did",
               "mijia_cloud":"cloud_did"}.get(mode)
        target = row.get(key) if key else ident
        require(isinstance(target, str) and bool(target.strip()) and target not in targets,
                "Invalid or duplicate configured backend device identity")
        targets.add(target)
        category = row.get("category")
        # No upstream identifiers or credential references are retained in the
        # presentation model. Category is used only for named filter rules.
        devices[ident] = {"id":ident, "kind":kind, "name":name, "room":room,
                          "category":category if isinstance(category, str) and category in FILTER_RULES else None}
        reserved.update(map(canonical, (ident, name, room)))
    return {"path":p, "digest":hashlib.sha256(raw).hexdigest(), "mode":mode,
            "devices":devices, "reserved":reserved}


def empty_profile(config):
    return {"schema":SCHEMA, "config_sha256":config["digest"], "aliases":[], "favorites":[]}


def validate_profile(profile, config):
    require(isinstance(profile, dict) and set(profile) == {"schema", "config_sha256", "aliases", "favorites"}
            and profile["schema"] == SCHEMA, "Invalid owner-local profile")
    require(profile["config_sha256"] == config["digest"],
            "Profile is bound to a different or changed configuration; review a fresh profile")
    aliases, favorites = profile["aliases"], profile["favorites"]
    require(isinstance(aliases, list) and len(aliases) <= MAX_ALIASES and
            isinstance(favorites, list) and len(favorites) <= MAX_DEVICES,
            "Invalid owner-local profile")
    seen = set()
    for alias in aliases:
        require(isinstance(alias, dict) and set(alias) == {"label", "device_id"}
                and is_id(alias["device_id"]) and alias["device_id"] in config["devices"],
                "Alias must refer to an exact enrolled ID")
        key = alias_key(alias["label"])
        require(key not in seen and key not in config["reserved"],
                "Alias collides with another alias or configured ID/name/room")
        seen.add(key)
    require(all(is_id(x) and x in config["devices"] for x in favorites)
            and len(favorites) == len(set(favorites)), "Favorites must be distinct exact enrolled IDs")
    return profile


def profile_path(path, config):
    # Reject a destination outside the selected household directory before
    # touching unrelated path metadata (including Windows ACL checks).
    p = Path(path)
    require(p.parent == config["path"].parent and p.name.endswith(".profile.json")
            and p != config["path"],
            "Choose a .profile.json sibling in the same private config directory")
    safe_rel(p.name)
    return local_path(p)


def load_profile(path, config):
    if path is None:
        return empty_profile(config)
    p = profile_path(path, config)
    _, raw = read_private(p, MAX_PROFILE)
    return validate_profile(read_json(raw), config)


def edit_profile(config, old, additions=(), removals=(), favorite=(), unfavorite=()):
    aliases = {alias_key(a["label"]):dict(a) for a in old["aliases"]}
    favorite_set = set(old["favorites"])
    edits = set()
    for label in removals:
        key = alias_key(label)
        require(key in aliases and key not in edits, "Unknown or repeated alias removal")
        edits.add(key)
        del aliases[key]
    for label, ident in additions:
        key = alias_key(label)
        require(key not in aliases and key not in edits,
                "Alias already exists or multiple edits target it")
        edits.add(key)
        require(is_id(ident) and ident in config["devices"], "Alias must refer to an exact enrolled ID")
        aliases[key] = {"label":label, "device_id":ident}
    edits = set()
    for ident in unfavorite:
        require(is_id(ident) and ident in favorite_set and ident not in edits,
                "Unknown or repeated favorite removal")
        edits.add(ident)
        favorite_set.remove(ident)
    for ident in favorite:
        require(is_id(ident) and ident in config["devices"] and ident not in favorite_set
                and ident not in edits, "Favorite already exists, is unknown or repeated")
        edits.add(ident)
        favorite_set.add(ident)
    new = {"schema":SCHEMA, "config_sha256":config["digest"],
           "aliases":[aliases[key] for key in sorted(aliases)], "favorites":sorted(favorite_set)}
    return validate_profile(new, config)


def save_profile(path, config, profile):
    p = profile_path(path, config)
    require(not p.exists(), "Profile output already exists; choose a new sibling")
    # Catch a changed configuration, never alter it or follow any credential
    # reference. Sidecar hash is intentionally not returned by the CLI.
    require(load_config(config["path"])["digest"] == config["digest"],
            "Configuration changed; review again")
    payload = (json.dumps(profile, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    require(len(payload) <= MAX_PROFILE, "Profile exceeds size limit")
    with new_file(p) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    verify_private(p)


def resolve_alias(config, profile, label):
    key = alias_key(label)
    matches = [a["device_id"] for a in profile["aliases"] if alias_key(a["label"]) == key]
    require(len(matches) == 1, "Exact alias not found; no device selected")
    return {"device_id":matches[0], "source":"owner_local_alias_only", "resolved":True,
            "gateway_access_verified":False, "physical_verification":False, "control_commands_sent":0}


def private_alias_display(config, profile):
    aliases = {i: [] for i in config["devices"]}
    for a in profile["aliases"]:
        aliases[a["device_id"]].append(a["label"])
    return aliases


def report_flags():
    return {"source":"owner_supplied_local_evidence", "gateway_access_verified":False,
            "source_authenticity_verified":False, "physical_verification":False,
            "control_commands_sent":0, "gateway_configuration_changed":False,
            "authorization_changed":False, "network_calls":0}


def profile_report(config, profile, saved, show):
    out = {"status":"new_private_profile_created" if saved else "profile_preview",
           "enrolled_total":len(config["devices"]), "alias_count":len(profile["aliases"]),
           "favorite_count":len(profile["favorites"]), "local_labels_included":show, **report_flags()}
    if show:
        out["private_aliases"] = profile["aliases"]
        out["private_favorites"] = profile["favorites"]
    return out


def number(value, hi):
    return type(value) in (int, float) and 0 <= value <= hi and math.isfinite(value)


def page_status(row, mode):
    status, reason = row["status"], row.get("read_reason")
    if reason == "directory_reported_offline":
        require(status == "unavailable" and mode == "community_cloud", "Inconsistent reported-offline evidence")
        return "directory_reported_offline"
    return "other_unavailable" if status == "unavailable" else status


def filter_review(cfg_row, row, mode):
    # A typed receipt is required for exact unit-bearing community
    # audit fields. Do not use ambiguous filter_life/filter_life_remaining,
    # infer a percentage from other units, or extrapolate from missing values.
    rule = FILTER_RULES.get(cfg_row["category"])
    expected_kind="fan" if cfg_row["category"]=="air-purifier" else "sensor"
    if mode != "community_cloud" or rule is None or cfg_row["kind"] != expected_kind:
        return "not_a_supported_filter_candidate", None
    field, hi, threshold, label = rule
    obs = row.get("read_observation")
    fields = row.get("field_diagnostics")
    entry = fields.get(field) if isinstance(fields, dict) else None
    attrs = obs.get("attributes") if isinstance(obs, dict) and obs.get("state") in (
        {"measurement","on","off"} if cfg_row["category"]=="air-purifier" else {"measurement"}) else None
    counts = row.get("read_diagnostic_counts")
    if (row["status"] != "reported" or row.get("read_reason") != "reported"
            or not isinstance(attrs, dict) or not isinstance(entry, dict)
            or entry != {"status":"valid_property_value"}
            or not isinstance(counts, dict) or type(counts.get("valid_property_value")) is not int
            or not 1 <= counts["valid_property_value"] <= 10 or not number(attrs.get(field), hi)):
        return "filter_value_not_verified_in_snapshot", None
    if attrs[field] <= threshold:
        return "typed_filter_value_reported", label
    return "typed_filter_value_reported", None


def audit_pages(config, paths):
    require(len(paths) <= MAX_PAGES, "Too many audit pages")
    rows, offsets, total_bytes = {}, set(), 0
    order = list(config["devices"])
    expected = len(order)
    mode = config["mode"]
    version = None
    for path in paths:
        _, raw = read_private(path, MAX_PAGE)
        total_bytes += len(raw)
        require(total_bytes <= MAX_INPUT_BYTES, "Audit input byte limit exceeded")
        page = read_json(raw)
        # Only complete-enrollment, owner read-only audit scope is accepted.
        # Partial pages are fine; each exact configured offset and kind must
        # match. This avoids silently joining filtered room pages or snapshots.
        require(page.get("status") == "page_checked"
                and page.get("backend") == mode and mode != "standalone"
                and page.get("scope") == BACKENDS[mode]
                and page.get("simulation") is (mode == "demo")
                and page.get("physical_verification") is False
                and type(page.get("control_commands_sent")) is int and page["control_commands_sent"] == 0
                and type(page.get("enrolled_total")) is int and type(page.get("matching_total")) is int
                and page["enrolled_total"] == expected and page["matching_total"] == expected,
                "Audit must match the complete configured enrollment and backend")
        v = page.get("version")
        require(isinstance(v, str) and VERSION.fullmatch(v) and (version is None or version == v),
                "Audit versions must agree")
        version = v
        off, limit, page_rows = (page.get(k) for k in ("offset", "limit", "devices"))
        require(type(off) is int and 0 <= off <= expected and type(limit) is int
                and 1 <= limit <= 5 and isinstance(page_rows, list)
                and len(page_rows) == min(limit, expected - off),
                "Invalid audit page range")
        nxt = page.get("next_offset")
        end = off + len(page_rows)
        require((nxt is None if end == expected else type(nxt) is int and nxt == end),
                "Inconsistent audit pagination")
        require(off not in offsets and not any(i in offsets for i in range(off, end)),
                "Repeated or overlapping audit page")
        offsets.update(range(off, end))
        offsets.add(off)  # empty end page may appear only once
        for i, row in enumerate(page_rows, start=off):
            require(isinstance(row, dict) and row.get("id") == order[i]
                    and row.get("kind") == config["devices"][order[i]]["kind"]
                    and isinstance(row.get("status"), str) and row["status"] in STATUS,
                    "Audit row does not match exact configured ID/order/kind")
            ident = row["id"]
            require(ident not in rows, "Duplicate audited device")
            state = page_status(row, mode)
            f_status, alert = filter_review(config["devices"][ident], row, mode)
            # Don't retain the actual raw read values, raw errors or IDs in output.
            rows[ident] = (state, f_status, alert)
    return rows, version


def watch_summary(path):
    if path is None:
        return None
    # existing history archives are anonymous; they cannot be correlated to
    # enrollment or used to infer device counts or current device state.
    from event_history import MAX_BYTES, review, HistoryError
    _, raw = read_private(path, MAX_BYTES)
    try:
        events = review(raw)
    except HistoryError:
        raise DailyError("Invalid anonymous watcher archive") from None
    groups = {}
    for simulated, label in ((True, "simulation"), (False, "non_simulated_report")):
        items = [r for r in events if r["simulated"] is simulated]
        transition = Counter(r["state"] for r in items if r["event"] == "state_change"
                             and r["state"] in {"offline", "unavailable"})
        groups[label] = {"events":len(items),
                         "into_reported_offline_events":transition.get("offline", 0),
                         "into_unavailable_events":transition.get("unavailable", 0),
                         "watch_not_ready_events":sum(r["event"] == "watch_health" and
                                                      r.get("transition") == "not_ready" for r in items)}
    return {"groups":groups, "same_device_correspondence_inferred":False,
            "current_state_inferred":False, "source_authenticity_verified":False}


def owner_stamp(value):
    if value is None:
        return None
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value),
            "Capture label must be UTC YYYY-MM-DDTHH:MM:SSZ")
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise DailyError("Invalid UTC capture label") from None
    require(timestamp <= datetime.now(timezone.utc), "Capture label cannot be in the future")
    return value


def summarize(config, profile, rows, version, *, room=None, favorites_only=False,
              show=False, stamp=None, watch=None):
    devices = config["devices"]
    aliases = private_alias_display(config, profile)
    favorites = set(profile["favorites"])
    require(room is None or room in {d["room"] for d in devices.values()},
            "Exact configured room not found")
    selected = [d for d in devices.values() if (room is None or d["room"] == room)
                and (not favorites_only or d["id"] in favorites)]
    rooms = []
    total_states = Counter({s:0 for s in REVIEW_STATES})
    total_alerts = Counter()
    total_filters = Counter()
    all_selected = len(selected)
    for i, label in enumerate(sorted({d["room"] for d in selected}), start=1):
        section = [d for d in selected if d["room"] == label]
        states, alerts, filters, kinds = Counter({s:0 for s in REVIEW_STATES}), Counter(), Counter(), Counter()
        private_cards = []
        for d in section:
            ident = d["id"]
            state, fs, alert = rows.get(ident, (
                "unsampled", "filter_value_not_verified_in_snapshot"
                if config["mode"] == "community_cloud" and d["category"] and d["kind"] == "sensor"
                else "not_a_supported_filter_candidate", None))
            states[state] += 1
            kinds[d["kind"]] += 1
            if fs != "not_a_supported_filter_candidate":
                filters[fs] += 1
            flags = []
            if state == "directory_reported_offline":
                flags.append("directory_reported_offline")
            if alert:
                flags.append(alert)
            alerts.update(flags)
            if show:
                private_cards.append({"id":ident, "name":d["name"], "kind":d["kind"],
                                      "favorite":ident in favorites, "aliases":aliases[ident],
                                      "historical_status":state, "review_flags":flags})
        group = {"room_number":i, "enrolled":len(section),
                 "favorites":sum(d["id"] in favorites for d in section),
                 "counts":dict(states), "by_kind":dict(sorted(kinds.items())),
                 "historical_review_flags":dict(sorted(alerts.items())),
                 "filter_evidence":dict(sorted(filters.items()))}
        if show:
            group["private_room_label"] = label
            group["private_devices"] = private_cards
        rooms.append(group)
        total_states.update(states)
        total_alerts.update(alerts)
        total_filters.update(filters)
    result = {"status":"offline_review_ready", "backend":config["mode"],
              "simulation":config["mode"] == "demo", "audit_version":version,
              "configured_enrolled_total":len(devices), "audited_total":len(rows),
              "full_enrollment_sampled":len(rows) == len(devices) and version is not None,
              "selected_total":all_selected, "selected_favorites":favorites_only,
              "selected_counts":dict(total_states), "rooms":rooms,
              "historical_review_flags":dict(sorted(total_alerts.items())),
              "filter_evidence":dict(sorted(total_filters.items())),
              "owner_supplied_capture_utc":stamp, "freshness_verified":False,
              "current_state_inferred":False, "local_labels_included":show,
              "watch_history":watch, **report_flags()}
    return result


def pretty(out):
    if "selected_counts" not in out:
        if out.get("resolved"):
            return "🔎 已找到本地别名 / Local alias → " + out["device_id"] + "\n🔒 非授权，未连接网关。"
        return ("⭐ MHomeBento · 本地收藏与别名 / Local favorites & aliases\n"
                f"📦 {out['enrolled_total']} · aliases {out['alias_count']} · favorites {out['favorite_count']}\n"
                + ("✅ 已写入新私有侧车 / New private sidecar" if out["status"] == "new_private_profile_created"
                   else "👀 仅预览，未写文件 / Preview only")
                + ("\n" + json.dumps({k:out[k] for k in ("private_aliases","private_favorites")},ensure_ascii=False)
                   if out["local_labels_included"] else ""))
    lines = ["🏠 MHomeBento · 本地日常复核 / Local daily review",
             ("🧪 模拟 / Simulation" if out["simulation"] else "📋 历史报告 / Historical reports"),
             f"📊 已采样 / Sampled {out['audited_total']}/{out['configured_enrolled_total']}"]
    if out["owner_supplied_capture_utc"]:
        lines.append("🕒 UTC (owner label): " + out["owner_supplied_capture_utc"])
    for r in out["rooms"]:
        lines.append(f"\n🏡 {r.get('private_room_label', 'Room '+str(r['room_number']))} · {r['enrolled']} · ⭐{r['favorites']}")
        lines.append("  "+ " | ".join(f"{k} {v}" for k, v in r["counts"].items()))
        for k, n in r["historical_review_flags"].items():
            lines.append(f"  ⚠️ {k}: {n}")
        if out["local_labels_included"]:
            for d in r["private_devices"]:
                lines.append(f"  {'⭐ ' if d['favorite'] else ''}{d['name']} [{d['id']}] · {d['historical_status']}"
                             + (" · aliases " + ", ".join(d["aliases"]) if d["aliases"] else "")
                             + (" · ⚠️ " + ", ".join(d["review_flags"]) if d["review_flags"] else ""))
    if out["watch_history"]:
        lines.append("\n📜 观察器历史事件（非设备数量） / Watch events (not devices)")
        for mode, group in out["watch_history"]["groups"].items():
            lines.append("  "+mode+" · "+" | ".join(f"{k} {v}" for k,v in group.items()))
    lines.append("\n🔒 离线历史证据，不证明当前设备状态、在线或物理执行。")
    lines.append("Offline historical evidence only; no current-state or physical verification.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    cmds = parser.add_subparsers(dest="command", required=True)
    edit = cmds.add_parser("profile", help="preview local aliases/favorites; optionally write a new private sidecar")
    resolve = cmds.add_parser("resolve", help="resolve one exact alias locally, never grant access or send a request")
    review = cmds.add_parser("summary", help="summarize owner-provided historical audit pages and optionally an anonymous watch archive")
    for sub in (edit, resolve, review):
        sub.add_argument("--config", required=True, type=Path, help="absolute owner-private config.json")
        sub.add_argument("--profile", required=sub is resolve, type=Path, help="existing .profile.json sibling")
    edit.add_argument("--alias", nargs=2, action="append", default=[], metavar=("LABEL", "EXACT_ID"))
    edit.add_argument("--remove-alias", action="append", default=[])
    edit.add_argument("--favorite", action="append", default=[], metavar="EXACT_ID")
    edit.add_argument("--unfavorite", action="append", default=[], metavar="EXACT_ID")
    edit.add_argument("--output", type=Path, help="explicit new private .profile.json sibling; default preview only")
    edit.add_argument("--show-private-labels", action="store_true", help="include local aliases and IDs; do not share output")
    resolve.add_argument("--alias", required=True)
    review.add_argument("--audit", action="append", type=Path, default=[], help="repeat for private unfiltered audit pages")
    review.add_argument("--watch-history", type=Path, help="optional anonymous event_history archive")
    review.add_argument("--confirm-same-enrollment", action="store_true",
                        help="owner attests that supplied audit pages belong to this configuration and one collection")
    review.add_argument("--captured-at", help="optional owner-provided UTC capture label (not verified)")
    review.add_argument("--room", help="exact private configured room")
    review.add_argument("--favorites-only", action="store_true")
    review.add_argument("--show-private-labels", action="store_true", help="include private rooms and devices; do not share output")
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        profile = load_profile(args.profile, cfg)
        if args.command == "profile":
            new = edit_profile(cfg, profile, args.alias, args.remove_alias, args.favorite, args.unfavorite)
            if args.output is not None:
                save_profile(args.output, cfg, new)
            out = profile_report(cfg, new, args.output is not None, args.show_private_labels)
        elif args.command == "resolve":
            out = resolve_alias(cfg, profile, args.alias)
        else:
            require(not args.audit or args.confirm_same_enrollment,
                    "Confirm the supplied pages belong to this exact enrollment and collection")
            require(not args.captured_at or args.audit, "Capture label requires supplied audit pages")
            require(not args.favorites_only or args.profile is not None, "Favorites-only needs an existing profile")
            rows, version = audit_pages(cfg, args.audit)
            out = summarize(cfg, profile, rows, version, room=args.room, favorites_only=args.favorites_only,
                            show=args.show_private_labels, stamp=owner_stamp(args.captured_at),
                            watch=watch_summary(args.watch_history))
        print(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2) if args.json else pretty(out))
        return 0
    except DailyError as exc:
        print("Daily profile refused: " + str(exc), file=sys.stderr)
        return 2
    except (MaintenanceError, PrivateFileError, OSError, ValueError, TypeError, KeyError,
            UnicodeError, RecursionError):
        print("Daily profile refused: invalid or unsafe private input/output; see DAILY_PROFILE.md.",
              file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
