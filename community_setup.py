#!/usr/bin/env python3
"""Owner-run setup: separate authenticated community provider, private config, no HA."""
import argparse
import json
import os
import re
from pathlib import Path
import secrets
import sys
import unicodedata
from community_backend import (MijiaProvider, BridgeError, HOME, check_identity,
                               check_community_mcp_runtime)
from private_files import private_directory, verify_private, write_private_new, PrivateFileError

def physical(value, *, new=False):
    p=Path(value)
    if not p.is_absolute() or ".." in p.parts or str(p).startswith("\\\\"):
        raise BridgeError("Use an absolute local path")
    if new:
        if p.exists() or p.is_symlink() or not p.parent.is_dir() or p.parent.resolve(strict=True)!=p.parent:
            raise BridgeError("Use a new directory under an existing physical parent")
    elif p.resolve(strict=True)!=p:
        raise BridgeError("Use the real physical directory")
    return p

def port_number(port):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise BridgeError("Choose a local port from 1024 to 65535")
    return port

def settings(executable,state,home,port=9271):
    port = port_number(port)
    exe=Path(executable)
    if not exe.is_absolute() or not exe.is_file() or exe.name.lower() not in {"mijiaapi","mijiaapi.exe"} or not os.access(exe,os.X_OK):
        raise BridgeError("Choose the separately installed upstream executable")
    st=physical(state)
    try:
        verify_private(st,directory=True)
        verify_private(st/"auth.json")
    except (PrivateFileError,OSError):
        raise BridgeError("Owner authorization must be in selected --state-dir/auth.json with private permissions; use upstream login -p explicitly") from None
    if not isinstance(home,str) or not HOME.fullmatch(home):raise BridgeError("Select an exact home ID")
    return {"backend":"community_cloud","experimental_mi_home":True,
            "community_executable":str(exe),"community_state_dir":str(st),"community_home_id":home,
            "allow_writes":False,"dashboard_enabled":True,"history_enabled":False,
            "read_token_file":"read.token","allowed_hosts":[f"127.0.0.1:{port}",f"localhost:{port}"],
            "allowed_origins":[f"http://127.0.0.1:{port}",f"http://localhost:{port}"],
            "devices":[],"scenes":[],"clients":[]}

def prepare(directory,exe,state,home,apply=False,port=9271):
    p=physical(directory,new=True)
    cfg=settings(exe,state,home,port)
    report={"preview_only":not apply,"backend":"community_cloud","home_selected":True,
            "ha_required":False,"provider_auth_content_read":False,
            "real_directory_verified":False,"device_writes_enabled":False,"network_access":False}
    if not apply:return report
    private_directory(p);verify_private(p,directory=True)
    write_private_new(p/"read.token",secrets.token_urlsafe(40))
    write_private_new(p/"config.json",json.dumps(cfg,ensure_ascii=False,indent=2))
    return report

def homes(exe,state,confirm):
    if not confirm:
        raise BridgeError("Confirm owner-operated access before requesting private home directory")
    cfg=settings(exe,state,"owner-lookup")
    return MijiaProvider(cfg,Path.cwd()).owner_homes()

def coverage(exe, state, home, confirm):
    if not confirm:
        raise BridgeError("Confirm owner-operated read before checking private household coverage")
    return MijiaProvider(settings(exe, state, home), Path.cwd()).coverage()

def switch_read_compare(config_path,device_id,confirm_owner_read):
    """One explicitly selected enrolled switch; no ordinary audit changes."""
    if confirm_owner_read is not True:
        raise BridgeError("Confirm owner-operated read before comparing switch channels")
    if not isinstance(device_id,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}",device_id):
        raise BridgeError("Choose an exact enrolled device ID")
    path=physical(config_path)
    verify_private(path.parent,directory=True)
    verify_private(path)
    info=path.stat()
    if info.st_nlink!=1 or info.st_size>1024*1024:
        raise BridgeError("Use a bounded owner-private configuration file")
    def unique_object(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise BridgeError("Ambiguous configuration keys")
            result[key]=value
        return result
    with path.open("rb") as file:
        raw=file.read(1024*1024+1)
    if len(raw)>1024*1024:
        raise BridgeError("Configuration exceeds safety bound")
    config=json.loads(raw.decode("utf-8"),object_pairs_hook=unique_object)
    if (not isinstance(config,dict) or config.get("backend")!="community_cloud" or
            config.get("experimental_mi_home") is not True or config.get("allow_writes") is not False):
        raise BridgeError("Switch comparison requires a read-only community configuration")
    devices=config.get("devices")
    if not isinstance(devices,list) or not 1<=len(devices)<=10000:
        raise BridgeError("Select an exact enrolled switch from the existing configuration")
    seen=set();backend_seen=set();selected=None
    for device in devices:
        if not isinstance(device,dict):raise BridgeError("Invalid enrollment")
        check_identity(device)
        ident=device.get("id")
        if (not isinstance(ident,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}",ident) or
                ident in seen or device["community_did"] in backend_seen):
            raise BridgeError("Ambiguous configured device enrollment")
        seen.add(ident);backend_seen.add(device["community_did"])
        if ident==device_id:selected=device
    if selected is None or selected["category"]!="switch" or selected["kind"]!="switch":
        raise BridgeError("Choose one exact enrolled switch")
    # Local gateway SDK preflight before even the provider's version command.
    check_community_mcp_runtime()
    return MijiaProvider(config,path.parent).compare_switch_reads(selected)


def label(value):
    """Never allow upstream labels to inject terminal escape or bidi controls."""
    return "".join(c if unicodedata.category(c) not in {"Cc","Cf","Cs"} else "�" for c in str(value))[:120]


def select_indices(answer, size, allow_all=False):
    """Explicit bounded numeric choices; no fuzzy name matches or defaults."""
    if allow_all and answer == "ALL" and 1 <= size <= 500:
        return list(range(size))
    if not isinstance(answer, str) or len(answer) > 2500:
        raise BridgeError("Invalid selection")
    parts = answer.split(",")
    if (not parts or len(parts) > size or
        any(not x.isascii() or not x.isdigit() or len(x) > 3 for x in parts)):
        raise BridgeError("Choose the displayed exact number(s)")
    indices = [int(x)-1 for x in parts]
    if not indices or any(not 0 <= i < size for i in indices) or len(indices) != len(set(indices)):
        raise BridgeError("Invalid or duplicate selection")
    return indices


def wizard(directory, exe, state, ask=input, show=print, port=9271):
    """Owner-operated onboarding of a single household without Home Assistant.

    Authentication stays outside this helper. The three confirmations are for
    home directory access, explicit target selection and local config creation.
    No credentials are read by this code, no properties or device actions sent.
    """
    dest = physical(directory, new=True)
    # Validate local paths without requesting remote credentials or data.
    cfg = settings(exe, state, "owner-lookup",port)
    if ask("🔐 确认你已自行扫码并有权查看账户家庭，输入 YES 继续：").strip() != "YES":
        return {"status":"cancelled", "configuration_created":False}
    lookup = MijiaProvider(cfg, Path.cwd())
    listed = lookup.owner_homes()
    if not listed or len(listed) > 100:
        raise BridgeError("Empty or oversized household directory")
    show("🏡 选择一个家庭（各家庭使用独立配置）：")
    for i, home in enumerate(listed, 1):
        show(f"  {i}. {label(home['name'])}")
    answer = ask("家庭编号，或回车取消：").strip()
    if not answer:
        return {"status":"cancelled", "configuration_created":False}
    selected_home = select_indices(answer, len(listed))
    if len(selected_home) != 1:
        raise BridgeError("Select exactly one household")
    home = listed[selected_home[0]]["id"]
    cfg = settings(exe, state, home,port)
    provider = MijiaProvider(cfg, Path.cwd())
    rows, report = provider.inventory()
    if not rows or len(rows) > 500:
        raise BridgeError("No supported candidates or too many devices for interactive wizard; use manual discovery")
    show(f"📊 本家庭返回记录 {report['selected_home_rows']} · 可登记 {len(rows)} · 其余需人工核验")
    show("🎛️ 明确选择要登记的设备（只读，不控制）：")
    for i, row in enumerate(rows, 1):
        show(f"  {i}. {label(row['room'])} / {label(row['name'])} · {label(row['category'])}")
    answer = ask("输入编号（如 1,3,5），ALL 登记所有支持项，回车取消：").strip()
    if not answer:
        return {"status":"cancelled", "configuration_created":False}
    indices = select_indices(answer, len(rows), allow_all=True)
    selected = [rows[i] for i in indices]
    show(f"📋 将生成 {len(selected)} 台设备的只读配置；不会启动服务，不会修改米家或现有文件。")
    if ask("确认保存新配置，输入 YES：").strip() != "YES":
        return {"status":"cancelled", "configuration_created":False}
    # Fresh same-home catalog must still contain exactly the reviewed identities.
    # Never enroll a newly discovered target by name or by its changed position.
    refreshed, _ = provider.inventory()
    now = {r["community_did"]:r for r in refreshed}
    keys = ("community_did","model","spec_type","category","kind","name","room")
    if any(r["community_did"] not in now or
           any(now[r["community_did"]].get(k) != r.get(k) for k in keys) for r in selected):
        raise BridgeError("Selected device directory changed; restart wizard")
    from mhomebento import enrollment_preview, Rejected
    try:
        proposed, added = enrollment_preview(cfg, {"review_required":True,"candidates":refreshed},
                                              [r["community_did"] for r in selected])
    except Rejected:
        raise BridgeError("Selected identities failed enrollment checks") from None
    if len(added) != len(selected) or proposed.get("allow_writes") is not False:
        raise BridgeError("Enrollment did not exactly match selection")
    physical(dest, new=True)
    private_directory(dest)
    verify_private(dest, directory=True)
    # New files only. If interrupted, leave partial private directory for owner inspection.
    write_private_new(dest/"read.token", secrets.token_urlsafe(40))
    write_private_new(dest/"config.json", json.dumps(proposed, ensure_ascii=False, indent=2))
    show(f"✅ 已生成只读配置。请先执行 mhomebento.py check，再手动 serve --port {port}，最后 mhome.py --url http://127.0.0.1:{port}/mcp audit。")
    return {"status":"configuration_created", "configuration_created":True,
            "port":port,"endpoint":f"http://127.0.0.1:{port}/mcp","enrolled":len(added), "coverage":report, "ha_required":False,
            "device_writes_enabled":False, "service_started":False,
            "physical_verification":False, "provider_auth_content_read":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    for command in ("homes","prepare","coverage","wizard"):
        q=sub.add_parser(command)
        q.add_argument("--executable",required=True,type=Path)
        q.add_argument("--state-dir",required=True,type=Path)
        if command in ("wizard","prepare"):q.add_argument("--port",type=int,default=9271)
        if command=="homes":q.add_argument("--confirm-owner",action="store_true")
        elif command=="wizard":
            q.add_argument("--dir",required=True,type=Path)
        elif command=="coverage":
            q.add_argument("--confirm-owner",action="store_true")
            q.add_argument("--home-id",required=True)
        else:
            q.add_argument("--dir",required=True,type=Path)
            q.add_argument("--home-id",required=True)
            q.add_argument("--apply",action="store_true")
    q=sub.add_parser("switch-read-compare",help="Explicit owner-only, value-free channel receipt comparison")
    q.add_argument("--config",required=True,type=Path)
    q.add_argument("--device-id",required=True)
    q.add_argument("--confirm-owner-read",action="store_true")
    a=p.parse_args(argv)
    if a.command=="switch-read-compare":
        try:
            out=switch_read_compare(a.config,a.device_id,a.confirm_owner_read)
            print(json.dumps(out,ensure_ascii=False,indent=2))
            return 0 if out["comparison_complete"] else 1
        except (BridgeError,PrivateFileError,OSError,ValueError,TypeError,AttributeError,KeyError,EOFError,KeyboardInterrupt) as exc:
            # No raw exception/path/identifier. A non-completed transport
            # cannot be turned into fake per-channel results.
            category=exc.category if isinstance(exc,BridgeError) else "unclassified"
            print(json.dumps({"status":"not_completed","comparison_complete":False,
                              "failure_category":category,"physical_verification":False,
                              "root_cause_verified":False,"control_commands_sent":0,
                              "note":"Comparison stopped or refused; no automatic retry. Check explicit owner consent, exact private read-only enrollment and local gateway environment."}),file=sys.stderr)
            return 2
    try:
        if a.command == "homes":
            out = homes(a.executable, a.state_dir, a.confirm_owner)
        elif a.command == "coverage":
            out = coverage(a.executable, a.state_dir, a.home_id, a.confirm_owner)
        elif a.command == "wizard":
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise BridgeError("Wizard requires an interactive local terminal")
            out = wizard(a.dir, a.executable, a.state_dir,port=a.port)
        else:
            out = prepare(a.dir, a.executable, a.state_dir, a.home_id, a.apply,port=a.port)
        print(json.dumps(out,ensure_ascii=False,indent=2));return 0
    except (BridgeError,PrivateFileError,OSError,ValueError,TypeError,AttributeError,KeyError,EOFError,KeyboardInterrupt):
        print("Setup refused. Verify provider and local paths. Use the upstream login -p <state-dir>/auth.json, private owner directory (0700) and file (0600) on POSIX or owner-only Windows ACL. No login or device action was sent.",file=sys.stderr);return 2
if __name__=="__main__":sys.exit(main())
