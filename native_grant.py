#!/usr/bin/env python3
"""Owner-approved native local MIoT control configuration preview; never actuates."""
import argparse
import json
from pathlib import Path
import secrets
import sys
from copy import deepcopy
from mhomebento import Gateway, Rejected, new_preview_file, ID_RE
from private_files import verify_private, write_private_new, PrivateFileError

def plan(config_path,output,device,operations,confirm_owner=False,apply=False):
    p=Path(config_path)
    verify_private(p)
    p=p.resolve(strict=True)
    verify_private(p.parent,directory=True)
    out=Path(output)
    if out.resolve().parent!=p.parent or out.exists() or out.is_symlink():
        raise Rejected("Use a new output file next to current private configuration")
    if p.stat().st_size>1024*1024:raise Rejected("Config too large")
    cfg=json.loads(p.read_text(encoding="utf-8"))
    if cfg.get("backend")!="miot_lan" or cfg.get("experimental_mi_home") is not True:
        raise Rejected("Only explicit native MIoT experimental backend is supported")
    devices=cfg.get("devices",[])
    matches=[d for d in devices if d.get("id")==device]
    if len(matches)!=1 or not ID_RE.fullmatch(device):
        raise Rejected("Choose one exact enrolled device")
    d=matches[0]
    if d.get("kind") not in {"light","fan"} or "miot_read_properties" in d:
        raise Rejected("Only ordinary supported native lights and fans can receive grants")
    allowed={"power","brightness","color_temperature"} if d["kind"]=="light" else {"power","percentage"}
    if not operations or len(operations)!=len(set(operations)) or not set(operations)<=allowed:
        raise Rejected("Choose exact supported operations")
    if cfg.get("allow_writes") is not True and (cfg.get("scenes") or any(x.get("allowed_ops") for x in devices)):
        raise Rejected("Existing dormant grants/scenes must be removed and reviewed before enabling writes")
    if not confirm_owner and apply:raise Rejected("Explicit owner confirmation required before a read-only capability probe")
    report={"preview_only":not apply,"device_id":device,"proposed_operations":operations,
            "physical_control_sent":False,"config_unchanged":True,
            "readback_verified":False,"restart_required":True}
    if not confirm_owner:return report
    # Owner-authorized read only; backend rechecks exact model and typed ranges.
    g=Gateway(cfg,p.parent)
    current=g.read_device(g.devices[device])
    caps=g.supported(g.devices[device],current,only_enrolled=False)
    if not set(operations)<=set(caps):raise Rejected("Requested capabilities not currently verified; no grant")
    report["readback_verified"]=True
    if not apply:return report
    new=deepcopy(cfg)
    target=next(x for x in new["devices"] if x["id"]==device)
    target["allowed_ops"]=sorted(set(target.get("allowed_ops",[]))|set(operations))
    new["allow_writes"]=True
    if cfg.get("allow_writes") is True:
        token_file=cfg.get("control_token_file")
        if not isinstance(token_file,str) or Path(token_file).name!=token_file:raise Rejected("Keep control token in private config directory")
        verify_private(p.parent/token_file)
    else:
        token_file="control-native.token"
        if (p.parent/token_file).exists() or (p.parent/token_file).is_symlink():
            raise Rejected("Control token destination exists; never overwrite")
        write_private_new(p.parent/token_file,secrets.token_urlsafe(40))
        new["control_token_file"]=token_file
    Gateway(new,p.parent)
    new_preview_file(p,out,new)
    report["new_control_token_file"]=token_file
    return report

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",required=True,type=Path);p.add_argument("--output",required=True,type=Path)
    p.add_argument("--device",required=True);p.add_argument("--operation",action="append",required=True)
    p.add_argument("--confirm-owner",action="store_true",help="I own/am authorized for this exact device; permit a read-only capability probe")
    p.add_argument("--apply-preview",action="store_true",help="Write only a new private config preview; running service untouched")
    a=p.parse_args(argv)
    try:
        print(json.dumps(plan(a.config,a.output,a.device,a.operation,a.confirm_owner,a.apply_preview),ensure_ascii=False,indent=2));return 0
    except (OSError,ValueError,KeyError,TypeError,PrivateFileError,Rejected):
        print("Grant preview refused. Verify local ownership, exact configuration and reported device capability. No device control sent.",file=sys.stderr);return 2
if __name__=="__main__":sys.exit(main())
