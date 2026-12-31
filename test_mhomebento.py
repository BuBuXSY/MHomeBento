import asyncio, contextlib, json, os, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib import request, error
from unittest.mock import MagicMock, patch
import types
import importlib.util
import mhomebento as h

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config"
        h.init(self.root)
        self.c=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.c["allow_writes"]=True
        self.g=h.Gateway(self.c,self.root)
    def test_read_token_never_sees_control(self):
        self.assertEqual(len(self.g.tools("read")),14)
        with self.assertRaises(h.Rejected): self.g.tool("set_device",{"device_id":"living_room_light","operation":"power","value":True},"read")
        self.assertEqual(self.g.backend.read(self.g.devices["living_room_light"])["state"],"off")
    def test_room_scope_and_snapshot(self):
        self.assertEqual(self.g.tool("list_rooms",{},"read"),{"rooms":[{"room":"客厅","devices":2}]})
        x=self.g.tool("get_home_snapshot",{"room":"客厅","limit":1},"read")
        self.assertEqual(x["total"],2);self.assertEqual(x["next_offset"],1);self.assertEqual(len(x["devices"]),1)
        self.assertEqual(x["devices"][0]["device"]["allowed_ops"],[])
        with self.assertRaises(h.Rejected):self.g.tool("get_home_snapshot",{"limit":1000},"read")
    def test_capabilities_no_write(self):
        res=self.g.tool("get_device_capabilities",{"device_id":"living_room_light"},"read")
        self.assertEqual(res["owner_enrolled_operations"],[])
    def test_write_opt_in(self):
        self.c["allow_writes"]=False
        g=h.Gateway(self.c,self.root)
        self.assertIsNone(g.role("Bearer "+(self.root/"control.token").read_text().strip()))
    def test_write_and_readback(self):
        r=self.g.tool("set_device",{"device_id":"living_room_light","operation":"brightness","value":35},"control")
        self.assertEqual(r["status"],"state_matches")
        self.assertEqual(r["reported_state"]["attributes"]["brightness"],89)
        self.assertTrue(r["reported_state"]["simulated"])
    def test_cooldown(self):
        a={"device_id":"living_room_light","operation":"power","value":True}
        self.g.tool("set_device",a,"control")
        with self.assertRaises(h.Rejected): self.g.tool("set_device",a,"control")
    def test_color_temperature_verified_range(self):
        self.g.devices["living_room_light"]["allowed_ops"].append("color_temperature")
        cap=self.g.tool("get_device_capabilities",{"device_id":"living_room_light"},"control")["currently_verified_operations"]
        self.assertEqual(cap["color_temperature"]["minimum"],2000)
        with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":"living_room_light","operation":"color_temperature","value":1900},"control")
        self.assertEqual(self.g.tool("set_device",{"device_id":"living_room_light","operation":"color_temperature","value":3500},"control")["status"],"state_matches")
    def test_vacuum_flags_and_state(self):
        self.c["devices"].append({"id":"bot","name":"扫地机","room":"客厅","kind":"vacuum","allowed_ops":["vacuum_start","vacuum_pause","vacuum_dock"]})
        g=h.Gateway(self.c,self.root);a={"device_id":"bot","operation":"vacuum_start","value":True}
        self.assertEqual(g.tool("set_device",a,"control")["reported_state"]["state"],"cleaning")
        g.last_write.clear()
        with self.assertRaises(h.Rejected):g.tool("set_device",a,"control")
        self.assertEqual(g.tool("set_device",dict(a,operation="vacuum_pause"),"control")["reported_state"]["state"],"paused")
        g.last_write.clear();g.backend.states["bot"]["attributes"]["supported_features"]=0
        with self.assertRaises(h.Rejected):g.tool("set_device",dict(a,operation="vacuum_dock"),"control")
    def scene_gateway(self):
        self.c["devices"].append({"id":"fan","name":"客厅风扇","room":"客厅","kind":"fan","allowed_ops":["power","percentage"]})
        self.c["scenes"]=[{"id":"night","name":"夜间","actions":[{"device_id":"living_room_light","operation":"power","value":False},{"device_id":"fan","operation":"power","value":True}]}]
        return h.Gateway(self.c,self.root)
    def test_scene_preview_and_one_time_execution(self):
        g=self.scene_gateway()
        r=g.tool("preview_scene",{"scene_id":"night"},"read");self.assertNotIn("preview_id",r)
        with self.assertRaises(h.Rejected):g.tool("run_scene",{"scene_id":"night","preview_id":"guessed"},"control")
        p=g.tool("preview_scene",{"scene_id":"night"},"control")
        self.assertEqual(g.backend.states["fan"]["state"],"off")
        args={"scene_id":"night","preview_id":p["preview_id"]}
        with self.assertRaises(h.Rejected):g.tool("run_scene",args,"read")
        out=g.tool("run_scene",args,"control")
        self.assertEqual(out["status"],"all_reported_states_match")
        self.assertEqual(g.backend.states["fan"]["state"],"on")
        with self.assertRaises(h.Rejected):g.tool("run_scene",args,"control")
    def test_scene_preflight_all_before_any_write(self):
        g=self.scene_gateway();p=g.tool("preview_scene",{"scene_id":"night"},"control")
        g.backend.states["fan"]["state"]="unavailable";g.backend.set=MagicMock()
        with self.assertRaises(h.Rejected):g.tool("run_scene",{"scene_id":"night","preview_id":p["preview_id"]},"control")
        g.backend.set.assert_not_called()
    def test_scene_stops_on_uncertainty(self):
        g=self.scene_gateway();p=g.tool("preview_scene",{"scene_id":"night"},"control")
        g.backend.set=MagicMock(side_effect=h.Rejected("uncertain"))
        out=g.tool("run_scene",{"scene_id":"night","preview_id":p["preview_id"]},"control")
        self.assertEqual(out["status"],"partial_or_uncertain");self.assertEqual(out["not_attempted"],1);g.backend.set.assert_called_once()
    def test_scene_rejects_duplicate_or_vacuum(self):
        g=self.scene_gateway()
        self.c["scenes"][0]["actions"].append(dict(self.c["scenes"][0]["actions"][0]))
        with self.assertRaises(h.Rejected):h.Gateway(self.c,self.root)
    def test_scene_expired(self):
        g=self.scene_gateway();p=g.tool("preview_scene",{"scene_id":"night"},"control")
        g.previews[p["preview_id"]]=("night",-1)
        with self.assertRaises(h.Rejected):g.tool("run_scene",{"scene_id":"night","preview_id":p["preview_id"]},"control")
    def test_find_ambiguous(self):
        g=self.scene_gateway()
        res=g.tool("find_devices",{"room":"客厅"},"read");self.assertTrue(res["ambiguous"])
        self.assertEqual(len(g.tool("find_devices",{"name":"风扇","kind":"fan"},"read")["devices"]),1)
    def test_bad_device_or_values(self):
        for i,o,v in [("all","power",True),("living_room_light","power",1),("living_room_light","brightness",True),("living_room_light","brightness",101),("living_room_light","brightness",0),("room_temperature","power",True),("living_room_light","raw_command","anything")]:
            with self.subTest(i=i,o=o,v=v):
                with self.assertRaises(h.Rejected): self.g.tool("set_device",{"device_id":i,"operation":o,"value":v},"control")
    def test_block_dangerous_domain(self):
        self.c["devices"][0]["kind"]="lock"
        with self.assertRaises(h.Rejected): h.Gateway(self.c,self.root)
    def test_duplicate_id(self):
        self.c["devices"].append(self.c["devices"][0])
        with self.assertRaises(h.Rejected): h.Gateway(self.c,self.root)
    def test_no_wildcards(self):
        self.c["allowed_hosts"]=["*"]
        with self.assertRaises(h.Rejected):h.Gateway(self.c,self.root)
    @unittest.skipIf(os.name=='nt','POSIX mode bits; Windows ACL has separate test')
    def test_secret_permission(self):
        (self.root/"read.token").chmod(0o644)
        with self.assertRaises(h.Rejected):h.Gateway(self.c,self.root)
    def test_token_separation(self):
        (self.root/"control.token").write_text((self.root/"read.token").read_text(encoding="utf-8"))
        with self.assertRaises(h.Rejected):h.Gateway(self.c,self.root)
    def test_unavailable_no_write(self):
        self.g.backend.states["living_room_light"]["state"]="unavailable"
        self.g.backend.set=MagicMock()
        with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":"living_room_light","operation":"power","value":True},"control")
        self.g.backend.set.assert_not_called()
    def test_no_automatic_retry(self):
        self.g.backend.set=MagicMock(side_effect=h.Rejected("uncertain"))
        with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":"living_room_light","operation":"power","value":True},"control")
        self.g.backend.set.assert_called_once()
    def test_unknown_mcp_method(self):
        r=self.g.rpc({"jsonrpc":"2.0","id":1,"method":"resources/list"},"read")
        self.assertEqual(r["error"]["code"],-32601)
    def test_duplicate_backend_targets_rejected(self):
        self.c.update(backend="ha")
        self.c["devices"]=[{"id":"lamp1","entity_id":"light.lamp","name":"one","room":"same","kind":"light","allowed_ops":[]},{"id":"lamp2","entity_id":"light.lamp","name":"two","room":"same","kind":"light","allowed_ops":[]}]
        with self.assertRaises(h.Rejected):h.Gateway(self.c,self.root)
    def test_enrollment_preview_preserves_existing_and_disables_new_write(self):
        old={"backend":"ha","allow_writes":True,"devices":[{"id":"old","entity_id":"light.old","allowed_ops":["power"]}],"scenes":[{"id":"old_scene"}]}
        directory={"review_required":True,"candidates":[{"entity_id":"light.old","kind":"light","name":"已存在","room":"新的","allowed_ops":[]},{"entity_id":"fan.new","kind":"fan","name":"新风扇","room":"客厅","allowed_ops":["power"]},{"entity_id":"lock.secret","kind":"lock","name":"门锁","room":"玄关"}]}
        config,added=h.enrollment_preview(old,directory,None)
        self.assertEqual(len(added),1);self.assertEqual(added[0]["allowed_ops"],[])
        self.assertEqual(config["devices"][0],old["devices"][0]);self.assertEqual(config["scenes"],old["scenes"]);self.assertEqual(len(old["devices"]),1)
        with self.assertRaises(h.Rejected):h.enrollment_preview(old,directory,["lock.secret"])
    def test_ha_plaintext_remote_blocked(self):
        with self.assertRaises(h.Rejected):h.HomeAssistant({"ha_url":"http://192.168.1.123:8123","ha_token_file":"not-read"})
    def test_miot_adapter_contract(self):
        fake=MagicMock()
        fake.info.return_value=types.SimpleNamespace(model="xiaomi.light.example")
        fake.get_property_by.return_value=[{"code":0,"value":False}]
        fake.set_property_by.return_value=[{"code":0}]
        module=types.ModuleType("miio.miot_device");module.MiotDevice=MagicMock(return_value=fake)
        package=types.ModuleType("miio")
        h.write_new(self.root/"device.token","a"*32)
        self.c.update(backend="miot_lan",experimental_mi_home=True,devices=[{"id":"lamp","name":"测试灯","room":"test","kind":"light","allowed_ops":["power"],"ip":"192.168.1.22","model":"xiaomi.light.example","power_property":[2,1],"device_token_file":"device.token"}])
        with patch.dict(sys.modules,{"miio":package,"miio.miot_device":module}):
            g=h.Gateway(self.c,self.root)
            self.assertEqual(g.backend.read(g.devices["lamp"])["state"],"off")
            self.assertEqual(fake.retry_count,0)
            r=g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
            fake.set_property_by.assert_called_once_with(2,1,True)
            self.assertEqual(r["status"],"accepted_unverified")
            fake.info.return_value.model="wrong.model"
            with self.assertRaises(h.Rejected):g.backend.read(g.devices["lamp"])

class RealLibraryAdapterTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("miio"),"Optional python-miio not installed")
    def test_real_miot_methods_mock_transport(self):
        from miio.miot_device import MiotDevice
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)/"private-config";h.init(root)
            h.write_new(root/"device.token","a"*32)
            c=json.loads((root/"config.json").read_text(encoding="utf-8"))
            c.update(backend="miot_lan",experimental_mi_home=True,allow_writes=True,devices=[{"id":"lamp","name":"测试灯","room":"测试","kind":"light","allowed_ops":["power"],"ip":"192.168.1.22","model":"xiaomi.light.example","power_property":[2,1],"device_token_file":"device.token"}])
            state={"power":False,"brightness":25}
            c["devices"][0]["allowed_ops"].append("brightness")
            c["devices"][0]["miot_properties"]={"brightness":{"siid":2,"piid":2,"minimum":1,"maximum":100,"step":1}}
            def fake_send(obj,method,params=None):
                assert obj.retry_count==0
                if method=="miIO.info": return {"model":"xiaomi.light.example"}
                if method=="get_properties":
                    pi=params[0]["piid"]
                    assert params==[{"did":f"2-{pi}","siid":2,"piid":pi}]
                    return [{"code":0,"value":state["power"] if pi==1 else state["brightness"]}]
                if method=="set_properties":
                    pi=params[0]["piid"];v=params[0]["value"]
                    assert params==[{"did":f"set-2-{pi}","siid":2,"piid":pi,"value":v}]
                    if pi==1:state["power"]=v
                    else:state["brightness"]=v
                    return [{"code":0}]
                raise AssertionError("unexpected protocol operation")
            with patch.object(MiotDevice,"send",autospec=True,side_effect=fake_send):
                g=h.Gateway(c,root)
                out=g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
                self.assertEqual(out["status"],"state_matches")
                g.last_write.clear()
                out=g.tool("set_device",{"device_id":"lamp","operation":"brightness","value":70},"control")
                self.assertEqual(out["status"],"state_matches");self.assertEqual(state["brightness"],70)

class FakeHA(BaseHTTPRequestHandler):
    state="off"; calls=[]; members=[{"entity_id":"light.lamp","name":"米家台灯","room":"书房","ha_device_id":"a"*32},{"entity_id":"lock.secret","name":"锁","room":"玄关"}]
    def log_message(self,*args):pass
    def send_json(self,obj):
        b=json.dumps(obj).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        if self.headers.get("Authorization")!="Bearer test-ha-token":self.send_error(403);return
        lamp={"entity_id":"light.lamp","state":type(self).state,"attributes":{"brightness":120,"supported_color_modes":["brightness"],"private_data":"not forwarded"}}
        if self.path=="/api/states/light.lamp":self.send_json(lamp)
        elif self.path=="/api/states":self.send_json([lamp,{"entity_id":"lock.secret","state":"locked","attributes":{"friendly_name":"secret lock"}},{"entity_id":"sensor.unenrolled","state":"123","attributes":{}}])
        else:self.send_error(403)
    def do_POST(self):
        if self.headers.get("Authorization")!="Bearer test-ha-token":self.send_error(403);return
        if self.path=="/api/template":
            req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if req!={"template":h.MIHOME_DIRECTORY_TEMPLATE}:self.send_error(403);return
            self.send_json(type(self).members);return
        if self.path!="/api/services/light/turn_on":self.send_error(403);return
        type(self).calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        type(self).state="on";self.send_json([])

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)/"private-config";h.init(root)
        c=json.loads((root/"config.json").read_text(encoding="utf-8"));c["allow_writes"]=True
        self.ha=HTTPServer(("127.0.0.1",0),FakeHA);FakeHA.calls=[];FakeHA.state="off";FakeHA.members=[{"entity_id":"light.lamp","name":"米家台灯","room":"书房","ha_device_id":"a"*32},{"entity_id":"lock.secret","name":"锁","room":"玄关"}]
        threading.Thread(target=self.ha.serve_forever,daemon=True).start()
        self.addCleanup(self.ha.server_close);self.addCleanup(self.ha.shutdown)
        h.write_new(root/"ha.token","test-ha-token")
        c.update(backend="ha",ha_url=f"http://127.0.0.1:{self.ha.server_port}",ha_token_file="ha.token",
            devices=[{"id":"lamp","name":"测试灯","room":"客厅","kind":"light","entity_id":"light.lamp","ha_device_id":"a"*32,"allowed_ops":["power","brightness"]}])
        self.server=HTTPServer(("127.0.0.1",0),h.Handler)
        self.host=f"127.0.0.1:{self.server.server_port}";c["allowed_hosts"]=[self.host]
        self.server.gateway=h.Gateway(c,root)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f"http://{self.host}/mcp";self.read=(root/"read.token").read_text().strip();self.control=(root/"control.token").read_text().strip()
    def post(self,name,params=None,token=None,extra=None):
        b=json.dumps({"jsonrpc":"2.0","id":1,"method":name,"params":params or {}}).encode()
        headers={"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
        if token:headers["Authorization"]="Bearer "+token
        headers.update(extra or {})
        try:
            with request.urlopen(request.Request(self.url,data=b,headers=headers),timeout=5) as r:return r.status,json.load(r)
        except error.HTTPError as e:return e.code,None
    def test_dashboard_static_no_secrets_and_host_protection(self):
        g=self.server.gateway;g.dashboard_enabled=True
        with request.urlopen(f"http://{self.host}/dashboard") as r:
            html=r.read().decode();self.assertIn("MHomeBento",html);self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"]);self.assertNotIn(self.read,html)
        with request.urlopen(f"http://{self.host}/dashboard/app.js") as r:
            script=r.read().decode();self.assertNotIn("localStorage",script);self.assertNotIn("set_device",script)
        try:request.urlopen(request.Request(f"http://{self.host}/dashboard",headers={"Host":"untrusted.example"}))
        except error.HTTPError as e:self.assertEqual(e.code,403)
        else:self.fail("host was not rejected")
        g.dashboard_enabled=False
        try:request.urlopen(f"http://{self.host}/dashboard")
        except error.HTTPError as e:self.assertEqual(e.code,404)
        else:self.fail("disabled dashboard should return 404")
    def test_http_auth(self):
        self.assertEqual(self.post("tools/list")[0],401)
        self.assertEqual(self.post("tools/list",token="wrong")[0],401)
        self.assertEqual(self.post("tools/list",token=self.read,extra={"Origin":"https://bad.example"})[0],403)
        self.assertEqual(self.post("tools/list",token=self.read,extra={"Host":"bad.example"})[0],403)
        self.assertEqual(self.post("tools/list",token=self.read,extra={"Content-Type":"text/plain"})[0],415)
    def test_read_only_forced_on_direct_call(self):
        code,r=self.post("tools/call",{"name":"set_device","arguments":{"device_id":"lamp","operation":"power","value":True}},self.read)
        self.assertTrue(r["result"]["isError"]);self.assertEqual(FakeHA.calls,[])
    def test_ha_snapshot_and_local_discovery(self):
        g=self.server.gateway
        result=g.tool("get_home_snapshot",{},"read")
        self.assertEqual(len(result["devices"]),1)
        self.assertNotIn("secret",json.dumps(result))
        self.assertNotIn("unenrolled",json.dumps(result))
        cand=g.backend.discover()
        self.assertEqual([x["entity_id"] for x in cand],["light.lamp"])
        self.assertEqual(cand[0]["room"],"书房")
        with self.assertRaises(h.Rejected):g.backend.discover(True)
        self.assertTrue(all(x["allowed_ops"]==[] for x in cand))
        self.assertEqual(FakeHA.calls,[])
    def test_non_xiaomi_entity_never_read_or_write(self):
        g=self.server.gateway
        # It may be present in HA but is not in the official Xiaomi integration.
        g.devices["lamp"]["entity_id"]="light.unenrolled"
        with self.assertRaises(h.Rejected):g.read_device(g.devices["lamp"])
        with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
        self.assertEqual(FakeHA.calls,[])
    def test_removed_membership_blocks_write_even_with_read_cache(self):
        g=self.server.gateway
        self.assertEqual(g.read_device(g.devices["lamp"])["state"],"off")
        FakeHA.members=[]
        with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
        self.assertEqual(FakeHA.calls,[])
    def test_changed_registry_binding_blocks_write(self):
        g=self.server.gateway
        self.assertEqual(g.read_device(g.devices["lamp"])["state"],"off")
        FakeHA.members[0]["ha_device_id"]="b"*32
        with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
        self.assertEqual(FakeHA.calls,[])
    def test_legacy_unbound_enrollment_is_read_only(self):
        g=self.server.gateway
        g.devices["lamp"].pop("ha_device_id")
        r=g.tool("get_device_compatibility",{"device_id":"lamp"},"control")
        self.assertIn("power",r["detected_operations"])
        self.assertEqual(r["currently_verified_operations"],{})
        with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"control")
        self.assertEqual(FakeHA.calls,[])
    def test_directory_failure_not_replaced_with_all_ha(self):
        g=self.server.gateway
        FakeHA.members=None
        with self.assertRaises(h.Rejected):g.read_device(g.devices["lamp"])
        self.assertEqual(FakeHA.calls,[])
    def test_official_profile_filters_private_metadata(self):
        g=self.server.gateway
        FakeHA.members[0].update(manufacturer="Xiaomi",model="example-model",sw_version="1.0",serial_number="private-serial")
        r=g.tool("get_device_profile",{"device_id":"lamp"},"read")
        self.assertEqual(r["metadata"],{"manufacturer":"Xiaomi","model":"example-model","sw_version":"1.0"})
        self.assertNotIn("private-serial",json.dumps(r))
        self.assertNotIn("a"*32,json.dumps(r))
        FakeHA.members[0]["ha_device_id"]="b"*32
        r=g.tool("get_device_profile",{"device_id":"lamp"},"read")
        self.assertEqual(r["read_status"],"unavailable");self.assertEqual(r["metadata"],{})
    def test_official_configured_route_not_a_live_control_claim(self):
        g=self.server.gateway
        for role,status,grants in (("read","credential_read_only",0),("control","live_device_preflight_required",1)):
            out=g.tool("get_gateway_info",{},role)["authorization_path"]
            self.assertEqual(out["status"],status)
            self.assertTrue(out["backend_has_real_control_route"])
            self.assertEqual(out["visible_devices_with_operation_grants"],grants)
            self.assertFalse(out["upstream_authorization_verified"])
            self.assertFalse(out["physical_verification"])
        self.assertEqual(FakeHA.calls,[])
        g.devices["lamp"]["allowed_ops"]=[]
        self.assertEqual(g.authorization_path("control")["status"],"no_visible_operation_grants")
        g.devices.clear()
        self.assertEqual(g.authorization_path("control")["status"],"no_visible_enrollment")
        self.assertEqual(FakeHA.calls,[])

    def test_official_connection_not_claiming_xiaomi_login(self):
        g=self.server.gateway
        r=g.tool("get_connection_status",{},"read")
        self.assertEqual(r["directory_status"],"accessible")
        self.assertEqual(r["enrolled_verified"],1)
        self.assertEqual(r["enrolled_bound"],1)
        self.assertEqual(r["xiaomi_account_status"],"not_verified")
        FakeHA.members=None
        self.assertEqual(g.tool("get_connection_status",{},"read")["directory_status"],"unavailable")
    def test_official_history_refuses_changed_identity(self):
        g=self.server.gateway;g.history_enabled=True;g.devices["lamp"]["record_history"]=True
        g.tool("get_device_state",{"device_id":"lamp"},"read")
        self.assertEqual(g.tool("get_device_history",{"device_id":"lamp"},"read")["retained"],1)
        FakeHA.members[0]["ha_device_id"]="b"*32
        with self.assertRaises(h.Rejected):g.tool("get_device_history",{"device_id":"lamp"},"read")
    def test_sdk_e2e(self):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        import httpx
        async def call():
            async with httpx.AsyncClient(headers={"Authorization":"Bearer "+self.control},trust_env=False) as client, streamable_http_client(self.url,http_client=client) as (r,w,_):
                async with ClientSession(r,w) as session:
                    initialized=await session.initialize()
                    self.assertEqual(initialized.serverInfo.name,"MHomeBento")
                    self.assertEqual(len((await session.list_tools()).tools),18)
                    out=await session.call_tool("get_device_state",{"device_id":"lamp"})
                    self.assertNotIn("private_data",out.content[0].text)
                    out=await session.call_tool("set_device",{"device_id":"lamp","operation":"power","value":True})
                    self.assertFalse(out.isError)
                    self.assertEqual(json.loads(out.content[0].text)["status"],"state_matches")
        asyncio.run(call());self.assertEqual(FakeHA.calls,[{"entity_id":"light.lamp"}])


class CommunityRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"config"
        h.init(self.root,"standalone")
        row={"id":"first","name":"Test switch","room":"Test room","kind":"switch",
             "category":"switch","model":"yoohoo.switch.bln32","community_did":"test_did",
             "allowed_ops":[],"spec_type":"urn:miot-spec-v2:device:switch:0000A003:yoohoo-bln32:1:0000C809"}
        self.config={"backend":"community_cloud","experimental_mi_home":True,
                     "allow_writes":False,"allowed_hosts":["127.0.0.1:9271"],
                     "read_token_file":"read.token","devices":[row,dict(row,id="second",community_did="test_did2"),
                                                               dict(row,id="third",community_did="test_did3")]}
        self.config_path=self.root/"config.json"
        self.config_path.write_text(json.dumps(self.config))
    def test_community_directory_readiness_never_creates_write_route(self):
        with patch("community_backend.MijiaProvider") as provider:
            g=h.Gateway(self.config,self.root)
            p=g.tool("get_gateway_info",{},"read")["authorization_path"]
            self.assertEqual(p["status"],"provider_read_only")
            self.assertFalse(p["backend_has_real_control_route"])
            self.assertFalse(p["credential_control_catalog"])
            provider.return_value.discover.assert_not_called()
            rows=[dict(x) for x in self.config["devices"]]
            provider.return_value.discover.return_value=rows
            connected=g.tool("get_connection_status",{},"read")
            self.assertEqual(connected["directory_status"],"community_accessible")
            self.assertEqual(connected["authorization_path"],p)
            provider.return_value.discover.assert_called_once()
            provider.return_value.read.assert_not_called()
            provider.return_value.set.assert_not_called()
            # Even a malformed internal state cannot expand this backend.
            g.write_enabled=True
            self.assertFalse(g.can_write("control"))
            self.assertEqual(g.allowed_for("control",g.devices["first"]),[])
            self.assertEqual(g.supported(g.devices["first"],{"state":"on","attributes":{}},False),{})
            p2=g.authorization_path("control")
            self.assertEqual(p2["status"],"provider_read_only")
            self.assertEqual(p2["visible_devices_with_operation_grants"],0)

    def test_listener_host_port_mismatch_rejected_before_sdk_or_provider(self):
        import community_backend as cb
        for command in ("check","serve"):
            with self.subTest(command=command), \
                 patch.object(cb,"check_community_mcp_runtime") as sdk, \
                 patch.object(cb,"MijiaProvider") as provider, \
                 patch.object(h,"LoopbackHTTPServer") as listener, \
                 patch.object(h,"secret_file") as token, \
                 patch.object(sys,"argv",["mhomebento.py",command,"--config",str(self.config_path),"--port","19285"]):
                with self.assertRaises(SystemExit) as cm:h.main()
                self.assertIn("loopback_host_port_mismatch",str(cm.exception))
                sdk.assert_not_called();provider.assert_not_called();listener.assert_not_called();token.assert_not_called()
        self.assertEqual(json.loads(self.config_path.read_text()),self.config)
    def test_listener_host_exact_list_and_no_mutation(self):
        for hosts in ("127.0.0.1:19285", ["localhost:19285"], ["127.0.0.1:19284"],
                      ["127.0.0.1:19285", "*"], ["127.0.0.1:19285", 1], None):
            with self.subTest(hosts=hosts), self.assertRaisesRegex(h.Rejected,"loopback_host_port_mismatch"):
                h.check_listener_host({"allowed_hosts":hosts},19285)
        c={"allowed_hosts":["127.0.0.1:19285","home.example:443"],"allowed_origins":["https://home.example"]}
        before=json.dumps(c)
        h.check_listener_host(c,19285)
        h.check_listener_host({},9271)
        self.assertEqual(json.dumps(c),before)
    def test_actual_cli_mismatched_port_and_no_config_rewrite(self):
        entry=Path(h.__file__).resolve();before=self.config_path.read_bytes()
        for command in ("check","serve"):
            result=subprocess.run([sys.executable,"-E","-S",str(entry),command,"--config",str(self.config_path),"--port","19285"],
                                  capture_output=True,text=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn("loopback_host_port_mismatch",result.stderr)
            self.assertNotIn("Traceback",result.stderr)
            self.assertNotIn("gateway_dependency_missing",result.stderr)
            self.assertEqual(self.config_path.read_bytes(),before)
    def test_cli_startup_rejects_missing_or_incompatible_gateway_sdk_before_provider(self):
        import community_backend as cb
        for category in ("gateway_dependency_missing","gateway_dependency_incompatible"):
            for command in ("check","serve","probe","discover"):
                with self.subTest(category=category,command=command), \
                     patch.object(cb,"check_community_mcp_runtime",side_effect=cb.BridgeError("secret path",category=category)), \
                     patch.object(cb,"MijiaProvider") as provider, \
                     patch.object(h,"LoopbackHTTPServer") as listener, \
                     patch.object(sys,"argv",["mhomebento.py",command,"--config",str(self.config_path)]):
                    with self.assertRaises(SystemExit) as cm:h.main()
                    self.assertIn(category,str(cm.exception))
                    self.assertIn("requirements-community.txt",str(cm.exception))
                    self.assertNotIn("secret path",str(cm.exception))
                    provider.assert_not_called();listener.assert_not_called()
    def test_real_cli_no_site_sdk_refuses_check_and_serve(self):
        entry=Path(h.__file__).resolve()
        for command in ("check","serve"):
            with self.subTest(command=command):
                result=subprocess.run([sys.executable,"-E","-S",str(entry),command,"--config",str(self.config_path)],
                                      stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=10)
                self.assertNotEqual(result.returncode,0)
                self.assertIn("gateway_dependency_missing",result.stderr)
                self.assertIn("requirements-community.txt",result.stderr)
                self.assertNotIn("Traceback",result.stderr)
    def test_successful_preflight_only_community(self):
        import community_backend as cb
        with patch.object(cb,"check_community_mcp_runtime") as check:
            h.preflight_community_runtime({"backend":"demo"})
            check.assert_not_called()
            h.preflight_community_runtime(self.config)
            check.assert_called_once_with()
    def test_snapshot_and_single_compat_failure_reason_consistent(self):
        import community_backend as cb
        with patch.object(cb,"MijiaProvider") as cls:
            provider=cls.return_value
            provider.read_many.side_effect=cb.BridgeError("SECRET-RAW",category="provider_timeout")
            provider.read.side_effect=cb.BridgeError("SECRET-RAW",category="provider_unreachable")
            gate=h.Gateway(self.config,self.root)
            first=gate.tool("get_home_snapshot",{"limit":2},"read")
            last=gate.tool("get_home_snapshot",{"offset":2,"limit":1},"read")
            compat=gate.tool("get_device_compatibility",{"device_id":"third"},"read")
            for page,category in ((first,"provider_timeout"),(last,"provider_unreachable")):
                for row in page["devices"]:
                    self.assertEqual(row["state"],"unavailable")
                    self.assertEqual(row["read_diagnostics"],{"reason":"unavailable_or_query_failed","counts":{},"failure_category":category})
            self.assertEqual(compat["read_status"],"unavailable")
            self.assertEqual(compat["read_diagnostics"],last["devices"][0]["read_diagnostics"])
            self.assertNotIn("SECRET-RAW",json.dumps([first,last,compat]))
            self.assertEqual(provider.read_many.call_count,1)
            self.assertEqual(provider.read.call_count,2)
            provider.set.assert_not_called()
            with self.assertRaises(h.Rejected) as state_error:
                gate.tool("get_device_state",{"device_id":"third"},"read")
            self.assertNotIn("SECRET-RAW",str(state_error.exception))
    def test_directory_offline_is_not_transaction_failure(self):
        import community_backend as cb
        with patch.object(cb,"MijiaProvider") as cls:
            provider=cls.return_value
            provider.read.return_value={"state":"unavailable","attributes":{},
                "read_diagnostics":{"reason":"directory_reported_offline","counts":{}}}
            gate=h.Gateway(self.config,self.root)
            page=gate.tool("get_home_snapshot",{"offset":2,"limit":1},"read")
            self.assertEqual(page["devices"][0]["read_diagnostics"],
                             {"reason":"directory_reported_offline","counts":{}})

if __name__=="__main__":unittest.main()
