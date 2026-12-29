#!/usr/bin/env python3
"""Owner-operated, preview-first HA Lite compatibility backend.

No packages/services/firewall/Tailnet changes; never start Docker automatically.
Only official, unmodified Xiaomi plugin into a genuine dedicated HA config.
No Xiaomi credentials, private Xiaomi API, or automatic EULA acceptance.
"""
import argparse
import getpass
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib import request, error
from private_files import private_directory, verify_private, write_private_new, PrivateFileError
from mhomebento import Gateway, Rejected, MIHOME_DIRECTORY_TEMPLATE, NoRedirect, secret_file, enrollment_preview

HA_IMAGE="ghcr.io/home-assistant/home-assistant:2026.12.4@sha256:c3df3045f5b54ba0d889fe0f584284fb0c0feb249e2cfd93c1908e831d6cbfea"
PLUGIN_URL="https://github.com/XiaoMi/ha_xiaomi_home.git"
PLUGIN_TAG="v0.5.0"
PLUGIN_SHA="75b3acb6325a3a8d295688b13904737d6738a6a5"
SCHEMA=1
LITE_CONFIG="""# Dedicated Home Assistant instance. Configure your real location in HA onboarding.
# No default_config; keep official plugin's required dependencies.
homeassistant:
  name: MHomeBento Lite
api:
frontend:
config:
http:
websocket_api:
webhook:
my:
network:
zeroconf:
ffmpeg:
persistent_notification:
"""
class LiteError(Exception):pass

def no_links(p):
    # Avoid following symlinks or NTFS junctions in an owner-selected write path.
    for part in [p,*p.parents]:
        try:st=part.lstat()
        except FileNotFoundError:continue
        if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
            raise LiteError("Symlink/reparse directory is not supported")
def path_ok(value,*,new):
    p=Path(value)
    if not p.is_absolute() or p==p.parent or ".." in p.parts or str(p).startswith("\\\\"):
        raise LiteError("Choose a dedicated absolute local directory")
    no_links(p)
    if new:
        if p.exists() or not p.parent.is_dir():raise LiteError("Choose a new directory with an existing parent")
    else:
        verify_private(p,directory=True)
    return p

def write_json(p,x):
    write_private_new(p,json.dumps(x,ensure_ascii=False,indent=2))
def mkprivate(p):
    private_directory(p);verify_private(p,directory=True)

def compose_text(port,project):
    # Fixed loopback host-port, no privileged/host network, no socket mount.
    return f"""name: {project}
services:
  ha:
    image: {HA_IMAGE}
    restart: unless-stopped
    ports:
      - "127.0.0.1:{port}:8123"
    volumes:
      - "./config:/config"
"""

def prepare(directory,port,apply=False):
    p=path_ok(directory,new=True)
    if type(port) is not int or not 1024<=port<=65535:raise LiteError("Choose a port in 1024-65535")
    project="mhomebento-lite-"+secrets.token_hex(5)
    result={"preview_only":not apply,"directory":str(p),"HA_image":HA_IMAGE,
            "ha_url":f"http://127.0.0.1:{port}","plugin":PLUGIN_TAG,
            "planned_files":["compose.yaml","config/configuration.yaml","gateway/config.json","gateway/read.token","gateway/control.token","deployment.json",".gitignore"],
            "authorization":"manual HA account setup, official Xiaomi EULA/OAuth and local HA token",
            "auto_start":False,"network_changes":False}
    if not apply:return result
    mkprivate(p)
    config=p/"config"; gateway=p/"gateway"
    mkprivate(config);mkprivate(gateway)
    write_private_new(p/"compose.yaml",compose_text(port,project))
    write_private_new(config/"configuration.yaml",LITE_CONFIG)
    write_private_new(p/".gitignore","config/\ngateway/\n.plugin-staging-*/\n.env\n")
    write_json(p/"deployment.json",{"schema":SCHEMA,"project":project,"port":port,"image":HA_IMAGE,"plugin_ref":PLUGIN_SHA})
    write_private_new(gateway/"read.token",secrets.token_urlsafe(40))
    write_private_new(gateway/"control.token",secrets.token_urlsafe(40))
    write_json(gateway/"config.json",{"backend":"ha","allow_writes":False,"dashboard_enabled":True,
        "read_token_file":"read.token","control_token_file":"control.token","ha_token_file":"ha.token",
        "ha_url":f"http://127.0.0.1:{port}","allowed_hosts":["127.0.0.1:9271","localhost:9271"],
        "allowed_origins":["http://127.0.0.1:9271","http://localhost:9271"],
        "history_enabled":False,"devices":[],"scenes":[]})
    result["compose_project"]=project
    return result

def existing(directory):
    p=path_ok(directory,new=False)
    for name in ("config","gateway"):
        no_links(p/name);verify_private(p/name,directory=True)
    for file in (p/"deployment.json",p/"compose.yaml",p/"gateway"/"config.json"):
        no_links(file);verify_private(file)
    meta=json.loads((p/"deployment.json").read_text(encoding="utf-8"))
    if (not isinstance(meta,dict) or set(meta)!={"schema","project","port","image","plugin_ref"} or
        meta["schema"]!=SCHEMA or meta["image"]!=HA_IMAGE or meta["plugin_ref"]!=PLUGIN_SHA or
        not isinstance(meta["project"],str) or not re.fullmatch(r"mhomebento-lite-[0-9a-f]{10}",meta["project"]) or
        type(meta["port"]) is not int or not 1024<=meta["port"]<=65535):
        raise LiteError("Invalid or changed deployment metadata")
    return p,meta

def run_git(*args,cwd=None):
    git=shutil.which("git")
    if not git:raise LiteError("Git required for the optional official plugin download")
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_LFS_SKIP_SMUDGE="1")
    # Do not use inherited custom Git settings, credentials, SSH or alternate object directories.
    for key in list(env):
        if key.startswith("GIT_") and key not in {"GIT_TERMINAL_PROMPT","GIT_CONFIG_NOSYSTEM","GIT_CONFIG_GLOBAL","GIT_LFS_SKIP_SMUDGE"}:env.pop(key)
    r=subprocess.run([git,"-c","credential.helper=","-c","protocol.file.allow=never",*args],
                     cwd=cwd,env=env,text=True,capture_output=True,timeout=180)
    if r.returncode:raise LiteError("Official plugin Git download or verification failed")
    return r.stdout.strip()

def plugin_target(p):
    config=p/"config"
    for mark in (".storage",".HA_VERSION","home-assistant.log","home-assistant_v2.db"):
        if (config/mark).exists() or (config/mark).is_symlink():raise LiteError("Existing HA runtime detected. Never overwrite or upgrade a running instance")
    components=config/"custom_components"
    no_links(components)
    if components.exists():verify_private(components,directory=True)
    target=components/"xiaomi_home"
    if target.exists() or target.is_symlink():raise LiteError("Existing Xiaomi Home plugin will not be overwritten")
    return components,target

def stage_plugin(directory,apply=False):
    p,meta=existing(directory);components,target=plugin_target(p)
    result={"preview_only":not apply,"source":PLUGIN_URL,"tag":PLUGIN_TAG,"commit":PLUGIN_SHA,
            "destination":str(target),"starts_HA":False,"account_login":False,"license_preserved":True}
    if not apply:return result
    # Public official repo only; pin exact commit; don't execute its scripts or use its SDK in this process.
    with tempfile.TemporaryDirectory(prefix=".plugin-staging-",dir=p) as tmp:
        repo=Path(tmp)/"official"
        run_git("clone","--depth","1","--branch",PLUGIN_TAG,"--no-recurse-submodules",PLUGIN_URL,str(repo))
        if run_git("-C",str(repo),"rev-parse","HEAD")!=PLUGIN_SHA:raise LiteError("Official Xiaomi plugin revision differs from reviewed release")
        src=repo/"custom_components"/"xiaomi_home";license_path=repo/"LICENSE.md"
        if not src.is_dir() or not license_path.is_file():raise LiteError("Official release structure changed")
        no_links(src);no_links(license_path)
        for item in src.rglob("*"):
            st=item.lstat()
            if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)) or getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
                raise LiteError("Unexpected link or special file in official plugin")
        manifest=json.loads((src/"manifest.json").read_text(encoding="utf-8"))
        if manifest.get("domain")!="xiaomi_home" or manifest.get("version")!=PLUGIN_TAG:
            raise LiteError("Official release manifest does not match pinned plugin")
        plugin_target(p) # Recheck before applying; no existing live or registered config.
        if not components.exists():mkprivate(components)
        stage=components/("mhomebento_stage_"+secrets.token_hex(6))
        # Copy into a fresh private directory; never overwrite the official plugin.
        mkprivate(stage)
        try:
            shutil.copytree(src,stage,dirs_exist_ok=True)
            # Preserve original license alongside the installed upstream files.
            shutil.copyfile(license_path,stage/"LICENSE.md")
            plugin_target(p)
            stage.rename(target)
        except Exception:
            # Do not touch a preexisting plugin or any production files.
            raise LiteError("Plugin staging stopped; review the dedicated staging directory") from None
    return dict(result,installed=True)

def api(base,path,token,body=None):
    headers={"Authorization":"Bearer "+token}
    data=None
    if body is not None:
        headers["Content-Type"]="application/json";data=json.dumps(body).encode()
    opener=request.build_opener(request.ProxyHandler({}),NoRedirect())
    try:
        with opener.open(request.Request(base+path,data=data,headers=headers),timeout=8) as resp:
            raw=resp.read(262145)
            if len(raw)>262144:raise LiteError("HA reply too large")
            return json.loads(raw)
    except (OSError,ValueError,TimeoutError):raise LiteError("HA API unavailable or token rejected; check local official setup") from None

def check_token(port,token):
    if not isinstance(token,str) or len(token)<32 or len(token)>8192 or any(ch.isspace() for ch in token):
        raise LiteError("Enter a valid local HA access token")
    base=f"http://127.0.0.1:{port}"
    response=api(base,"/api/",token)
    if not isinstance(response,dict) or response.get("message")!="API running.":raise LiteError("Unexpected authenticated HA API response")
    config=api(base,"/api/config",token)
    if not isinstance(config,dict) or not isinstance(config.get("components"),list) or "xiaomi_home" not in config["components"]:
        raise LiteError("Official Xiaomi Home integration is not loaded; finish account authorization in HA first")
    rows=api(base,"/api/template",token,{"template":MIHOME_DIRECTORY_TEMPLATE})
    if isinstance(rows,str):rows=json.loads(rows)
    if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):
        raise LiteError("Official directory could not be verified")
    return {"ha_api":"authenticated","xiaomi_home_component":"loaded","directory_reported_count":len(rows),
            "oauth_or_physical_verification":False}

def bind_token(directory,apply=False,reader=getpass.getpass):
    p,meta=existing(directory);local_config(p,meta);f=p/"gateway"/"ha.token"
    if f.exists() or f.is_symlink():raise LiteError("Existing HA token is never overwritten; review or rotate it locally")
    if not apply:return {"preview_only":True,"will_validate":"local authenticated HA API and Xiaomi Home directory","writes_token":False}
    if not sys.stdin.isatty() or not sys.stdout.isatty():raise LiteError("Local interactive terminal required; do not pass credentials through chat or command line")
    token=reader("HA long-lived access token (hidden): ").strip()
    report=check_token(meta["port"],token)
    write_private_new(f,token)
    return dict(report,preview_only=False,writes_token=True)

def local_config(p,meta):
    f=p/"gateway"/"config.json"
    cfg=json.loads(f.read_text(encoding="utf-8"))
    base=f"http://127.0.0.1:{meta['port']}"
    if (cfg.get("backend")!="ha" or cfg.get("ha_url")!=base or cfg.get("ha_token_file")!="ha.token" or
        cfg.get("read_token_file")!="read.token" or cfg.get("control_token_file")!="control.token"):
        raise LiteError("Gateway URL or token path is not the dedicated local HA instance")
    return cfg

def bound_gateway(p,meta):
    cfg=local_config(p,meta)
    token=secret_file(p/"gateway"/"ha.token")
    report=check_token(meta["port"],token)
    return Gateway(cfg,p/"gateway"),cfg,report

def status(directory):
    p,meta=existing(directory);base=f"http://127.0.0.1:{meta['port']}"
    report={"ha_url":base,"plugin_installed":(p/"config"/"custom_components"/"xiaomi_home"/"manifest.json").is_file(),
            "local_gateway_token_configured":False,"real_directory":"not_verified"}
    if not (p/"gateway"/"ha.token").exists():return report
    g,_,auth=bound_gateway(p,meta)
    report.update(auth)
    report["local_gateway_token_configured"]=True
    report["enrolled_verified"]=g.connection_status("read").get("enrolled_verified")
    report["real_directory"]="accessible_not_physical_control"
    return report

def catalog(directory):
    p,meta=existing(directory);g,_,_=bound_gateway(p,meta)
    # Local owner needs exact entity IDs for review. Never print backend DID or registry ID.
    rows=g.backend.discover()
    return {"review_required":True,"candidates":[{k:r[k] for k in ("entity_id","id","kind","name","room")} for r in rows]}

def enroll(directory,entities,all_devices,output="config-preview.json"):
    p,meta=existing(directory)
    if not re.fullmatch(r"config-[a-z0-9_-]{1,40}\.json",output):raise LiteError("Choose a new config-*.json file beside gateway config")
    f=p/"gateway"/output
    if f.exists() or f.is_symlink():raise LiteError("Existing preview will not be overwritten")
    if bool(entities)==bool(all_devices):raise LiteError("Choose exact --entity values or explicit --all")
    g,cfg,_=bound_gateway(p,meta)
    rows=g.backend.discover()
    proposed,added=enrollment_preview(cfg,{"review_required":True,"candidates":rows},None if all_devices else entities)
    Gateway(proposed,p/"gateway") # local validation only
    write_json(f,proposed)
    return {"preview_only":True,"added":len(added),"new_devices_read_only":True,"output":str(f),"running_gateway_unchanged":True}

def docker_diag():
    docker=shutil.which("docker")
    out={"docker_cli":bool(docker),"local_engine_verified":False,"compose_available":False}
    if not docker:return out
    def call(*args):
        r=subprocess.run([docker,*args],capture_output=True,text=True,timeout=12)
        if r.returncode:raise LiteError("Local Docker diagnostic unavailable")
        return r.stdout.strip()
    try:
        # Reject remote contexts before docker info or server inspection.
        if os.environ.get("DOCKER_HOST"):return dict(out,note="DOCKER_HOST override: not probing a potentially remote server")
        endpoint=json.loads(call("context","inspect","--format","{{json .Endpoints.docker.Host}}"))
        if not isinstance(endpoint,str) or not endpoint.startswith(("unix://","npipe://")):
            return dict(out,note="Remote Docker context: not probed")
        info=json.loads(call("info","--format","{{json .}}"))
        out.update(local_engine_verified=True,engine_os=info.get("OSType"),engine_arch=info.get("Architecture"),
                   memory_gib=round(info.get("MemTotal",0)/(1024**3),2),docker_version=info.get("ServerVersion"))
        out["compose_available"]=bool(call("compose","version","--short"))
    except (OSError,ValueError,LiteError,subprocess.TimeoutExpired):out["note"]="Local Docker unavailable or diagnostics failed"
    return out

def doctor():
    router=Path("/etc/openwrt_release").is_file()
    disk=round(shutil.disk_usage(Path.home()).free/(1024**3),2)
    arch=platform.machine().lower()
    result={"platform":platform.system(),"arch":arch,"openwrt":router,"home_free_gib":disk,
            "official_image_platforms":["linux/amd64","linux/arm64"],"recommended_host_ram_gib":2,
            "recommended_free_disk_gib":5,"docker":docker_diag()}
    if router or arch not in {"x86_64","amd64","aarch64","arm64"}:
        result["recommendation"]="Use a separate supported 64-bit always-on HA host; keep router as lightweight MCP client/gateway."
    else:result["recommendation"]="Use a local Linux Docker engine (Docker Desktop uses a Linux VM on macOS/Windows); review resources and localhost-only binding."
    return result

def main(argv=None):
    p=argparse.ArgumentParser(description="MHomeBento Lite: owner-operated official HA compatibility backend, not an independent Xiaomi login")
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("doctor")
    for name in ("prepare","plugin","bind-token","status","catalog","enroll-preview"):
        x=sub.add_parser(name);x.add_argument("--dir",type=Path,required=True)
        if name in ("prepare","plugin","bind-token"):x.add_argument("--apply",action="store_true")
        if name=="prepare":x.add_argument("--port",type=int,default=8123)
        if name=="enroll-preview":
            choice=x.add_mutually_exclusive_group(required=True);choice.add_argument("--entity",action="append",default=[]);choice.add_argument("--all",action="store_true")
            x.add_argument("--output",default="config-preview.json")
    a=p.parse_args(argv)
    try:
        if a.command=="doctor":result=doctor()
        elif a.command=="prepare":result=prepare(a.dir,a.port,a.apply)
        elif a.command=="plugin":result=stage_plugin(a.dir,a.apply)
        elif a.command=="bind-token":result=bind_token(a.dir,a.apply)
        elif a.command=="catalog":result=catalog(a.dir)
        elif a.command=="enroll-preview":result=enroll(a.dir,a.entity,a.all,a.output)
        else:result=status(a.dir)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except (LiteError,PrivateFileError,Rejected,OSError,ValueError,TypeError,KeyError,subprocess.TimeoutExpired) as exc:
        print("❌ "+(str(exc) if isinstance(exc,(LiteError,PrivateFileError,Rejected)) else "Local setup or validation failed"),file=sys.stderr)
        return 1
if __name__=="__main__":sys.exit(main())
