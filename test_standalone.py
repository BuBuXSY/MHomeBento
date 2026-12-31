"""Independent unauthorised runtime: no appliances, no provider API calls."""
import asyncio
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
import mhomebento as h
import mhome as terminal
from mcp_client import ReadLink, LinkError

class StandaloneTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private"
        h.init(self.root,"standalone")
        self.cfg=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.token=self.root/"read.token"
    def serve(self):
        server=HTTPServer(("127.0.0.1",0),h.Handler)
        self.addCleanup(server.server_close)
        self.cfg["allowed_hosts"]=[f"127.0.0.1:{server.server_port}"]
        server.gateway=h.Gateway(self.cfg,self.root)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/mcp"
    def test_init_no_control_token_no_backend_and_no_overwrite(self):
        self.assertTrue(self.token.is_file())
        self.assertFalse((self.root/"control.token").exists())
        with patch.object(h,"Demo", side_effect=AssertionError("no demo")), patch.object(h,"HomeAssistant",side_effect=AssertionError("no HA")):
            g=h.Gateway(self.cfg,self.root)
        self.assertIsNone(g.backend)
        self.assertEqual(g.tool("get_connection_status",{},"read")["directory_status"],"not_connected")
        self.assertIsNone(g.tool("get_gateway_info",{},"read")["devices"])
        with self.assertRaises(h.Rejected):h.init(self.root,"standalone")
    def test_authorization_path_actual_readlink_and_fixed_blocker(self):
        url=self.serve()
        link=ReadLink(url,self.token)
        report=link.check()
        path=report["gateway"]["authorization_path"]
        self.assertEqual(path["status"],"awaiting_official_authorization")
        self.assertEqual(path["route"],"none")
        self.assertIsNone(path["visible_enrolled_devices"])
        self.assertFalse(path["backend_has_real_control_route"])
        self.assertFalse(path["upstream_authorization_verified"])
        self.assertEqual(path["summary_network_calls"],0)
        self.assertEqual(path["summary_control_commands_sent"],0)
        self.assertEqual(path,link.decode_tool(link.remote_tool("get_connection_status"))["authorization_path"])
        self.assertNotIn(self.token.read_text().strip(),json.dumps(path))
        self.assertEqual(set(link.available),{"get_gateway_info","get_connection_status"})

    def test_standalone_rejects_real_device_or_control_config(self):
        cases={"allow_writes":True,"dashboard_enabled":True,"history_enabled":True,
               "devices":[{"id":"lamp"}],"clients":[{}],"scenes":[{}],
               "ha_url":"http://localhost:8123","ha_token_file":"read.token",
               "control_token_file":"read.token","experimental_mi_home":True}
        for key,val in cases.items():
            with self.subTest(key=key), self.assertRaises(h.Rejected):
                h.Gateway(dict(self.cfg,**{key:val}),self.root)
    def test_catalog_and_direct_rpc_are_fail_closed(self):
        g=h.Gateway(self.cfg,self.root)
        self.assertEqual({t["name"] for t in g.tools("read")},{"get_gateway_info","get_connection_status"})
        for name in {t["name"] for t in h.TOOLS}-{"get_gateway_info","get_connection_status"}:
            with self.subTest(name=name), self.assertRaises(h.Rejected):
                g.tool(name,{},"read")
        self.assertFalse(g.can_write("control"))
    def test_actual_http_readlink_and_terminal(self):
        url=self.serve()
        link=ReadLink(url,self.token)
        report=link.check()
        self.assertEqual(report["connection"],"verified")
        self.assertFalse(report["home_access_verified"])
        self.assertEqual(report["authorization"],"awaiting_official_authorization")
        with self.assertRaises(LinkError):link.check(expected_role="control")
        with self.assertRaises(LinkError):link.check("lamp")
        cmd=[sys.executable,str(Path(terminal.__file__).resolve()),"--url",url,"--token-file",str(self.token)]
        out=subprocess.run(cmd+["auth"],capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertIn("尚未接入",out.stdout)
        self.assertNotIn(self.token.read_text().strip(),out.stdout)
        out=subprocess.run(cmd+["devices"],capture_output=True,text=True,encoding="utf-8")
        self.assertNotEqual(out.returncode,0)
        import mcp_client
        check=[sys.executable,str(Path(mcp_client.__file__).resolve()),"check","--url",url,"--token-file",str(self.token)]
        result=subprocess.run(check+["--require-real-directory"],capture_output=True,text=True,encoding="utf-8")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("not connected",result.stderr)
    def test_actual_sdk_status_not_appliance_catalog(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        url=self.serve()
        async def run():
            async with httpx.AsyncClient(headers={"Authorization":"Bearer "+self.token.read_text().strip()},trust_env=False) as client:
                async with streamable_http_client(url,http_client=client) as (rd,wr,_):
                    async with ClientSession(rd,wr) as session:
                        await session.initialize()
                        self.assertEqual({x.name for x in (await session.list_tools()).tools},{"get_gateway_info","get_connection_status"})
                        state=json.loads((await session.call_tool("get_connection_status",{})).content[0].text)
                        self.assertFalse(state["home_access_verified"])
                        self.assertTrue((await session.call_tool("set_device",{"device_id":"lamp","operation":"power","value":True})).isError)
        asyncio.run(run())

if __name__=="__main__":unittest.main()
