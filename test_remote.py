"""Remote-client contract using the actual MCP SDK and simulated household only."""
import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import MagicMock
import mhomebento as h
from mcp_client import ReadLink,LinkError

class RemoteContract(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config";h.init(self.root)
        c=json.loads((self.root/"config.json").read_text(encoding="utf-8"));c["allow_writes"]=True
        self.cases=[("lamp_on","light","power",True),("lamp_dim","light","brightness",45),("lamp_kelvin","light","color_temperature",3500),
                    ("fan_on","fan","power",True),("fan_speed","fan","percentage",50),("ac","climate","cool_temperature",24),
                    ("vac_start","vacuum","vacuum_start",True),("vac_pause","vacuum","vacuum_pause",True),("vac_dock","vacuum","vacuum_dock",True)]
        c["devices"]=[{"id":id,"name":id,"room":"Demo","kind":kind,"allowed_ops":[op]} for id,kind,op,_ in self.cases]
        c["devices"].append({"id":"scene_light","name":"Scene light","room":"Demo","kind":"light","allowed_ops":["power"]})
        c["scenes"]=[{"id":"test_scene","name":"Test scene","actions":[{"device_id":"scene_light","operation":"power","value":True}]}]
        self.server=HTTPServer(("127.0.0.1",0),h.Handler);host=f"127.0.0.1:{self.server.server_port}";c["allowed_hosts"]=[host]
        self.g=h.Gateway(c,self.root);self.server.gateway=self.g
        self.g.backend.states["vac_pause"]["state"]="cleaning";self.g.backend.states["vac_dock"]["state"]="cleaning"
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f"http://{host}/mcp";self.read=self.root/"read.token";self.control=self.root/"control.token"
    def test_control_probe_never_executes(self):
        self.g.backend.set=MagicMock()
        report=ReadLink(self.url,self.control).check("lamp_dim","control")
        self.assertEqual(report["gateway"]["mode"],"control")
        self.assertEqual(report["advertised_write_tools"],["preview_batch","run_batch","run_scene","set_device"])
        self.assertIn("brightness",report["device_compatibility"]["currently_verified_operations"])
        self.g.backend.set.assert_not_called()
        with self.assertRaises(LinkError):ReadLink(self.url,self.read).check(expected_role="control")
        with self.assertRaises(LinkError):ReadLink(self.url,self.control).check()
    def test_actual_sdk_all_supported_demo_operations_and_scene(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        async def run():
            async with httpx.AsyncClient(headers={"Authorization":"Bearer "+self.control.read_text().strip()},trust_env=False) as client:
                async with streamable_http_client(self.url,http_client=client) as (rd,wr,_):
                    async with ClientSession(rd,wr) as session:
                        await session.initialize()
                        for id,kind,op,val in self.cases:
                            cap=await session.call_tool("get_device_compatibility",{"device_id":id})
                            self.assertFalse(cap.isError)
                            self.assertIn(op,json.loads(cap.content[0].text)["currently_verified_operations"])
                            result=await session.call_tool("set_device",{"device_id":id,"operation":op,"value":val})
                            self.assertFalse(result.isError,(id,result.content))
                            self.assertEqual(json.loads(result.content[0].text)["status"],"state_matches")
                        preview=await session.call_tool("preview_scene",{"scene_id":"test_scene"})
                        ticket=json.loads(preview.content[0].text)["preview_id"]
                        done=await session.call_tool("run_scene",{"scene_id":"test_scene","preview_id":ticket})
                        self.assertEqual(json.loads(done.content[0].text)["status"],"all_reported_states_match")
                        duplicate=await session.call_tool("run_scene",{"scene_id":"test_scene","preview_id":ticket})
                        self.assertTrue(duplicate.isError)
        asyncio.run(run())
        self.assertEqual(self.g.backend.states["scene_light"]["state"],"on")
    def test_actual_sdk_read_cannot_invoke_controls(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        self.g.backend.set=MagicMock()
        async def run():
            async with httpx.AsyncClient(headers={"Authorization":"Bearer "+self.read.read_text().strip()},trust_env=False) as client:
                async with streamable_http_client(self.url,http_client=client) as (rd,wr,_):
                    async with ClientSession(rd,wr) as session:
                        await session.initialize()
                        tools={x.name for x in (await session.list_tools()).tools}
                        self.assertNotIn("set_device",tools);self.assertNotIn("run_scene",tools)
                        r=await session.call_tool("set_device",{"device_id":"lamp_on","operation":"power","value":True})
                        self.assertTrue(r.isError)
        asyncio.run(run());self.g.backend.set.assert_not_called()

if __name__=="__main__":unittest.main()
