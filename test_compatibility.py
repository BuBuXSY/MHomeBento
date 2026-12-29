"""v0.5 cross-transport acceptance tests against the actual gateway HTTP server."""
import asyncio
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from unittest.mock import MagicMock
import mhomebento as h
import mcp_client as c

class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config";h.init(self.root)
        self.cfg=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.cfg["allow_writes"]=True
        self.cfg["devices"] += [{"id":"fan","name":"Fan","room":"Study","kind":"fan","allowed_ops":["power","percentage"]},
            {"id":"climate","name":"AC","room":"Study","kind":"climate","allowed_ops":["cool_temperature"]}]
        self.s=HTTPServer(("127.0.0.1",0),h.Handler)
        self.host=f"127.0.0.1:{self.s.server_port}"
        self.cfg["allowed_hosts"]=[self.host]
        self.g=h.Gateway(self.cfg,self.root);self.s.gateway=self.g
        threading.Thread(target=self.s.serve_forever,daemon=True).start()
        self.addCleanup(self.s.server_close);self.addCleanup(self.s.shutdown)
        self.url=f"http://{self.host}/mcp"
        self.token=self.root/"read.token"
        self.script=str(Path(c.__file__).resolve())
    def link(self,file=None):return c.ReadLink(self.url,file or self.token)
    def test_real_http_connection_check_and_device(self):
        link=self.link();report=link.check("living_room_light")
        self.assertEqual(report["connection"],"verified")
        self.assertEqual(report["gateway"]["mode"],"read_only")
        self.assertEqual(report["device_compatibility"]["read_status"],"reported")
        self.assertNotIn("set_device",report["read_tools"])
        self.assertNotIn("preview_scene",report["read_tools"])
        self.assertNotIn(self.token.read_text().strip(),json.dumps(report))
    def test_wrong_token_and_control_token_are_refused(self):
        wrong=self.root/"bad.token";h.write_new(wrong,"x"*40)
        with self.assertRaises(c.LinkError):self.link(wrong).check()
        with self.assertRaises(c.LinkError):self.link(self.root/"control.token").check()
    def test_non_tls_remote_rejected_and_endpoint_validation(self):
        for url in ("http://192.168.1.22/mcp","https://example.invalid/mcp?token=x",
                    "https://token@example.invalid/mcp","https://example.invalid/else","ftp://example.invalid/mcp"):
            with self.subTest(url=url),self.assertRaises(c.LinkError):c.ReadLink(url,self.token)
    def test_redirect_never_forwards_token(self):
        class Redirect(BaseHTTPRequestHandler):
            calls=[]
            def log_message(self,*args):pass
            def do_POST(self):
                type(self).calls.append(self.path)
                self.send_response(307);self.send_header("Location","/else");self.end_headers()
        server=HTTPServer(("127.0.0.1",0),Redirect)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        link=c.ReadLink(f"http://127.0.0.1:{server.server_port}/mcp",self.token)
        with self.assertRaises(c.LinkError):link.check()
        self.assertEqual(Redirect.calls,["/mcp"])
    def test_offline_distinct_from_off(self):
        self.g.backend.states["living_room_light"]["state"]="unavailable"
        r=self.g.tool("get_device_compatibility",{"device_id":"living_room_light"},"control")
        self.assertEqual(r["read_status"],"unavailable")
        self.assertEqual(r["currently_verified_operations"],{})
        self.assertFalse(r["physical_verification"])
        self.g.backend.states["living_room_light"]["state"]="off"
        r=self.g.tool("get_device_compatibility",{"device_id":"living_room_light"},"control")
        self.assertEqual(r["read_status"],"reported")
        self.assertIn("power",r["currently_verified_operations"])
    def test_fan_speed_requires_feature_and_valid_value(self):
        d=self.g.devices["fan"]
        self.assertIn("percentage",self.g.supported(d,self.g.backend.read(d)))
        self.g.backend.states["fan"]["attributes"]["supported_features"]=0
        self.assertNotIn("percentage",self.g.supported(d,self.g.backend.read(d)))
        self.g.backend.states["fan"]["attributes"].update(supported_features=1,percentage=None)
        self.assertNotIn("percentage",self.g.supported(d,self.g.backend.read(d)))
    def test_climate_finite_and_integer_bounds(self):
        d=self.g.devices["climate"]
        self.g.backend.states["climate"]["attributes"].update(min_temp=18.5,max_temp=26.5)
        x=self.g.supported(d,self.g.backend.read(d))["cool_temperature"]
        self.assertEqual((x["minimum"],x["maximum"]),(19,26))
        self.g.backend.states["climate"]["attributes"]["max_temp"]=float("nan")
        self.assertNotIn("cool_temperature",self.g.supported(d,self.g.backend.read(d)))
    def test_role_never_grants_read_client_operation(self):
        self.g.backend.set=MagicMock()
        link=self.link();link.check()
        r=link.local_rpc({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"set_device","arguments":{"device_id":"living_room_light","operation":"power","value":True}}})
        self.assertIn("error",r)
        result=link.local_rpc({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_device_compatibility","arguments":{"device_id":"fan"}}})
        x=link.decode_tool(result["result"])
        self.assertEqual(x["currently_verified_operations"],{})
        self.assertIn("percentage",x["detected_operations"])
        self.g.backend.set.assert_not_called()
    def test_real_sdk_stdio_to_http_bridge(self):
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        async def run():
            params=StdioServerParameters(command=sys.executable,args=[self.script,"stdio","--url",self.url,"--token-file",str(self.token)])
            async with stdio_client(params) as (rd,wr):
                async with ClientSession(rd,wr) as session:
                    ready=await session.initialize()
                    self.assertEqual(ready.serverInfo.name,"MHomeBento-ReadLink")
                    tools=(await session.list_tools()).tools
                    self.assertIn("get_device_compatibility",[t.name for t in tools])
                    self.assertNotIn("set_device",[t.name for t in tools])
                    result=await session.call_tool("get_device_compatibility",{"device_id":"fan"})
                    self.assertFalse(result.isError)
                    self.assertEqual(json.loads(result.content[0].text)["read_status"],"reported")
        asyncio.run(run())
    def test_cli_link_has_no_secret_output(self):
        r=subprocess.run([sys.executable,self.script,"check","--url",self.url,"--token-file",str(self.token)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(json.loads(r.stdout)["connection"],"verified")
        self.assertNotIn(self.token.read_text().strip(),r.stdout+r.stderr)
    def test_backend_page_size_never_skips(self):
        # Simulate a slow backend with demo data; no real network or device action.
        self.g.kind="ha";self.g.backend.snapshot=lambda ds:{d["id"]:self.g.backend.read(d) for d in ds}
        r=self.g.tool("get_home_snapshot",{"limit":10},"read")
        self.assertEqual(len(r["devices"]),3);self.assertEqual(r["next_offset"],3)
        r2=self.g.tool("get_home_snapshot",{"offset":r["next_offset"],"limit":10},"read")
        ids=[x["device"]["id"] for x in r["devices"]+r2["devices"]]
        self.assertEqual(ids,list(self.g.devices));self.assertIsNone(r2["next_offset"])
    def test_compatibility_backend_failure_is_explicit(self):
        self.g.backend.read=MagicMock(side_effect=h.Rejected("timeout"))
        r=self.g.tool("get_device_compatibility",{"device_id":"fan"},"read")
        self.assertEqual(r["read_status"],"unavailable")
        self.assertFalse(r["physical_verification"])

if __name__=="__main__":unittest.main()
