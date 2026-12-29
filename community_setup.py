#!/usr/bin/env python3
"""Owner-run setup: separate authenticated community provider, private config, no HA."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
from community_backend import MijiaProvider, BridgeError, HOME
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

def settings(executable,state,home):
    exe=Path(executable)
    if not exe.is_absolute() or not exe.is_file() or exe.name.lower() not in {"mijiaapi","mijiaapi.exe"} or not os.access(exe,os.X_OK):
        raise BridgeError("Choose the separately installed upstream executable")
    st=physical(state)
    verify_private(st,directory=True)
    verify_private(st/"auth.json")
    if not isinstance(home,str) or not HOME.fullmatch(home):raise BridgeError("Select an exact home ID")
    return {"backend":"community_cloud","experimental_mi_home":True,
            "community_executable":str(exe),"community_state_dir":str(st),"community_home_id":home,
            "allow_writes":False,"dashboard_enabled":True,"history_enabled":False,
            "read_token_file":"read.token","allowed_hosts":["127.0.0.1:9271","localhost:9271"],
            "allowed_origins":["http://127.0.0.1:9271","http://localhost:9271"],
            "devices":[],"scenes":[],"clients":[]}

def prepare(directory,exe,state,home,apply=False):
    p=physical(directory,new=True)
    cfg=settings(exe,state,home)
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

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    for command in ("homes","prepare","coverage"):
        q=sub.add_parser(command)
        q.add_argument("--executable",required=True,type=Path)
        q.add_argument("--state-dir",required=True,type=Path)
        if command=="homes":q.add_argument("--confirm-owner",action="store_true")
        elif command=="coverage":
            q.add_argument("--confirm-owner",action="store_true")
            q.add_argument("--home-id",required=True)
        else:
            q.add_argument("--dir",required=True,type=Path)
            q.add_argument("--home-id",required=True)
            q.add_argument("--apply",action="store_true")
    a=p.parse_args(argv)
    try:
        if a.command == "homes":
            out = homes(a.executable, a.state_dir, a.confirm_owner)
        elif a.command == "coverage":
            out = coverage(a.executable, a.state_dir, a.home_id, a.confirm_owner)
        else:
            out = prepare(a.dir, a.executable, a.state_dir, a.home_id, a.apply)
        print(json.dumps(out,ensure_ascii=False,indent=2));return 0
    except (BridgeError,PrivateFileError,OSError,ValueError,TypeError,AttributeError):
        print("Setup refused; verify the exact installed provider, private owner authorization and local paths. No login or device action was sent.",file=sys.stderr);return 2
if __name__=="__main__":sys.exit(main())
