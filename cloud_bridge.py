"""Optional read-only community Mi Home bridge. Separate installed executable, no copied upstream code."""
import asyncio
import hashlib
import json
import os
import re
import stat
from pathlib import Path

CATEGORIES={"light":"light","ceiling-light":"light","ambient-light":"light","fan":"fan","air-purifier":"fan",
            "air-conditioner":"climate","temperature-humidity-sensor":"sensor","sensor":"sensor",
            "vacuum":"vacuum","robot-vacuum":"vacuum","curtain":"cover","humidifier":"humidifier","speaker":"media_player"}
DID=re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
MODEL=re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
READ_TOOLS=frozenset({"list_devices","get_device_status","get_device_capabilities"})
MAX_RESULT=262144

class BridgeError(Exception):pass

def private_file(path,optional=False):
    p=Path(path)
    if optional and not p.exists():return
    try:st=p.lstat()
    except OSError:raise BridgeError("Owner must prepare the private upstream configuration and authorization")
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077:
        raise BridgeError("Upstream configuration/credentials require owner-only regular files")

def cloud_candidates(raw,home):
    if not isinstance(raw,dict) or raw.get("ok") is not True or not isinstance(raw.get("devices"),list):
        raise BridgeError("Unavailable cloud directory")
    out=[];seen=set()
    for x in raw["devices"]:
        if not isinstance(x,dict) or x.get("home")!=home or x.get("shared") is not False:continue
        did=x.get("did");model=x.get("model");category=x.get("category")
        if not isinstance(did,str) or not DID.fullmatch(did) or not isinstance(model,str) or not MODEL.fullmatch(model):continue
        kind=CATEGORIES.get(category)
        if not kind:continue
        # Exact MIoT device type must agree with the declared category; no guessing from model text.
        spec=x.get("spec_type","")
        if not isinstance(spec,str) or not spec.startswith("urn:miot-spec-v2:device:"+category+":"):continue
        if did in seen:raise BridgeError("Duplicate cloud device identity")
        seen.add(did)
        out.append({"id":"cloud_"+hashlib.sha256(did.encode()).hexdigest()[:16],"cloud_did":did,"model":model,
                    "category":category,"kind":kind,"name":str(x.get("name") or model)[:120],
                    "room":str(x.get("room") or "未分配")[:120],"allowed_ops":[]})
    return out

class CommunityMijia:
    def __init__(self,c,base):
        if c.get("allow_writes") is True:raise BridgeError("Experimental community cloud backend is strictly read-only")
        self.home=c.get("cloud_home")
        if not isinstance(self.home,str) or not self.home.strip() or len(self.home)>120:raise BridgeError("An exact owner-selected cloud home is required")
        self.executable=Path(c.get("cloud_executable",""))
        if not self.executable.is_absolute() or self.executable.name!="mijia-mcp" or not self.executable.is_file() or not os.access(self.executable,os.X_OK):
            raise BridgeError("Set cloud_executable to the absolute path of a separately installed mijia-mcp")
        self.state=(base/c["cloud_state_dir"]).resolve()
        self.config=(base/c["cloud_config_file"]).resolve()
        self.auth=(base/c["cloud_auth_file"]).resolve()
        if not self.state.is_dir():raise BridgeError("Create an owner-only state directory first")
        info=self.state.stat()
        if info.st_uid!=os.getuid() or info.st_mode & 0o077:raise BridgeError("State directory must be owner-only")
        private_file(self.config);private_file(self.auth)
        try:
            import tomllib
            cfg=tomllib.loads(self.config.read_text())
        except (ImportError,ValueError,OSError):raise BridgeError("Cloud adapter requires Python 3.11+ and valid upstream TOML")
        control=cfg.get("control",{})
        if any(control.get(k) is not False for k in ("enabled","allow_dangerous","allow_scenes")):
            raise BridgeError("Explicitly disable all upstream control and scene permissions")
        # Do not start any session or query the private account on configuration check.
    def call(self,name,args):
        if name not in READ_TOOLS:raise BridgeError("Upstream method not permitted")
        try:return asyncio.run(self._call(name,args))
        except BridgeError:raise
        except Exception:raise BridgeError("Community bridge unavailable or authorization expired; check locally") from None
    async def _call(self,name,args):
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        import anyio
        # The optional third-party component is invoked as a distinct local MCP process.
        # Only private, explicit configuration paths are passed; no account data in command arguments.
        params=StdioServerParameters(command=str(self.executable),args=[],env={"MIJIA_MCP_STATE_DIR":str(self.state),
                "MIJIA_MCP_CONFIG":str(self.config),"MIJIA_MCP_AUTH":str(self.auth)})
        with open(os.devnull,"w") as err, anyio.fail_after(20):
            async with stdio_client(params,errlog=err) as (read,write):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    ts=await session.list_tools()
                    lookup={t.name:t for t in ts.tools}
                    chosen=lookup.get(name)
                    if chosen is None or chosen.annotations is None or chosen.annotations.readOnlyHint is not True:
                        raise BridgeError("Expected upstream read-only tool contract not found")
                    result=await session.call_tool(name,args)
                    if result.isError:raise BridgeError("Upstream read failed; verify authorization locally")
                    data=result.structuredContent
                    if not isinstance(data,dict):
                        texts=[x.text for x in result.content if getattr(x,"type",None)=="text"]
                        if len(texts)!=1:raise BridgeError("Unexpected upstream data")
                        if len(texts[0].encode())>MAX_RESULT:raise BridgeError("Upstream result too large")
                        data=json.loads(texts[0])
                    if isinstance(data,dict) and "ok" not in data and isinstance(data.get("result"),dict):data=data["result"]
                    if not isinstance(data,dict) or data.get("ok") is not True or len(json.dumps(data,ensure_ascii=False).encode())>MAX_RESULT:
                        raise BridgeError("Upstream response missing or corrupted")
                    return data
    def discover(self):
        return cloud_candidates(self.call("list_devices",{"home":self.home}),self.home)
    def read(self,d):
        data=self.call("get_device_status",{"device":d["cloud_did"]})
        info=data.get("device",{})
        # Upstream has fuzzy name matching. Never accept any return unless exact DID, model, home,
        # category and non-shared status all agree. Never expose raw result, tokens, or device IDs.
        if (info.get("did")!=d["cloud_did"] or info.get("model")!=d["model"] or info.get("home")!=self.home
            or info.get("category")!=d["category"] or info.get("shared") is not False):
            raise BridgeError("Cloud device identity not verified")
        if info.get("online") is not True or data.get("read_error"):return {"state":"unavailable","attributes":{}}
        props=data.get("properties")
        if not isinstance(props,dict):raise BridgeError("Cloud properties not available")
        # Only typed, well-known benign metrics; never pass arbitrary strings, errors or raw results.
        attrs={}
        for names,dest in [(("temperature","indoor-temperature"),"temperature"),(("relative-humidity","humidity"),"humidity"),
                           (("brightness",),"brightness_native"),(("color-temperature",),"color_temp_kelvin"),
                           (("battery-level",),"battery_level"),(("pm2.5-density","pm25-density"),"pm25"),
                           (("target-temperature",),"target_temperature"),(("fan-level",),"fan_level_native")]:
            values=[props[n] for n in names if n in props and type(props[n]) in (int,float)]
            if values and all(v==values[0] for v in values):attrs[dest]=values[0]
        power=[props[n] for n in ("on","power") if type(props.get(n)) is bool]
        state=("on" if power[0] else "off") if power and all(v==power[0] for v in power) else "unknown"
        return {"state":state,"attributes":attrs,"source":"community_cloud_read_only","note":"Properties as returned by upstream; units not assumed for native values."}
    def set(self,d,op,value):raise BridgeError("Community cloud writes disabled")
