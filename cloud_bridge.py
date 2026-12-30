"""Optional read-only community Mi Home bridge. Separate installed executable, no copied upstream code."""
import asyncio
import hashlib
from importlib import metadata
import json
import os
import re
import stat
import subprocess
from pathlib import Path

CATEGORIES={"light":"light","ceiling-light":"light","ambient-light":"light","fan":"fan","air-purifier":"fan",
            "air-conditioner":"climate","temperature-humidity-sensor":"sensor","sensor":"sensor",
            "vacuum":"vacuum","robot-vacuum":"vacuum","curtain":"cover","humidifier":"humidifier","speaker":"media_player"}
DID=re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
MODEL=re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
READ_TOOLS=frozenset({"list_devices","get_device_status","get_device_capabilities"})
MAX_RESULT=262144

# Published categories are fixed local observations, not claims about actual
# cloud authorization expiry, physical connectivity, or device state.
BRIDGE_FAILURE_CATEGORIES=frozenset({
    "gateway_dependency_missing", "gateway_dependency_incompatible",
    "authorization_unverified", "provider_timeout", "provider_unreachable",
    "provider_contract_mismatch", "provider_response_invalid",
    "provider_read_failed", "unclassified",
})
GATEWAY_MCP_VERSION="1.29.0"

class BridgeError(Exception):
    def __init__(self, message, category="unclassified"):
        # Only fixed allowlisted values may cross the gateway diagnostic API.
        super().__init__(message)
        self.category=category if isinstance(category,str) and category in BRIDGE_FAILURE_CATEGORIES else "unclassified"


def check_gateway_mcp_runtime():
    """Check only the local gateway SDK; never start or inspect the provider.

    The separately installed provider may use a different SDK version. The
    gateway deliberately requires the pinned client contract used in this
    repository, in its own Python environment.
    """
    try:
        version=metadata.version("mcp")
    except metadata.PackageNotFoundError:
        raise BridgeError("Gateway MCP SDK missing; use a dedicated gateway venv with pinned mcp==1.29.0",
                          "gateway_dependency_missing") from None
    except Exception:
        raise BridgeError("Gateway MCP SDK metadata unavailable; check the dedicated gateway venv",
                          "gateway_dependency_incompatible") from None
    if version!=GATEWAY_MCP_VERSION:
        raise BridgeError("Gateway MCP SDK incompatible; use a dedicated gateway venv with pinned mcp==1.29.0",
                          "gateway_dependency_incompatible")
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.types import CallToolResult, Tool, ToolAnnotations
        import anyio
    except ImportError:
        raise BridgeError("Gateway MCP SDK/dependency import failed; install the pinned gateway requirements",
                          "gateway_dependency_missing") from None
    except Exception:
        raise BridgeError("Gateway MCP SDK import failed; check the dedicated gateway venv",
                          "gateway_dependency_incompatible") from None
    # Verify the actual imported model contract, not merely distribution
    # metadata (which alone cannot detect a shadowed or broken import).
    try:
        tool=Tool(name="gateway-probe", inputSchema={"type":"object","properties":{}},
                  annotations=ToolAnnotations(readOnlyHint=True))
        result=CallToolResult(content=[], isError=False, structuredContent={})
        if not (tool.inputSchema=={"type":"object","properties":{}} and
                tool.annotations.readOnlyHint is True and result.isError is False and
                result.structuredContent=={} and result.content==[] and
                all(callable(getattr(ClientSession,k,None)) for k in ("initialize","list_tools","call_tool")) and
                callable(StdioServerParameters) and callable(stdio_client) and callable(anyio.fail_after)):
            raise ValueError("Unexpected SDK contract")
    except Exception:
        raise BridgeError("Gateway MCP client contract incompatible; install the pinned gateway requirements",
                          "gateway_dependency_incompatible") from None


def bridge_failure_category(exc):
    """Map typed exceptions conservatively; do not inspect text or raw data.

    AnyIO may wrap one exception in nested ExceptionGroups. Retain a category
    only if every leaf agrees; a mixed/unknown failure stays unclassified.
    """
    if isinstance(exc,BridgeError):
        return exc.category
    if isinstance(exc,BaseExceptionGroup):
        cats={bridge_failure_category(child) for child in exc.exceptions}
        return next(iter(cats)) if len(cats)==1 else "unclassified"
    if isinstance(exc,(TimeoutError,subprocess.TimeoutExpired)):
        return "provider_timeout"
    if isinstance(exc,(ConnectionError,FileNotFoundError)):
        return "provider_unreachable"
    if isinstance(exc,json.JSONDecodeError):
        return "provider_response_invalid"
    # AnyIO stream errors are evidence of the transport failing, not of the
    # provider's cloud authorization or of a specific device going offline.
    try:
        import anyio
        if isinstance(exc,(anyio.BrokenResourceError,anyio.ClosedResourceError,anyio.EndOfStream)):
            return "provider_unreachable"
    except Exception:
        pass
    # SDK model validation errors report malformed protocol data. Never use
    # their potentially sensitive field values or error text.
    try:
        from pydantic import ValidationError
        if isinstance(exc,ValidationError):
            return "provider_response_invalid"
    except Exception:
        pass
    return "unclassified"


def private_file(path,optional=False):
    p=Path(path)
    if optional and not p.exists():return
    try:st=p.lstat()
    except OSError:raise BridgeError("Owner must prepare the private upstream configuration and authorization","authorization_unverified") from None
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077:
        raise BridgeError("Upstream configuration/credentials require owner-only regular files","authorization_unverified")

def cloud_candidates(raw,home):
    if not isinstance(raw,dict) or raw.get("ok") is not True or not isinstance(raw.get("devices"),list):
        raise BridgeError("Unavailable cloud directory","provider_response_invalid")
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
        if did in seen:raise BridgeError("Duplicate cloud device identity","provider_response_invalid")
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
        except Exception as exc:raise BridgeError("Community bridge read failed; check the local provider",bridge_failure_category(exc)) from None
    async def _call(self,name,args):
        check_gateway_mcp_runtime()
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
                        raise BridgeError("Expected upstream read-only tool contract not found","provider_contract_mismatch")
                    result=await session.call_tool(name,args)
                    if result.isError:raise BridgeError("Upstream read failed; check local provider","provider_read_failed")
                    data=result.structuredContent
                    if not isinstance(data,dict):
                        texts=[x.text for x in result.content if getattr(x,"type",None)=="text"]
                        if len(texts)!=1:raise BridgeError("Unexpected upstream data","provider_response_invalid")
                        if len(texts[0].encode())>MAX_RESULT:raise BridgeError("Upstream result too large","provider_response_invalid")
                        try:data=json.loads(texts[0])
                        except ValueError:raise BridgeError("Unexpected upstream data","provider_response_invalid") from None
                    if isinstance(data,dict) and "ok" not in data and isinstance(data.get("result"),dict):data=data["result"]
                    if not isinstance(data,dict) or data.get("ok") is not True or len(json.dumps(data,ensure_ascii=False).encode())>MAX_RESULT:
                        raise BridgeError("Upstream response missing or corrupted","provider_response_invalid")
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
            raise BridgeError("Cloud device identity not verified","provider_read_failed")
        if info.get("online") is not True or data.get("read_error"):return {"state":"unavailable","attributes":{}}
        props=data.get("properties")
        if not isinstance(props,dict):raise BridgeError("Cloud properties not available","provider_response_invalid")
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
