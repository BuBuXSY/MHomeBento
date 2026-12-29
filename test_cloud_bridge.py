import json, tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
import cloud_bridge as c
import mhomebento as h
DEVICE={"did":"demo-123","model":"xiaomi.light.demo","category":"light","spec_type":"urn:miot-spec-v2:device:light:0000A001:demo:1","home":"TestHome","room":"Living","name":"Test lamp","shared":False,"online":True}
FAKE = r"""#!/usr/bin/env python3
import sys,json
dev=DEVICE_PLACEHOLDER
for line in sys.stdin:
 r=json.loads(line)
 if "id" not in r:continue
 m=r.get("method")
 if m=="initialize":
  result={"protocolVersion":r["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"test-read-mijia","version":"0.1.0"}}
 elif m=="tools/list":
  result={"tools":[{"name":x,"description":"fake","inputSchema":{"type":"object"},"annotations":{"readOnlyHint":True}} for x in ("list_devices","get_device_status","get_device_capabilities")]+[{"name":"control_device","inputSchema":{"type":"object"},"annotations":{"readOnlyHint":False}}]}
 elif m=="tools/call":
  name=r["params"]["name"]
  if name=="list_devices":
   out={"ok":True,"devices":[dev,dict(dev,did="hidden",home="Other"),dict(dev,did="shared",shared=True),dict(dev,did="lock",category="lock")]}
  elif name=="get_device_status":
   out={"ok":True,"device":dev,"properties":{"on":True,"brightness":45,"password":"do not leak","temperature":24.2,"status":"untrusted"}}
  else:
   out={"ok":False}
  result={"content":[{"type":"text","text":json.dumps(out)}],"isError":False}
 else:
  result={}
 print(json.dumps({"jsonrpc":"2.0","id":r["id"],"result":result}),flush=True)
"""
@unittest.skipIf(os.name=='nt','Legacy community subprocess and POSIX auth files are not a native Windows support route')
class Tests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);p=self.p=Path(self.t.name)
  (p/"state").mkdir(mode=0o700)
  self.exe=p/"mijia-mcp";self.exe.write_text(FAKE.replace("DEVICE_PLACEHOLDER",repr(DEVICE)));self.exe.chmod(0o700)
  h.write_new(p/"upstream.toml","[control]\nenabled=false\nallow_dangerous=false\nallow_scenes=false")
  h.write_new(p/"auth.json","{}")
  h.init(p)
  self.cfg=json.loads((p/"config.json").read_text())
  self.cfg.update(backend="mijia_cloud",experimental_mi_home=True,cloud_home="TestHome",cloud_executable=str(self.exe),cloud_state_dir="state",cloud_config_file="upstream.toml",cloud_auth_file="auth.json",devices=[{"id":"lamp","cloud_did":"demo-123","model":"xiaomi.light.demo","category":"light","kind":"light","name":"lamp","room":"Living","allowed_ops":[]}])
 def test_real_sdk_stdio_fake_backend(self):
  g=h.Gateway(self.cfg,self.p)
  out=g.tool("get_device_state",{"device_id":"lamp"},"read")
  self.assertEqual(out["state"],"on");self.assertEqual(out["attributes"]["brightness_native"],45)
  self.assertNotIn("password",json.dumps(out));self.assertNotIn("demo-123",json.dumps(out))
  listed=g.backend.discover()
  self.assertEqual(len(listed),1);self.assertEqual(listed[0]["allowed_ops"],[])
  with self.assertRaises(h.Rejected):g.tool("set_device",{"device_id":"lamp","operation":"power","value":True},"read")
 def test_block_cloud_writes(self):
  self.cfg["allow_writes"]=True
  with self.assertRaises(h.Rejected):h.Gateway(self.cfg,self.p)
 def test_block_upstream_control_config(self):
  (self.p/"upstream.toml").write_text("[control]\nenabled=true\nallow_dangerous=false\nallow_scenes=false")
  with self.assertRaises(h.Rejected):h.Gateway(self.cfg,self.p)
 def test_cloud_identity_mismatch_and_offline(self):
  g=h.Gateway(self.cfg,self.p);dev=g.devices["lamp"]
  with patch.object(g.backend,"call",return_value={"device":dict(DEVICE,did="wrong"),"properties":{"on":True}}):
   with self.assertRaises(c.BridgeError):g.backend.read(dev)
  with patch.object(g.backend,"call",return_value={"device":dict(DEVICE,online=False),"properties":{"on":True}}):
   self.assertEqual(g.backend.read(dev)["state"],"unavailable")
 def test_no_upstream_write_tools(self):
  g=h.Gateway(self.cfg,self.p)
  with self.assertRaises(c.BridgeError):g.backend.call("control_device",{})
  with self.assertRaises(c.BridgeError):g.backend.call("login",{})
 def test_cloud_preview_no_write_import(self):
  directory={"review_required":True,"candidates":c.cloud_candidates({"ok":True,"devices":[DEVICE]},"TestHome")}
  cfg,added=h.enrollment_preview(dict(self.cfg,devices=[]),directory,None)
  self.assertEqual(len(added),1);self.assertEqual(added[0]["allowed_ops"],[])
  self.assertEqual(added[0]["cloud_did"],DEVICE["did"])
 def test_cloud_properties_conflict(self):
  g=h.Gateway(self.cfg,self.p)
  with patch.object(g.backend,"call",return_value={"device":DEVICE,"properties":{"on":True,"power":False}}):
   self.assertEqual(g.backend.read(g.devices["lamp"])["state"],"unknown")
if __name__=="__main__":unittest.main()
