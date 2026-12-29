"""Read-only MIoT-spec inspector; no device calls, no credential extraction."""
import argparse
import json
import re
from pathlib import Path
from urllib import parse, request

URN=re.compile(r"^urn:miot-spec-v2:device:[a-z0-9-]+:[0-9a-fA-F]{8}:[A-Za-z0-9_.-]+:[0-9]+(?:[:A-Za-z0-9_.-]+)?$")
MAX_SPEC=1024*1024

def name(urn,kind):
    if not isinstance(urn,str): return None
    p=urn.split(":")
    return p[3] if len(p)>=5 and p[:3]==["urn","miot-spec-v2",kind] else None

def inspect_spec(spec, *, extended_read=False):
    if not isinstance(spec,dict) or not URN.fullmatch(spec.get("type","")):
        raise ValueError("Invalid MIoT device spec")
    services=spec.get("services")
    if not isinstance(services,list): raise ValueError("Missing services")
    # Extended read-only mode permits vendor custom instance IDs. Ordinary
    # write-candidate rules remain limited to 1..255 below and in MiotLan.
    max_iid=65535 if extended_read else 255
    out=[]
    for service in services:
        if not isinstance(service,dict):continue
        sn=name(service.get("type"),"service"); sid=service.get("iid")
        if sn is None or type(sid) is not int or not 1<=sid<=max_iid:continue
        for prop in service.get("properties",[]):
            if not isinstance(prop,dict):continue
            pn=name(prop.get("type"),"property");pid=prop.get("iid");access=prop.get("access",[])
            if pn is None or type(pid) is not int or not 1<=pid<=max_iid or not isinstance(access,list) or "read" not in access:continue
            out.append({"service":sn,"property":pn,"siid":sid,"piid":pid,"format":prop.get("format"),"unit":prop.get("unit"),
                        "range":prop.get("value-range"),"values":prop.get("value-list"),"spec_writable":"write" in access})
    # This is only a suggestion. Never choose among ambiguous match candidates.
    kind=name(spec["type"],"device")
    service_kind={"light":"light","fan":"fan","air-purifier":"air-purifier"}.get(kind)
    matches=[{"power_property":[x["siid"],x["piid"]],"property":x["property"]} for x in out if service_kind is not None and x["service"]==service_kind
             and x["property"]=="on" and x["format"]=="bool" and x["spec_writable"] and x["siid"]<=255 and x["piid"]<=255]
    candidate_properties={}
    ops=({"brightness":("brightness","percentage",1,100),"color_temperature":("color-temperature","kelvin",1800,7000)} if kind=="light"
         else {"percentage":("fan-level","percentage",1,100)} if kind in {"fan","air-purifier"} else {})
    for op,(propname,unit,lo,hi) in ops.items():
        candidates=[]
        for x in out:
            r=x["range"]
            if (x["service"]==service_kind and x["property"]==propname and x["unit"]==unit and x["spec_writable"]
                and x["format"] in {"uint8","uint16","uint32","int8","int16","int32"} and x["siid"]<=255 and x["piid"]<=255
                and isinstance(r,list) and len(r)==3 and all(type(i) is int for i in r)
                and lo<=r[0]<=r[1]<=hi and 1<=r[2]<=r[1]-r[0]+1):
                candidates.append({"siid":x["siid"],"piid":x["piid"],"minimum":r[0],"maximum":r[1],"step":r[2]})
        if len(candidates)==1:candidate_properties[op]=candidates[0]
    return {"urn":spec["type"],"device_type":kind,"properties":out,"miot_properties_candidates":candidate_properties,
            "power_mapping_candidate":matches[0] if len(matches)==1 else None,
            "mapping_candidates":matches,"allowed_ops":[],"requires_review":True,
            "note":"A specification does not prove LAN availability or physical safety. Owner must verify the exact model and read back before allowing control."}

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def fetch(urn):
    if not URN.fullmatch(urn):raise ValueError("Invalid exact device URN")
    # Fixed official public host. No token, no arbitrary URL, no redirects.
    url="https://miot-spec.org/miot-spec-v2/instance?"+parse.urlencode({"type":urn})
    with request.build_opener(NoRedirect()).open(url,timeout=12) as r:
        data=r.read(MAX_SPEC+1)
    if len(data)>MAX_SPEC:raise ValueError("Spec too large")
    raw=json.loads(data)
    if raw.get("type")!=urn:raise ValueError("Spec does not match exact requested URN")
    return raw

def main():
    p=argparse.ArgumentParser(description="Read MIoT public model specification; never controls devices.")
    g=p.add_mutually_exclusive_group(required=True);g.add_argument("--file",type=Path);g.add_argument("--urn")
    a=p.parse_args()
    try:
        if a.file:
            if a.file.stat().st_size>MAX_SPEC:raise ValueError("Spec too large")
            raw=json.loads(a.file.read_bytes())
        else:raw=fetch(a.urn)
        print(json.dumps(inspect_spec(raw),ensure_ascii=False,indent=2))
    except (OSError,ValueError,TypeError,AttributeError) as e:p.exit(1,"Spec unavailable or invalid: "+type(e).__name__+"\n")
if __name__=="__main__":main()
