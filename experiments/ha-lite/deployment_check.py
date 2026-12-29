"""Actual generated Compose deployment smoke, disposable hosted runner only."""
import argparse
import os
import json
import socket
import subprocess
from pathlib import Path
from benchmark import command, wait_onboarding, prepare_auth, req, probe_mcp
import lite_backend as lite

def main():
    p=argparse.ArgumentParser();p.add_argument("--dir",required=True,type=Path);a=p.parse_args()
    if os.environ.get("GITHUB_ACTIONS")!="true":raise RuntimeError("Disposable hosted CI only")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    lite.prepare(a.dir,port,True)
    installed=lite.stage_plugin(a.dir,True)
    if not installed.get("installed"):raise RuntimeError("Pinned plugin staging failed")
    compose=["docker","compose","--project-directory",str(a.dir),"-f",str(a.dir/"compose.yaml")]
    rendered=json.loads(command(*compose,"config","--format","json"))
    service=rendered["services"]["ha"]
    ports=service["ports"]
    if (len(ports)!=1 or ports[0]["host_ip"]!="127.0.0.1" or
        str(ports[0]["published"])!=str(port) or service.get("privileged") or
        service.get("network_mode")=="host"):
        raise RuntimeError("Generated deployment is not loopback-only")
    try:
        command(*compose,"up","-d",timeout=600)
        base=f"http://127.0.0.1:{port}"
        wait_onboarding(base);token=prepare_auth(base)
        flow=req(base,"/api/config/config_entries/flow",{"handler":"xiaomi_home","show_advanced_options":False},token=token,timeout=180)
        if flow.get("type")!="form" or flow.get("step_id")!="eula":raise RuntimeError("Official plugin setup form unavailable")
        req(base,"/api/config/config_entries/flow/"+flow["flow_id"],token=token,method="DELETE")
        probe_mcp(base,token)
        # A mere HA login and plugin form cannot be recorded as a Xiaomi account connection.
        try:
            lite.check_token(port,token)
        except lite.LiteError:pass
        else:raise RuntimeError("Unauthorized Xiaomi account incorrectly treated as connected")
        if (a.dir/"gateway"/"ha.token").exists():raise RuntimeError("Unexpected persisted HA credential")
        if lite.status(a.dir).get("real_directory")!="not_verified":raise RuntimeError("Pre-authorization status was not truthful")
        print(json.dumps({"generated_compose":"verified","official_plugin":"pinned_first_eula_form",
                          "real_HA_REST_MCP":"verified_empty_unverified_directory","unconnected_account":"correctly_refused",
                          "owner_token_persisted":False,"private_binding":"loopback_only"},ensure_ascii=False))
    finally:
        subprocess.run(compose+["down"],capture_output=True,timeout=60,check=False)

if __name__=="__main__":main()
