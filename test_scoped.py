"""Security regression: exact client scopes, expiry, previews, no real appliance calls."""
import asyncio
import copy
import json
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import MagicMock
import mhomebento as h
from mcp_client import ReadLink

class ScopedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"private-config";h.init(self.root)
        self.path=self.root/"config.json"
        self.cfg=json.loads(self.path.read_text(encoding="utf-8"));self.cfg["allow_writes"]=True
        self.lamp="living_room_light";self.sensor="room_temperature"
        self.cfg["devices"].append({"id":"fan","name":"Fan","room":"Study","kind":"fan","allowed_ops":["power","percentage"],"record_history":True})
        self.cfg["scenes"]=[{"id":"one","name":"Lamp scene","actions":[{"device_id":self.lamp,"operation":"power","value":True}]},
            {"id":"both","name":"Mixed room","actions":[{"device_id":self.lamp,"operation":"power","value":True},{"device_id":"fan","operation":"power","value":True}]}]
        self.cfg["clients"]=[]
        for id,scope in (("muse",{self.lamp:["power"]}),("codex",{"fan":["power","percentage"]}),("viewer",{self.sensor:[]})):
            h.write_new(self.root/f"client-{id}.token",id*12)
            self.cfg["clients"].append({"id":id,"token_file":f"client-{id}.token","expires_at":(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),"devices":scope})
        self.g=h.Gateway(self.cfg,self.root)
    def role(self,name):return self.g.role("Bearer "+(self.root/f"client-{name}.token").read_text().strip())
    def test_scoped_catalog_and_no_hidden_devices(self):
        role=self.role("muse");self.assertEqual(role,"client:muse")
        out=self.g.tool("get_gateway_info",{},role)
        self.assertEqual((out["devices"],out["rooms"],out["scenes"],out["client_id"]),(1,1,1,"muse"))
        self.assertEqual([x["id"] for x in self.g.tool("list_devices",{},role)["devices"]],[self.lamp])
        self.assertEqual(self.g.tool("get_home_snapshot",{},role)["total"],1)
        self.assertEqual(self.g.tool("find_devices",{"name":"Fan"},role)["devices"],[])
        self.assertEqual([s["id"] for s in self.g.tool("list_scenes",{},role)["scenes"]],["one"])
        for tool in ("get_device_state","get_device_profile","get_device_capabilities","get_device_compatibility","get_device_history"):
            with self.assertRaises(h.Rejected):self.g.tool(tool,{"device_id":"fan"},role)
        with self.assertRaises(h.Rejected):self.g.tool("get_room_overview",{"room":"Study"},role)
    def test_authorization_summary_scope_and_no_appliance_io(self):
        self.g.backend.read=MagicMock(side_effect=AssertionError("no device read"))
        self.g.backend.set=MagicMock(side_effect=AssertionError("no device write"))
        for role,visible,grants,catalog in (
            ("read",3,0,False),("control",3,2,True),
            (self.role("muse"),1,1,True),(self.role("viewer"),1,0,False)
        ):
            with self.subTest(role=role):
                summary=self.g.tool("get_gateway_info",{},role)["authorization_path"]
                self.assertEqual(summary["status"],"simulation_only")
                self.assertEqual(summary["visible_enrolled_devices"],visible)
                self.assertEqual(summary["visible_devices_with_operation_grants"],grants)
                self.assertEqual(summary["credential_control_catalog"],catalog)
                for key in ("backend_has_real_control_route","upstream_authorization_verified",
                            "device_capability_verified","physical_verification"):
                    self.assertIs(summary[key],False)
                self.assertEqual(summary["summary_network_calls"],0)
                self.assertEqual(summary["summary_control_commands_sent"],0)
                for private in ("living_room_light","room_temperature","Study","muse","codex","viewer"):
                    self.assertNotIn(private,json.dumps(summary))
        self.g.backend.read.assert_not_called();self.g.backend.set.assert_not_called()
        self.g.clients[self.role("viewer")]["expires"]=time.time()-1
        with self.assertRaises(h.Rejected):
            self.g.authorization_path("client:viewer")

    def test_scope_limits_actual_control(self):
        role=self.role("muse")
        info=self.g.tool("get_device_compatibility",{"device_id":self.lamp},role)
        self.assertEqual(set(info["currently_verified_operations"]),{"power"})
        self.assertIn("brightness",info["detected_operations"])
        self.g.backend.set=MagicMock()
        for id,op,val in ((self.lamp,"brightness",50),("fan","power",True)):
            with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":id,"operation":op,"value":val},role)
        self.g.backend.set.assert_not_called()
    def test_viewer_read_only_even_global_writes_enabled(self):
        role=self.role("viewer")
        self.assertEqual(self.g.tool("get_gateway_info",{},role)["mode"],"read_only")
        names={t["name"] for t in self.g.tools(role)}
        self.assertFalse(names&{"set_device","run_scene","preview_batch","run_batch"})
        self.assertEqual(self.g.tool("get_device_state",{"device_id":self.sensor},role)["state"],"24.1")
    def test_global_write_kill_switch_preserves_scoped_reads(self):
        g=h.Gateway(dict(self.cfg,allow_writes=False),self.root)
        role=g.role("Bearer "+(self.root/"client-muse.token").read_text().strip())
        self.assertEqual(g.tool("get_gateway_info",{},role)["mode"],"read_only")
        self.assertEqual(g.tool("get_device_state",{"device_id":self.lamp},role)["state"],"off")
        with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":self.lamp,"operation":"power","value":True},role)
    def test_token_expiry_denies_auth_and_in_flight_tools(self):
        role=self.role("muse");self.g.clients[role]["expires"]=time.time()-1
        self.assertIsNone(self.role("muse"))
        with self.assertRaises(h.Rejected):self.g.tool("list_devices",{},role)
    def test_config_rejects_unknown_scope_escalation_and_duplicate_token(self):
        for changes in ({"devices":{self.lamp:["cool_temperature"]}},{"devices":{"unregistered":[]}},{"token_file":"read.token"},{"expires_at":"2027-01-01"}):
            cfg=copy.deepcopy(self.cfg);cfg["clients"][0].update(changes)
            with self.assertRaises(h.Rejected):h.Gateway(cfg,self.root)
        (self.root/"client-muse.token").write_text((self.root/"read.token").read_text(),encoding="utf-8")
        with self.assertRaises(h.Rejected):h.Gateway(self.cfg,self.root)
    def test_scoped_scene_token_is_bound_to_client(self):
        muse=self.role("muse");codex=self.role("codex")
        p=self.g.tool("preview_scene",{"scene_id":"one"},muse)
        with self.assertRaises(h.Rejected):self.g.tool("run_scene",{"scene_id":"one","preview_id":p["preview_id"]},"control")
        with self.assertRaises(h.Rejected):self.g.tool("run_scene",{"scene_id":"one","preview_id":p["preview_id"]},codex)
        self.assertEqual(self.g.tool("run_scene",{"scene_id":"one","preview_id":p["preview_id"]},muse)["status"],"all_reported_states_match")
        with self.assertRaises(h.Rejected):self.g.tool("run_scene",{"scene_id":"one","preview_id":p["preview_id"]},muse)
    def test_batch_all_preflight_before_action_and_no_cross_client(self):
        actions=[{"device_id":self.lamp,"operation":"power","value":True},{"device_id":"fan","operation":"power","value":True}]
        self.g.backend.set=MagicMock(wraps=self.g.backend.set)
        with self.assertRaises(h.Rejected):self.g.tool("preview_batch",{"actions":actions},self.role("muse"))
        self.g.backend.set.assert_not_called()
        p=self.g.tool("preview_batch",{"actions":actions},"control")
        self.g.backend.set.assert_not_called()
        with self.assertRaises(h.Rejected):self.g.tool("run_batch",{"preview_id":p["preview_id"]},self.role("muse"))
        self.g.backend.states["fan"]["state"]="unavailable"
        with self.assertRaises(h.Rejected):self.g.tool("run_batch",{"preview_id":p["preview_id"]},"control")
        self.g.backend.set.assert_not_called()
    def test_batch_success_and_single_use(self):
        actions=[{"device_id":self.lamp,"operation":"power","value":True},{"device_id":"fan","operation":"power","value":True}]
        # Duplicate ID and wildcard rejected
        for bad in ([actions[0]]*2,[{"device_id":"*","operation":"power","value":True}]):
            with self.assertRaises(h.Rejected):self.g.tool("preview_batch",{"actions":bad},"control")
        p=self.g.tool("preview_batch",{"actions":actions},"control")
        out=self.g.tool("run_batch",{"preview_id":p["preview_id"]},"control")
        self.assertEqual(out["status"],"all_reported_states_match")
        self.assertEqual(self.g.backend.states["fan"]["state"],"on")
        with self.assertRaises(h.Rejected):self.g.tool("run_batch",{"preview_id":p["preview_id"]},"control")
    def test_batch_partial_failure_stops(self):
        actions=[{"device_id":self.lamp,"operation":"power","value":True},{"device_id":"fan","operation":"power","value":True}]
        p=self.g.tool("preview_batch",{"actions":actions},"control")
        self.g.backend.set=MagicMock(side_effect=h.Rejected("uncertain"))
        result=self.g.tool("run_batch",{"preview_id":p["preview_id"]},"control")
        self.assertEqual(result["not_attempted"],1);self.g.backend.set.assert_called_once()
    def test_preview_expiry_and_client_revocation_preview(self):
        muse=self.role("muse")
        p=self.g.tool("preview_batch",{"actions":[{"device_id":self.lamp,"operation":"power","value":True}]},muse)
        self.g.clients[muse]["expires"]=time.time()-1
        with self.assertRaises(h.Rejected):self.g.tool("run_batch",{"preview_id":p["preview_id"]},muse)
        changed,name=h.client_preview(self.cfg,"muse",[],[],None,True)
        self.assertIsNone(name);self.assertEqual(len(changed["clients"]),2)
        self.assertEqual(len(self.cfg["clients"]),3)
        g=h.Gateway(changed,self.root)
        self.assertIsNone(g.role("Bearer "+(self.root/"client-muse.token").read_text().strip()))
    def test_client_cli_creates_private_token_and_preview_without_live_edit(self):
        self.path.write_text(json.dumps(self.cfg,ensure_ascii=False),encoding="utf-8")
        original=self.path.read_bytes();out=self.root/"new-client.json"
        cmd=[sys.executable,str(Path(h.__file__).resolve()),"client-preview","--config",str(self.path),"--client","agent2","--device",self.lamp,"--allow",self.lamp+":power","--expires-hours","12","--output",str(out)]
        r=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        token=self.root/"client-agent2.token";h.verify_private(token)
        self.assertNotIn(token.read_text().strip(),r.stdout+r.stderr)
        self.assertEqual(self.path.read_bytes(),original)
        g=h.Gateway(json.loads(out.read_text(encoding="utf-8")),self.root)
        self.assertEqual(g.role("Bearer "+token.read_text().strip()),"client:agent2")
        self.assertNotEqual(subprocess.run(cmd,capture_output=True,text=True).returncode,0)
    def test_real_sdk_scoped_control_catalog_and_batch(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        srv=HTTPServer(("127.0.0.1",0),h.Handler);srv.gateway=self.g
        host=f"127.0.0.1:{srv.server_port}";self.g.hosts={host}
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        self.addCleanup(srv.server_close);self.addCleanup(srv.shutdown)
        url=f"http://{host}/mcp"
        # Verification itself must never write.
        report=ReadLink(url,self.root/"client-muse.token").check(self.lamp,"control")
        self.assertEqual(report["gateway"]["devices"],1)
        self.assertEqual(report["advertised_write_tools"],["preview_batch","run_batch","run_scene","set_device"])
        self.assertEqual(self.g.backend.states[self.lamp]["state"],"off")
        async def run():
            async with httpx.AsyncClient(headers={"Authorization":"Bearer "+(self.root/"client-muse.token").read_text().strip()},trust_env=False) as client, streamable_http_client(url,http_client=client) as (a,b,_):
                async with ClientSession(a,b) as session:
                    await session.initialize()
                    denied=await session.call_tool("set_device",{"device_id":"fan","operation":"power","value":True})
                    self.assertTrue(denied.isError)
                    preview=await session.call_tool("preview_batch",{"actions":[{"device_id":self.lamp,"operation":"power","value":True}]})
                    self.assertFalse(preview.isError)
                    result=await session.call_tool("run_batch",{"preview_id":json.loads(preview.content[0].text)["preview_id"]})
                    self.assertEqual(json.loads(result.content[0].text)["status"],"all_reported_states_match")
        asyncio.run(run())

if __name__=="__main__":unittest.main()
