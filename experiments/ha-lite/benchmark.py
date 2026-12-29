"""A/B real HA Container benchmark; ephemeral runner, no real account or devices.

Both profiles use the same official HA image and unmodified official Xiaomi
plugin. Only open the first config flow form; never accept EULA or log in.
Do not run on a person's production host. No public listener.
"""
import argparse
import json
import os
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import HTTPServer
from pathlib import Path
from urllib import request, parse, error

IMAGE = "ghcr.io/home-assistant/home-assistant:2026.12.4@sha256:5501371073e240d0577c82c5558e1020849de6b9d33547cdffd06983b68d5bdc"
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import mhomebento as h
from mcp_client import ReadLink

def command(*args, timeout=120):
    result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,check=False)
    if result.returncode:
        # Avoid logging command text or credentials. Context label is enough.
        raise RuntimeError(f"{args[0]} command failed (exit {result.returncode}): {result.stderr[-300:]}")
    return result.stdout.strip()

def req(base,path,body=None,token=None,method=None,form=False,timeout=40):
    headers={}
    if token:headers["Authorization"]="Bearer "+token
    if body is not None:
        if form:
            headers["Content-Type"]="application/x-www-form-urlencoded"
            body=parse.urlencode(body).encode()
        else:
            headers["Content-Type"]="application/json"
            body=json.dumps(body).encode()
    opener=request.build_opener(request.ProxyHandler({}))
    with opener.open(request.Request(base+path,data=body,headers=headers,method=method),timeout=timeout) as res:
        raw=res.read(2*1024*1024)
        if not raw:return None
        return json.loads(raw)

def prepare_auth(base):
    # Built-in HA onboarding on our own blank throwaway container, not Mi Home.
    # Do not finish default integration onboarding/analytics; both profiles use same state.
    client=base+"/"
    account=req(base,"/api/onboarding/users",{
        "name":"Temporary HA Benchmark","username":"bench-"+secrets.token_hex(6),
        "password":secrets.token_urlsafe(30),"client_id":client,"language":"en"})
    token=req(base,"/auth/token",{"grant_type":"authorization_code","code":account["auth_code"],
                                 "client_id":client},form=True)["access_token"]
    assert isinstance(token,str) and len(token)>32
    return token

def wait_onboarding(base):
    end=time.monotonic()+240
    while time.monotonic()<end:
        try:
            value=req(base,"/api/onboarding",timeout=3)
            if isinstance(value,list) and any(s.get("step")=="user" for s in value):return
        except (OSError,ValueError,KeyError):pass
        time.sleep(2)
    raise RuntimeError("HA onboarding endpoint not ready after 240 s")

def mib(string):
    text=string.split("/")[0].strip()
    for suffix,scale in (("GiB",1024),("MiB",1),("KiB",1/1024),("B",1/(1024**2))):
        if text.endswith(suffix):return float(text[:-len(suffix)])*scale
    raise ValueError("Unknown Docker stats unit")

def sample(name):
    # Docker stats working set, not total host memory. No credentials.
    obj=json.loads(command("docker","stats","--no-stream","--format","{{json .}}",name))
    return {"memory_mib":round(mib(obj["MemUsage"]),2),"cpu_pct":float(obj["CPUPerc"].rstrip("%"))}

def probe_mcp(base,token):
    # Connect exact MHomeBento production adapter to the disposable HA API.
    # An accessible empty template is not a verified Xiaomi account.
    with tempfile.TemporaryDirectory(prefix="mhome-bench-") as d:
        cfgdir=Path(d)/"private"
        h.private_directory(cfgdir)
        h.write_new(cfgdir/"read.token",secrets.token_urlsafe(40))
        h.write_new(cfgdir/"ha.token",token)
        server=HTTPServer(("127.0.0.1",0),h.Handler)
        host=f"127.0.0.1:{server.server_port}"
        g=h.Gateway({"backend":"ha","allow_writes":False,"read_token_file":"read.token",
                     "ha_url":base,"ha_token_file":"ha.token","allowed_hosts":[host],
                     "devices":[],"scenes":[]},cfgdir)
        server.gateway=g
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            link=ReadLink("http://"+host+"/mcp",cfgdir/"read.token")
            report=link.check()
            state=link.decode_tool(link.remote_tool("get_connection_status"))
            if report["connection"]!="verified" or state.get("directory_status")!="accessible":
                raise RuntimeError("Real HA REST template via MCP failed")
            if state.get("enrolled_verified")!=0 or state.get("xiaomi_account_status")!="not_verified":
                raise RuntimeError("Unexpected real device or account status")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

def profile(label,plugin,workdir):
    import shutil
    folder=workdir/label
    folder.mkdir(mode=0o700)
    # Copy the licensed plugin only inside disposable HA config, preserving its own
    # notices; never vendor or redistribute it in MHomeBento.
    shutil.copytree(plugin,folder/"custom_components"/"xiaomi_home")
    shutil.copy2(plugin.parents[1]/"LICENSE.md",folder/"custom_components"/"xiaomi_home"/"LICENSE.md")
    baseline=Path(__file__).with_name("configuration.lite.yaml").read_text()
    (folder/"configuration.yaml").write_text(baseline+("\ndefault_config:\n" if label=="default" else ""),encoding="utf-8")
    name="mhomebento-ha-lab-"+label+"-"+secrets.token_hex(4)
    start=time.monotonic()
    command("docker","run","-d","--name",name,"--memory","3g","--cpus","2",
            "-p","127.0.0.1::8123","-v",str(folder)+":/config",IMAGE)
    try:
        addr=command("docker","port",name,"8123/tcp")
        if not addr.startswith("127.0.0.1:"):raise RuntimeError("Refuse non-loopback HA test binding")
        base="http://"+addr
        wait_onboarding(base)
        token=prepare_auth(base)
        if req(base,"/api/",token=token).get("message")!="API running.":
            raise RuntimeError("HA authenticated API check failed")
        # Only open the official plugin's first local EULA form, no consent or
        # account login, no device discovery in a user's network.
        flow=req(base,"/api/config/config_entries/flow",{"handler":"xiaomi_home","show_advanced_options":False},
                 token=token,timeout=180)
        if flow.get("type")!="form" or flow.get("step_id")!="eula":
            raise RuntimeError("Official plugin first config form was not returned")
        # Abort the disposable flow; no EULA authorization was provided.
        req(base,"/api/config/config_entries/flow/"+parse.quote(flow["flow_id"],safe=""),
            token=token,method="DELETE")
        probe_mcp(base,token)
        ready=round(time.monotonic()-start,2)
        # Equal post-readiness warmup and samples in both profiles.
        time.sleep(25)
        rows=[]
        for i in range(5):
            rows.append(sample(name))
            time.sleep(3)
        cfg=req(base,"/api/config",token=token)
        components=sorted(cfg.get("components",[]))
        result={"profile":label,"ha_version":cfg["version"],"first_xiaomi_form":"eula",
                "real_ha_mcp_directory":"empty_unverified_account","ready_seconds":ready,
                "components":len(components),"loaded_components":components,
                "memory_mib_median":round(statistics.median(x["memory_mib"] for x in rows),2),
                "memory_mib_max":max(x["memory_mib"] for x in rows),
                "cpu_pct_median":round(statistics.median(x["cpu_pct"] for x in rows),2),
                "config_kib":int(command("docker","exec",name,"du","-sk","/config").split()[0]),
                "samples":rows}
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return result
    finally:
        # Strictly our random, disposable container name only.
        subprocess.run(["docker","rm","-f",name],capture_output=True,timeout=60,check=False)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--plugin",type=Path,required=True)
    p.add_argument("--workdir",type=Path,required=True)
    p.add_argument("--result",type=Path,required=True)
    a=p.parse_args()
    if os.environ.get("GITHUB_ACTIONS")!="true":raise RuntimeError("Benchmark must use disposable GitHub-hosted CI; no production hosts")
    if not a.workdir.is_absolute() or a.workdir.exists():raise RuntimeError("Use an unused absolute work directory")
    a.workdir.mkdir(mode=0o700)
    command("docker","pull",IMAGE,timeout=600)
    size=int(command("docker","image","inspect","--format","{{.Size}}",IMAGE))
    default=profile("default",a.plugin,a.workdir)
    lite=profile("lite",a.plugin,a.workdir)
    result={"image_size_bytes":size,"default":default,"lite":lite,
            "memory_reduction_pct":round(100*(default["memory_mib_median"]-lite["memory_mib_median"])/default["memory_mib_median"],2),
            "scope":"One A/B run on Linux amd64; official plugin first EULA form only, no Xiaomi account or appliances. No claim of physical OpenWrt, Mac/Windows VM resource use or production readiness."}
    a.result.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k not in {"default","lite"}},ensure_ascii=False))
if __name__=="__main__":main()
