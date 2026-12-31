#!/usr/bin/env python3
"""Local owner-operated read-only connectivity check and stdio-to-HTTPS MCP bridge.

No external dependencies. The local read token is in an owner-only file. Never
forward arbitrary MCP methods, writes, redirects, login, or credentials in output.
"""
import argparse
import json
import sys
from http.client import HTTPException
from pathlib import Path
from urllib import request, parse, error
from mhomebento import NoRedirect, Rejected, secret_file, VERSIONS, VERSION

READ_TOOLS=frozenset({"get_gateway_info","list_devices","get_device_state","get_device_capabilities",
                      "get_device_compatibility","get_connection_status","get_device_profile","get_room_overview","get_device_history","get_home_snapshot","list_rooms","find_devices","list_scenes"})
MAX_LINE=65536
MAX_REPLY=1024*1024

class LinkError(Exception):pass

class ReadLink:
    def __init__(self,url,token_file):
        u=parse.urlsplit(url)
        if (u.scheme not in {"http","https"} or not u.hostname or u.username is not None or u.password is not None
                or u.path!="/mcp" or u.query or u.fragment):
            raise LinkError("Use an exact HTTP(S) MCP endpoint ending in /mcp (no embedded credentials, query or fragment)")
        if u.scheme=="http" and u.hostname not in {"localhost","127.0.0.1","::1"}:
            raise LinkError("Remote MCP requires trusted HTTPS")
        if u.port is not None and not 1<=u.port<=65535:raise LinkError("Invalid endpoint port")
        self.url=url
        try:self.token=secret_file(token_file)
        except (OSError,Rejected,AttributeError):raise LinkError("Read token requires a private owner-only file (POSIX mode or Windows ACL)") from None
        if len(self.token)<32:raise LinkError("Invalid token length")
        self.opener=request.build_opener(request.ProxyHandler({}),NoRedirect())
        self.protocol=VERSIONS[0]
        self.nonce=0
        self.info=None
        self.available={}
    def _request_progress(self,message,phase):
        """Optional local evidence hook; never emits a message, payload, or credential."""
        pass
    def send(self,message):
        self._request_progress(message,"request_preparing")
        header={"Authorization":"Bearer "+self.token,"Content-Type":"application/json",
                "Accept":"application/json, text/event-stream","MCP-Protocol-Version":self.protocol}
        data=json.dumps(message,ensure_ascii=False,allow_nan=False).encode()
        if len(data)>MAX_LINE:raise LinkError("MCP request exceeds limit")
        try:
            req=request.Request(self.url,data=data,headers=header)
            # Only this boundary establishes that transport may have attempted
            # the request. A local failure before it is different from any
            # socket/HTTP/response fault after it, even a connection refusal.
            self._request_progress(message,"transport_open_started")
            with self.opener.open(req,timeout=50) as response:
                self._request_progress(message,"http_response_started")
                if response.status==202 and "id" not in message:return None
                if response.headers.get_content_type()!="application/json":raise LinkError("Endpoint must return JSON Streamable HTTP; SSE responses are not supported")
                raw=response.read(MAX_REPLY+1)
                if len(raw)>MAX_REPLY:raise LinkError("MCP reply exceeds limit")
                obj=json.loads(raw)
        except error.HTTPError as ex:
            self._request_progress(message,"http_error_response_received")
            msg={401:"Read token not accepted",403:"Host, Origin or private proxy authorization rejected",404:"MCP endpoint not found",405:"MCP POST not supported"}.get(ex.code,"MCP HTTP request failed")
            raise LinkError(msg) from None
        except (OSError,ValueError,HTTPException):raise LinkError("MCP connection/TLS/JSON failure; check routing and service") from None
        if not isinstance(obj,dict) or obj.get("jsonrpc")!="2.0" or obj.get("id")!=message.get("id"):
            raise LinkError("Invalid MCP JSON-RPC response")
        self._request_progress(message,"rpc_envelope_received")
        return obj
    def rpc(self,method,params=None):
        self.nonce+=1
        msg={"jsonrpc":"2.0","id":self.nonce,"method":method,"params":params or {}}
        r=self.send(msg)
        if "error" in r or not isinstance(r.get("result"),dict):raise LinkError("MCP method rejected")
        return r["result"]
    def remote_tool(self,name,args=None):
        if name not in READ_TOOLS:raise LinkError("Read-only bridge refuses this tool")
        return self.rpc("tools/call",{"name":name,"arguments":args or {}})
    @staticmethod
    def decode_tool(result):
        try:
            if result["isError"]:raise LinkError("MCP read tool rejected")
            x=json.loads(result["content"][0]["text"])
            if not isinstance(x,dict):raise ValueError()
            return x
        except (KeyError,IndexError,TypeError,ValueError):raise LinkError("Unexpected MCP tool response") from None
    def check(self,device=None,expected_role="read_only"):
        if expected_role not in {"read_only","control"}:raise LinkError("Invalid expected role")
        init=self.rpc("initialize",{"protocolVersion":VERSIONS[0],"capabilities":{},"clientInfo":{"name":"MHomeBento-read-link","version":VERSION}})
        if init.get("protocolVersion") not in VERSIONS or init.get("serverInfo",{}).get("name")!="MHomeBento":
            raise LinkError("Endpoint is not a compatible MHomeBento gateway")
        self.protocol=init["protocolVersion"]
        self.send({"jsonrpc":"2.0","method":"notifications/initialized"})
        all_tools=self.rpc("tools/list").get("tools")
        if not isinstance(all_tools,list):raise LinkError("Invalid MCP tool catalog")
        self.available={t["name"]:t for t in all_tools if isinstance(t,dict) and t.get("name") in READ_TOOLS
                        and t.get("annotations",{}).get("readOnlyHint") is True}
        if "get_gateway_info" not in self.available:raise LinkError("Gateway version lacks required diagnostic tools")
        info=self.decode_tool(self.remote_tool("get_gateway_info"))
        pending=info.get("backend")=="standalone" and info.get("scope")=="awaiting_official_authorization"
        if pending:
            if (set(self.available)!={"get_gateway_info","get_connection_status"} or len(all_tools)!=2 or
                info.get("home_access_verified") is not False or info.get("simulated") is not False):
                raise LinkError("Unexpected standalone tool catalog or authorization state")
            if device:raise LinkError("No device connected; official Mi Home authorization pending")
        elif "get_device_compatibility" not in self.available:
            raise LinkError("Gateway version lacks required compatibility tools")
        write_tools={t.get("name") for t in all_tools if isinstance(t,dict) and isinstance(t.get("name"),str) and t.get("name") in {"set_device","run_scene","preview_batch","run_batch"}}
        if expected_role=="read_only":
            if info.get("mode")!="read_only" or write_tools:raise LinkError("Refusing a control token. Use the separate read token.")
        elif (info.get("mode")!="control" or not (info.get("scope") in {"xiaomi_home_only","simulation"} or (info.get("scope")=="experimental_mi_home" and info.get("backend")=="miot_lan"))
              or not {"set_device","run_scene"}<=write_tools):
            raise LinkError("Control catalog or authorized supported local/official/demo scope not available")
        self.info=info
        report={"connection":"verified","protocol":self.protocol,"gateway":info,"read_tools":sorted(self.available),
                "advertised_write_tools":sorted(write_tools),"expected_role":expected_role,"device_checked":False,
                "note":"MCP link and advertised role only; no actual appliance control or independent physical verification."}
        if pending:
            status=self.decode_tool(self.remote_tool("get_connection_status"))
            if (status.get("xiaomi_account_status")!="awaiting_official_authorization" or
                status.get("home_access_verified") is not False or status.get("directory_status")!="not_connected"):
                raise LinkError("Unexpected standalone authorization status")
            report.update(home_access_verified=False,authorization="awaiting_official_authorization",
                          note="MCP transport verified only. No Xiaomi account or appliances connected.")
        if device:
            result=self.decode_tool(self.remote_tool("get_device_compatibility",{"device_id":device}))
            report["device_checked"]=True
            # Only selected diagnostic fields; no names/state values or identifiers from the remote reply.
            report["device_compatibility"]={k:result.get(k) for k in ("read_status","backend_limit","detected_operations","currently_verified_operations","physical_verification")}
        return report
    def local_rpc(self,msg):
        def err(code,message):return {"jsonrpc":"2.0","id":msg.get("id") if isinstance(msg,dict) else None,"error":{"code":code,"message":message}}
        if not isinstance(msg,dict) or msg.get("jsonrpc")!="2.0" or not isinstance(msg.get("method"),str):return err(-32600,"Invalid request")
        if "id" not in msg:return None # never pass arbitrary client notifications through
        method=msg["method"];params=msg.get("params",{})
        if not isinstance(params,dict):return err(-32602,"Invalid params")
        try:
            if method=="initialize":
                v=params.get("protocolVersion")
                result={"protocolVersion":v if v in VERSIONS else self.protocol,
                        "capabilities":{"tools":{"listChanged":False}},"serverInfo":{"name":"MHomeBento-ReadLink","version":VERSION}}
            elif method=="ping":result={}
            elif method=="tools/list":result={"tools":list(self.available.values())}
            elif method=="tools/call":
                name=params.get("name");args=params.get("arguments",{})
                if not isinstance(name,str) or name not in self.available or not isinstance(args,dict):
                    return err(-32602,"Read-only bridge refuses this tool or arguments")
                result=self.remote_tool(name,args)
            else:return err(-32601,"Method not supported")
            return {"jsonrpc":"2.0","id":msg["id"],"result":result}
        except (LinkError,ValueError,TypeError):return err(-32000,"Read-only upstream request failed; check gateway")
    def serve(self):
        # Readline bound avoids unlimited buffers. Stdout reserved solely for JSON-RPC.
        while True:
            line=sys.stdin.buffer.readline(MAX_LINE+1)
            if not line:return
            if len(line)>MAX_LINE:raise LinkError("Oversize stdio frame; terminating")
            try:msg=json.loads(line)
            except ValueError:
                result={"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Parse error"}}
            else:result=self.local_rpc(msg)
            if result is not None:
                sys.stdout.write(json.dumps(result,ensure_ascii=False,allow_nan=False)+"\n");sys.stdout.flush()

def main():
    p=argparse.ArgumentParser(description="MHomeBento read-only MCP connection checker / stdio bridge")
    p.add_argument("command",choices=["check","stdio"])
    p.add_argument("--url",required=True);p.add_argument("--token-file",required=True,type=Path)
    p.add_argument("--device",help="Optional exact enrolled ID for check only")
    p.add_argument("--expect-control",action="store_true",help="Check control token and advertised write tools WITHOUT sending any write; check only")
    p.add_argument("--require-real-directory",action="store_true",help="Check only: fail unless an official HA directory is accessible and has at least one verified enrolled entity; not proof of physical control")
    a=p.parse_args()
    try:
        if (a.device or a.expect_control or a.require_real_directory) and a.command!="check":raise LinkError("Diagnostic flags apply only to check")
        link=ReadLink(a.url,a.token_file)
        report=link.check(a.device,"control" if a.expect_control else "read_only")
        if a.require_real_directory:
            if report["gateway"].get("scope")!="xiaomi_home_only":
                raise LinkError("Real official device directory not connected (standalone authorization pending, demo or legacy backend)")
            status=link.decode_tool(link.remote_tool("get_connection_status"))
            count=status.get("enrolled_verified")
            if status.get("directory_status")!="accessible" or type(count) is not int or count<1:
                raise LinkError("No verified enrolled entities in the official directory")
            report["real_directory_verified"]=True
        if a.command=="check":print(json.dumps(report,ensure_ascii=False,indent=2))
        else:link.serve()
    except (LinkError,ValueError,TypeError,AttributeError,KeyError):
        # Don't echo endpoints, tokens or remote responses; only known local error text.
        e=sys.exc_info()[1]
        print("❌ "+(str(e) if isinstance(e,LinkError) else "Invalid MCP data/configuration"),file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":sys.exit(main())
