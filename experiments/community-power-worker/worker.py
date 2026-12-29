# SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental owner-local independent provider prototype; no upstream code bundled."""
import argparse
import json
import os
import re
import stat
import sys
import threading
import time
from importlib.metadata import version
from pathlib import Path
from urllib import request, parse

PIN = "5.0.0"
ID = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
UID = re.compile(r"^[0-9]{1,24}$")
MODEL = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
URN = re.compile(r"^urn:miot-spec-v2:device:(light|fan):[A-Fa-f0-9]{8}:[A-Za-z0-9_.-]+:[0-9]+(?:[:A-Za-z0-9_.-]+)?$")
MAX = 1024 * 1024

class Refused(Exception):
    pass

def normalize_uid(value):
    return str(value) if type(value) in (int,str) and UID.fullmatch(str(value)) else None

def config_valid(c):
    if not isinstance(c,dict) or set(c) != {"owner_uid","home_id","did","model","spec_type","power","confirmed_owned"}:
        raise Refused("invalid enrollment")
    if c["confirmed_owned"] is not True or not normalize_uid(c["owner_uid"]):
        raise Refused("owner must explicitly attest own UID and device")
    for field,pattern in (("home_id",ID),("did",ID),("model",MODEL),("spec_type",URN)):
        if not isinstance(c[field],str) or not pattern.fullmatch(c[field]):
            raise Refused("invalid enrollment identity")
    # Exclude compound/sub-device IDs, which have uncertain routing semantics.
    if re.search(r"\.s[0-9]+$",c["did"]):
        raise Refused("sub-device IDs not supported")
    power=c["power"]
    if (not isinstance(power,list) or len(power)!=2 or any(type(v) is not int or not 1<=v<=255 for v in power)):
        raise Refused("invalid power mapping")

def spec_power(spec, expected):
    if not isinstance(spec,dict) or spec.get("type")!=expected or not isinstance(spec.get("services"),list):
        raise Refused("spec identity unavailable")
    m=URN.fullmatch(expected)
    if not m: raise Refused("unsupported spec")
    base = m.group(1)
    service_ids=set(); found=[]
    for s in spec["services"]:
        if not isinstance(s,dict) or type(s.get("iid")) is not int or s["iid"] in service_ids:
            raise Refused("malformed service identity")
        service_ids.add(s["iid"])
        prefix=f"urn:miot-spec-v2:service:{base}:"
        if not isinstance(s.get("type"),str) or not s["type"].startswith(prefix):continue
        if not isinstance(s.get("properties"),list):raise Refused("missing properties")
        prop_ids=set()
        for p in s["properties"]:
            if not isinstance(p,dict) or type(p.get("iid")) is not int or p["iid"] in prop_ids:
                raise Refused("malformed property identity")
            prop_ids.add(p["iid"])
            if not isinstance(p.get("type"),str) or not p["type"].startswith("urn:miot-spec-v2:property:on:"):
                continue
            access=p.get("access")
            if p.get("format")!="bool" or not isinstance(access,list) or not {"read","write"}<=set(access):
                raise Refused("power property not exact typed RW")
            if not 1<=s["iid"]<=255 or not 1<=p["iid"]<=255:
                raise Refused("power IDs out of supported bounds")
            found.append([s["iid"],p["iid"]])
    if len(found)!=1:raise Refused("unique ordinary power property required")
    return found[0]

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def public_spec(urn):
    if not URN.fullmatch(urn):raise Refused("invalid spec type")
    url="https://miot-spec.org/miot-spec-v2/instance?"+parse.urlencode({"type":urn})
    with request.build_opener(request.ProxyHandler({}),NoRedirect()).open(url,timeout=8) as r:
        data=r.read(MAX+1)
    if len(data)>MAX:raise Refused("spec too large")
    return json.loads(data)

def exact_once_session(session):
    """Reviewed pinned Session shape; refuse unexpected upstream transport."""
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    class BoundedAdapter(HTTPAdapter):
        def send(self, request, **kwargs):
            # Public requests transport API; do not alter request contents.
            kwargs["timeout"]=(5,10)
            return super().send(request,**kwargs)
    if type(session) is not requests.Session:
        raise Refused("unexpected upstream transport")
    session.max_redirects=0
    session.mount("https://",BoundedAdapter(max_retries=Retry(total=0,connect=0,read=0,redirect=0,status=0)))
    session.mount("http://",BoundedAdapter(max_retries=Retry(total=0,connect=0,read=0,redirect=0,status=0)))
    # Avoid proxy environment injecting alternate credential destination.
    session.trust_env=False
    return session

def guarded_client_type(base):
    """Pin-specific check: fail before upstream refresh can swap guarded session."""
    class GuardedClient(base):
        def __setattr__(self,name,value):
            if name=="session":
                if "session" in self.__dict__:
                    raise Refused("upstream attempted transport replacement; reauthorize locally")
                value=exact_once_session(value)
            super().__setattr__(name,value)
    return GuardedClient

def unique(rows, key, value):
    if not isinstance(rows,list):raise Refused("catalog unavailable")
    matches=[x for x in rows if isinstance(x,dict) and x.get(key)==value]
    if len(matches)!=1:raise Refused("identity missing or ambiguous")
    return matches[0]

def verify_live(api,c):
    owner=normalize_uid(c["owner_uid"])
    home=unique(api.get_homes_list(),"id",c["home_id"])
    if normalize_uid(home.get("uid"))!=owner:raise Refused("home owner mismatch")
    d=unique(api.get_devices_list(c["home_id"]),"did",c["did"])
    if (normalize_uid(d.get("uid"))!=owner or d.get("home_id")!=c["home_id"] or
        d.get("model")!=c["model"] or d.get("spec_type")!=c["spec_type"] or d.get("isOnline") is not True):
        raise Refused("device identity/owner/online mismatch")
    shared=api.get_shared_devices_list()
    if not isinstance(shared,list) or any(not isinstance(x,dict) or not isinstance(x.get("did"),str) for x in shared):
        raise Refused("shared device directory unverifiable")
    if any(x["did"]==c["did"] for x in shared):
        raise Refused("shared device cannot be controlled")

def reply_matches(raw,params):
    return (isinstance(raw,dict) and raw.get("did")==params["did"]
            and type(raw.get("siid")) is int and raw["siid"]==params["siid"]
            and type(raw.get("piid")) is int and raw["piid"]==params["piid"]
            and type(raw.get("code")) is int and raw["code"]==0)

def power_transaction(api, c, want, spec_fetch=public_spec, clock=time.time, session_guard=lambda:None):
    config_valid(c)
    if type(want) is not bool: raise Refused("expected boolean power")
    if spec_power(spec_fetch(c["spec_type"]),c["spec_type"])!=c["power"]:
        raise Refused("owner-approved mapping differs from exact public spec")
    session_guard(); verify_live(api,c)
    args={"did":c["did"],"siid":c["power"][0],"piid":c["power"][1]}
    session_guard()
    before=api.get_devices_prop(dict(args))
    if not reply_matches(before,args) or type(before.get("value")) is not bool or type(before.get("updateTime")) is not int:
        raise Refused("pre-read identity/type/time unavailable")
    if before["updateTime"]>clock()+5: raise Refused("pre-read future timestamp")
    if before["value"] is want:
        return {"status":"no_change","sent":False}  # no claim of a fresh physical transition
    # Verify again immediately before issuing one request to reduce stale enrollment risk.
    session_guard();verify_live(api,c);session_guard()
    started=int(clock())
    try:
        raw=api.set_devices_prop({**args,"value":want})
        session_guard()
        if not reply_matches(raw,args):
            return {"status":"ambiguous","sent":True}
        after=api.get_devices_prop(dict(args))
        session_guard()
        if not (reply_matches(after,args) and type(after.get("value")) is bool and after["value"] is want
            and type(after.get("updateTime")) is int and after["updateTime"]>before["updateTime"]
            and started<=after["updateTime"]<=int(clock())+5):
            return {"status":"ambiguous","sent":True}
        return {"status":"readback_confirmed","sent":True}
    except Exception:
        return {"status":"ambiguous","sent":True}

def private(path,directory=False):
    # Prototype on POSIX only; native Windows ACL implementation must be reviewed.
    if os.name=="nt":raise Refused("Windows ACL verification not implemented in prototype")
    for part in (path,*path.parents):
        if part.is_symlink():raise Refused("private path may not traverse links")
    info=path.lstat()
    if (not directory and info.st_nlink!=1) or info.st_uid!=os.getuid() or info.st_mode&0o077 or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise Refused("owner-only private path required")

def main():
    p=argparse.ArgumentParser(description="Experimental one-shot power provider")
    p.add_argument("--auth",type=Path,required=True)
    p.add_argument("--enrollment",type=Path,required=True)
    p.add_argument("--owner-pilot",action="store_true",help="Explicit interactive pilot; no MCP integration")
    p.add_argument("--power",choices=["on","off"])
    args=p.parse_args()
    if not args.owner_pilot or args.power is None or not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Research only. An actual appliance pilot requires --owner-pilot, --power and a real owner terminal.",file=sys.stderr)
        return 2
    # Bounded process lifetime even if upstream hangs; timeout after send is ambiguous.
    timer=threading.Timer(45, lambda:os._exit(124))
    timer.daemon=True;timer.start()
    try:
        for path in (args.auth,args.enrollment):
            if not path.is_absolute():raise Refused("absolute private path required")
            private(path.parent,True);private(path)
        if args.enrollment.stat().st_size>MAX:raise Refused("enrollment too large")
        c=json.loads(args.enrollment.read_bytes());config_valid(c)
        want=args.power=="on"
        print("Experimental owner pilot:",c["model"],c["did"],"power",args.power)
        if input("I own this exact device and accept this one pilot action. Type YES: ").strip()!="YES":
            print('{"status":"cancelled","sent":false}')
            return 0
        if version("mijiaAPI")!=PIN:raise Refused("unsupported provider version")
        from mijiaAPI import mijiaAPI
        # Owner completes upstream QR login separately. No login/QR APIs invoked.
        api=guarded_client_type(mijiaAPI)(auth_data_path=args.auth)
        import requests
        session=api.session
        def guard():
            if type(api.session) is not requests.Session or api.session is not session or session.max_redirects!=0:
                raise Refused("upstream transport changed")
            if any(a.max_retries.total!=0 for a in session.adapters.values()):
                raise Refused("upstream retry policy changed")
        result=power_transaction(api,c,want,session_guard=guard)
        print(json.dumps(result))
        return 0
    except Exception:
        # Never emit upstream exception contents or credentials.
        print('{"status":"refused_or_ambiguous","sent":"unknown"}')
        return 2
    finally:timer.cancel()

if __name__=="__main__":raise SystemExit(main())
