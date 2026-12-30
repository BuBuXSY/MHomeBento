import json
import io
from contextlib import redirect_stdout,redirect_stderr
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch,MagicMock
import community_setup as c
from private_files import private_directory,write_private_new,verify_private
from cloud_bridge import BridgeError
class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve(); self.state=self.root/"state";private_directory(self.state)
        write_private_new(self.state/"auth.json","disposable test fixture")
        self.exe=self.root/("mijiaAPI.exe" if os.name=="nt" else "mijiaAPI")
        self.exe.write_text("fixture"); self.exe.chmod(0o700)
        self.dest=self.root/"gateway"
    @unittest.skipIf(os.name=="nt","POSIX owner-only mode")
    def test_bad_auth_hint_never_reads_or_repairs(self):
        f=self.state/"auth.json";f.chmod(0o660)
        with patch.object(c,"MijiaProvider",side_effect=AssertionError("no provider launch")):
            with self.assertRaisesRegex(BridgeError,"login -p"):
                c.prepare(self.dest,self.exe,self.state,"home-a")
        self.assertEqual(f.stat().st_mode & 0o777,0o660)
        self.assertFalse(self.dest.exists())

    def test_preview_apply_no_login_or_write(self):
        with patch.object(c,"MijiaProvider",side_effect=AssertionError("no provider startup")):
            self.assertTrue(c.prepare(self.dest,self.exe,self.state,"home-a")["preview_only"])
            self.assertFalse(self.dest.exists())
            out=c.prepare(self.dest,self.exe,self.state,"home-a",True)
            self.assertFalse(out["preview_only"])
            self.assertFalse(out["device_writes_enabled"])
            cfg=json.loads((self.dest/"config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["backend"],"community_cloud")
            self.assertFalse(cfg["allow_writes"]); self.assertEqual(cfg["devices"],[])
            self.assertFalse((self.dest/"control.token").exists())
            verify_private(self.dest/"read.token")
            with self.assertRaises(BridgeError):c.prepare(self.dest,self.exe,self.state,"home-a",True)
    def test_home_owner_confirmation(self):
        with patch.object(c,"MijiaProvider") as factory:
            with self.assertRaises(BridgeError):c.homes(self.exe,self.state,False)
            factory.assert_not_called()
            factory.return_value.owner_homes.return_value=[{"home_id":"home-a","name":"Test"}]
            self.assertEqual(c.homes(self.exe,self.state,True)[0]["home_id"],"home-a")
            factory.return_value.owner_homes.assert_called_once_with()
    def test_coverage_requires_owner_confirmation(self):
        with patch.object(c,"MijiaProvider") as factory:
            with self.assertRaises(BridgeError):
                c.coverage(self.exe,self.state,"home-a",False)
            factory.assert_not_called()
            factory.return_value.coverage.return_value={"returned_rows":4}
            self.assertEqual(c.coverage(self.exe,self.state,"home-a",True)["returned_rows"],4)
            factory.return_value.coverage.assert_called_once_with()
    def switch_compare_fixture(self,devices=None,writes=False):
        from community_backend import candidate_rows
        row={"home_id":"private-home","did":"private-switch","model":"yoohoo.switch.test",
             "spec_type":"urn:miot-spec-v2:device:switch:0000A003:yoohoo-test:1",
             "name":"PRIVATE ROOM","room":"PRIVATE ROOM","isOnline":True}
        props=[{"name":f"on-{sid}","type":"bool","rw":"r","method":{"siid":sid,"piid":1}} for sid in (2,3)]
        flat={"spec_type":row["spec_type"],"properties":props}
        pub=[{"service":"switch","property":"on","siid":sid,"piid":1,"format":"bool"} for sid in (2,3)]
        enrolled=candidate_rows([row],"private-home")[0]
        private_directory(self.dest)
        cfg=c.settings(self.exe,self.state,"private-home")
        cfg.update(devices=[{k:v for k,v in enrolled.items() if k!="_online"}] if devices is None else devices,
                   allow_writes=writes)
        path=self.dest/"config.json"
        write_private_new(path,json.dumps(cfg))
        return path,enrolled["id"],row,flat,pub

    def test_switch_compare_requires_explicit_consent_and_exact_readonly_enrollment(self):
        path,ident,_,_,_=self.switch_compare_fixture()
        with patch.object(c,"MijiaProvider") as factory,patch.object(c,"check_community_mcp_runtime") as preflight:
            with self.assertRaises(BridgeError):c.switch_read_compare(path,ident,False)
            with self.assertRaises(BridgeError):c.switch_read_compare(path,"unknown",True)
            with self.assertRaises(BridgeError):c.switch_read_compare(path,"PRIVATE ROOM",True)
            factory.assert_not_called();preflight.assert_not_called()
            factory.return_value.compare_switch_reads.return_value={"comparison_complete":True}
            self.assertEqual(c.switch_read_compare(path,ident,True),{"comparison_complete":True})
            self.assertEqual(factory.return_value.compare_switch_reads.call_count,1)
            self.assertEqual(factory.return_value.compare_switch_reads.call_args.args[0]["id"],ident)
            preflight.assert_called_once_with()
            factory.return_value.set.assert_not_called()
        self.assertFalse((self.dest/"read.token").exists())

    def test_switch_compare_refuses_duplicate_or_write_capable_enrollment_before_provider(self):
        path,ident,_,_,_=self.switch_compare_fixture(writes=True)
        with patch.object(c,"MijiaProvider") as factory:
            with self.assertRaises(BridgeError):c.switch_read_compare(path,ident,True)
            cfg=json.loads(path.read_text(encoding="utf-8"))
            cfg["allow_writes"]=False
            cfg["devices"].append(dict(cfg["devices"][0],id="second_local_id"))
            path.write_text(json.dumps(cfg),encoding="utf-8")
            with self.assertRaises(BridgeError):c.switch_read_compare(path,ident,True)
            factory.assert_not_called()

    @unittest.skipIf(os.name=="nt","POSIX private configuration mode")
    def test_switch_compare_refuses_nonprivate_config_or_symlink(self):
        path,ident,_,_,_=self.switch_compare_fixture()
        with patch.object(c,"MijiaProvider") as factory:
            path.chmod(0o644)
            from private_files import PrivateFileError
            with self.assertRaises(PrivateFileError):c.switch_read_compare(path,ident,True)
            path.chmod(0o600)
            alias=self.dest/"alias.json"
            alias.symlink_to(path)
            with self.assertRaises(BridgeError):c.switch_read_compare(alias,ident,True)
            factory.assert_not_called()

    def test_switch_compare_cli_failure_redacts_local_error(self):
        path,ident,_,_,_=self.switch_compare_fixture()
        argv=["switch-read-compare","--config",str(path),"--device-id",ident,"--confirm-owner-read"]
        with patch.object(c,"switch_read_compare",side_effect=BridgeError("PRIVATE ERROR","provider_timeout")):
            stdout=io.StringIO();stderr=io.StringIO()
            with redirect_stdout(stdout),redirect_stderr(stderr):rc=c.main(argv)
        self.assertEqual(rc,2)
        self.assertEqual(stdout.getvalue(),"")
        result=json.loads(stderr.getvalue())
        self.assertEqual(result["failure_category"],"provider_timeout")
        self.assertNotIn("PRIVATE ERROR",stderr.getvalue())
        self.assertNotIn(ident,stderr.getvalue())

    @unittest.skipIf(os.name=="nt","POSIX disposable executable fixture")
    def test_switch_compare_cli_real_mcp_transport_synthetic_only(self):
        import importlib.util
        if importlib.util.find_spec("mcp") is None:self.skipTest("optional gateway SDK unavailable")
        path,ident,row,flat,pub=self.switch_compare_fixture()
        # Exact documented read-only tools through the actual MCP SDK. No
        # credentials, real devices, public spec network or writes in fixture.
        self.exe.write_text(r"""#!/usr/bin/env python3
import json,sys
from pathlib import Path
if "--version" in sys.argv:
 print("mijiaAPI 5.0.0")
 sys.exit(0)
row=DEVICE
spec=FLAT
def record(msg):
 with Path("events.txt").open("a") as f:f.write(msg+"\n")
record("start")
tools={"list_devices":{"home_id":{}},"get_device_spec":{"spec_type":{}},"get_device_properties":{"did":{},"prop_names":{}}}
for line in sys.stdin:
 m=json.loads(line)
 if "id" not in m:continue
 method=m["method"]
 if method=="initialize":
  result={"protocolVersion":m["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"fixture","version":"5.0.0"}}
 elif method=="tools/list":
  result={"tools":[{"name":name,"inputSchema":{"type":"object","properties":props}} for name,props in tools.items()]}
 elif method=="tools/call":
  name,args=m["params"]["name"],m["params"]["arguments"]
  record(name+(":"+",".join(args["prop_names"]) if name=="get_device_properties" else ""))
  if name=="list_devices" and args=={"home_id":row["home_id"]}:data=[row]
  elif name=="get_device_spec" and args=={"spec_type":row["spec_type"]}:data=spec
  elif name=="get_device_properties" and args.get("did")==row["did"]:
   requested=args["prop_names"]
   if requested==["on-2","on-3"]:
    data={"on-2":"<读取失败: code: -10006, message: PRIVATE>","on-3":"<读取失败: unknown PRIVATE>"}
   elif requested==["on-2"]:data={"on-2":False}
   elif requested==["on-3"]:data={}
   else:raise RuntimeError("Unexpected request")
  else:raise RuntimeError("Unexpected request")
  failed=Path("fail-compare").exists() and name=="get_device_properties"
  result={"content":[{"type":"text","text":"PRIVATE ERROR" if failed else json.dumps(data)}],"isError":failed}
 else:result={}
 print(json.dumps({"jsonrpc":"2.0","id":m["id"],"result":result}),flush=True)
""".replace("row=DEVICE","row="+repr(row)).replace("spec=FLAT","spec="+repr(flat)),encoding="utf-8")
        self.exe.chmod(0o700)
        stdout=io.StringIO();stderr=io.StringIO()
        argv=["switch-read-compare","--config",str(path),"--device-id",ident,"--confirm-owner-read"]
        before=path.read_bytes()
        with patch("community_backend.public_spec_metadata",return_value=pub),redirect_stdout(stdout),redirect_stderr(stderr):
            rc=c.main(argv)
        self.assertEqual(rc,0,stderr.getvalue())
        report=json.loads(stdout.getvalue())
        self.assertTrue(report["comparison_complete"])
        self.assertEqual(report["provider_property_requests"],{"grouped":1,"individual":2})
        self.assertEqual(report["arms"]["grouped"]["provider_failure_reasons"],{"reported_timeout":1,"unclassified":1})
        self.assertEqual(report["comparison"]["individual_only_valid"],1)
        self.assertEqual((self.state/"events.txt").read_text().splitlines(),[
            "start","list_devices","get_device_spec","get_device_properties:on-2,on-3",
            "list_devices","get_device_spec","get_device_properties:on-2",
            "list_devices","get_device_spec","get_device_properties:on-3"])
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual((self.state/"auth.json").read_text(),"disposable test fixture\n")
        self.assertNotIn("private-switch",stdout.getvalue())
        self.assertNotIn("PRIVATE",stdout.getvalue())
        self.assertNotIn(ident,stdout.getvalue())
        self.assertFalse((self.dest/"read.token").exists())
        # Whole tool error is not a channel error envelope: stop the
        # explicitly triggered diagnostic rather than issuing singleton calls.
        (self.state/"events.txt").unlink()
        (self.state/"fail-compare").touch()
        stdout=io.StringIO();stderr=io.StringIO()
        with patch("community_backend.public_spec_metadata",return_value=pub),redirect_stdout(stdout),redirect_stderr(stderr):
            rc=c.main(argv)
        self.assertEqual(rc,2)
        self.assertEqual(stdout.getvalue(),"")
        self.assertEqual(json.loads(stderr.getvalue())["failure_category"],"provider_read_failed")
        self.assertNotIn("PRIVATE ERROR",stderr.getvalue())
        self.assertEqual((self.state/"events.txt").read_text().splitlines(),[
            "start","list_devices","get_device_spec","get_device_properties:on-2,on-3"])
        self.assertEqual(path.read_bytes(),before)

    def wizard_fixture(self, factory, refreshed=None):
        home=MagicMock()
        home.owner_homes.return_value=[{"id":"home-a","name":"Home A"},{"id":"home-b","name":"Home B"}]
        provider=MagicMock()
        rows=[{"id":"community_lamp1","community_did":"lamp1","model":"yeelink.light.lamp4",
               "category":"light","spec_type":"urn:miot-spec-v2:device:light:0000A001:yeelink-lamp4:1",
               "kind":"light","name":"Lamp", "room":"Living", "allowed_ops":[]},
              {"id":"community_fan1","community_did":"fan1","model":"dmaker.fan.test",
               "category":"fan","spec_type":"urn:miot-spec-v2:device:fan:0000A005:dmaker-test:1",
               "kind":"fan","name":"Fan", "room":"Bedroom", "allowed_ops":[]}]
        report={"selected_home_rows":3,"counts":{"supported_candidates":2,"unsupported_category":1}}
        provider.inventory.side_effect=[(rows,report),(rows if refreshed is None else refreshed,report)]
        factory.side_effect=[home,provider]
        return home,provider,rows,report

    def test_wizard_explicit_exact_selection_create_readonly(self):
        with patch.object(c,"MijiaProvider") as factory:
            home,provider,rows,report=self.wizard_fixture(factory)
            output=[]
            answers=iter(["YES","2","1","YES"])
            result=c.wizard(self.dest,self.exe,self.state,lambda _:next(answers),output.append)
            self.assertTrue(result["configuration_created"])
            self.assertFalse(result["device_writes_enabled"])
            self.assertFalse(result["service_started"])
            cfg=json.loads((self.dest/"config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["community_home_id"],"home-b")
            self.assertEqual([d["community_did"] for d in cfg["devices"]],["lamp1"])
            self.assertEqual(cfg["devices"][0]["allowed_ops"],[])
            verify_private(self.dest/"read.token")
            verify_private(self.dest/"config.json")
            self.assertFalse((self.dest/"control.token").exists())
            self.assertEqual(provider.inventory.call_count,2)
            provider.set.assert_not_called()
            self.assertNotIn("lamp1",str(output))
            self.assertNotIn("home-b",str(output))
            self.assertNotIn("disposable test fixture",str(output))

    def test_wizard_cancel_before_and_after_private_read(self):
        with patch.object(c,"MijiaProvider") as factory:
            result=c.wizard(self.dest,self.exe,self.state,lambda _:"NO",lambda _:None)
            self.assertEqual(result["status"],"cancelled")
            factory.assert_not_called()
            self.assertFalse(self.dest.exists())
            _,provider,_,_=self.wizard_fixture(factory)
            answers=iter(["YES","1","ALL","NO"])
            result=c.wizard(self.dest,self.exe,self.state,lambda _:next(answers),lambda _:None)
            self.assertEqual(result["status"],"cancelled")
            self.assertFalse(self.dest.exists())
            self.assertEqual(provider.inventory.call_count,1)
            provider.set.assert_not_called()

    def test_wizard_revalidates_identity_before_writing(self):
        with patch.object(c,"MijiaProvider") as factory:
            _,provider,_,_=self.wizard_fixture(factory,refreshed=[])
            answers=iter(["YES","1","1","YES"])
            with self.assertRaises(BridgeError):
                c.wizard(self.dest,self.exe,self.state,lambda _:next(answers),lambda _:None)
            self.assertFalse(self.dest.exists())
            self.assertEqual(provider.inventory.call_count,2)

    def test_wizard_bounds_and_sanitization(self):
        self.assertEqual(c.select_indices("1,3",3),[0,2])
        self.assertEqual(c.select_indices("ALL",3,True),[0,1,2])
        for answer in ("","0","1,1","1,4","ALL","-1","١","1, 2"):
            with self.subTest(answer=answer),self.assertRaises(BridgeError):
                c.select_indices(answer,3)
        self.assertNotIn("\x1b",c.label("lamp\x1b[2J\n"))
        self.assertNotIn("\n",c.label("lamp\x1b[2J\n"))
        self.assertNotIn("\u202e",c.label("lamp\u202e"))

    def test_wizard_cli_refuses_piped_input(self):
        r=subprocess.run([sys.executable,str(Path(c.__file__).resolve()),"wizard",
            "--executable",str(self.exe),"--state-dir",str(self.state),"--dir",str(self.dest)],
            input="YES\n1\nALL\nYES\n",capture_output=True,text=True)
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertFalse(self.dest.exists())

    @unittest.skipIf(os.name == "nt", "POSIX pseudo-terminal smoke; Windows exercises wizard logic and pipe rejection above")
    def test_real_tty_and_mcp_provider_wizard(self):
        import pty
        import select
        import time
        import errno
        import importlib.util
        if importlib.util.find_spec("mcp") is None:
            self.skipTest("optional MCP SDK not installed")
        # Actual local MCP stdio transport with synthetic data only. This
        # executable never contacts any service or reads the auth fixture.
        self.exe.write_text("""#!/usr/bin/env python3
import json,sys
if "--version" in sys.argv:
 print("mijiaAPI 5.0.0")
 sys.exit(0)
home={"id":"synthetic-home","name":"Synthetic"}
device={"home_id":"synthetic-home","did":"lamp1","model":"yeelink.light.lamp4","name":"Lamp","room":"Living","spec_type":"urn:miot-spec-v2:device:light:0000A001:yeelink-lamp4:1","isOnline":True}
methods={"list_homes":{},"list_devices":{"home_id":{"type":"string"}}}
for line in sys.stdin:
 msg=json.loads(line)
 if "id" not in msg: continue
 method=msg["method"]
 if method=="initialize":
  result={"protocolVersion":msg["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"fixture","version":"5.0.0"}}
 elif method=="tools/list":
  result={"tools":[{"name":name,"inputSchema":{"type":"object","properties":props}} for name,props in methods.items()]}
 elif method=="tools/call":
  name=msg["params"]["name"]
  args=msg["params"].get("arguments",{})
  if name=="list_homes" and not args: data=[home]
  elif name=="list_devices" and args=={"home_id":"synthetic-home"}: data=[device]
  else: raise RuntimeError("Unapproved fixture tool")
  result={"content":[{"type":"text","text":json.dumps(data)}],"isError":False}
 else: result={}
 print(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":result}),flush=True)
""",encoding="utf-8")
        self.exe.chmod(0o700)
        master,slave=pty.openpty()
        command=[sys.executable,str(Path(c.__file__).resolve()),"wizard",
                 "--executable",str(self.exe),"--state-dir",str(self.state),"--dir",str(self.dest)]
        proc=subprocess.Popen(command,stdin=slave,stdout=slave,stderr=slave)
        os.close(slave)
        try:
            os.write(master,b"YES\n1\nALL\nYES\n")
            data=bytearray()
            deadline=time.monotonic()+45
            while time.monotonic()<deadline:
                ready,_,_=select.select([master],[],[],0.2)
                if ready:
                    try:
                        raw=os.read(master,4096)
                    except OSError as exc:
                        if exc.errno==errno.EIO: break
                        raise
                    if not raw:break
                    data.extend(raw)
                elif proc.poll() is not None:
                    break
            self.assertEqual(proc.wait(timeout=5),0,data.decode("utf-8",errors="replace"))
            cfg=json.loads((self.dest/"config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["community_home_id"],"synthetic-home")
            self.assertEqual(cfg["devices"][0]["community_did"],"lamp1")
            self.assertFalse(cfg["allow_writes"])
            self.assertNotIn(b"synthetic-home",data)
            self.assertNotIn(b"disposable test fixture",data)
            self.assertFalse((self.dest/"control.token").exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)

    def test_second_home_port_exact_allowlist(self):
        c.prepare(self.dest,self.exe,self.state,"home-a",True,port=9272)
        cfg=json.loads((self.dest/"config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["allowed_hosts"],["127.0.0.1:9272","localhost:9272"])
        self.assertEqual(cfg["allowed_origins"],["http://127.0.0.1:9272","http://localhost:9272"])
        with self.assertRaises(BridgeError):
            c.settings(self.exe,self.state,"home-a",0)
    def test_invalid_home(self):
        with self.assertRaises(BridgeError):c.prepare(self.dest,self.exe,self.state,"not/home")
        self.assertFalse(self.dest.exists())
if __name__=="__main__":unittest.main()
