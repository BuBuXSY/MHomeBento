"""Startup plan format and guarded listener acceptance tests; never install services."""
import hashlib
import contextlib
import io
import http.client
import json
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import time
import unittest
from unittest.mock import patch, MagicMock
import xml.etree.ElementTree as ET

import mhomebento as h
from private_files import verify_private, private_directory, write_private_new
import startup as s

ENTRY = str(Path(s.__file__).resolve())
FIXTURE_SID = "S-1-5-21-123456789-123456789-123456789-1001"
POSIX_ROOT = os.name == "posix" and os.getuid() == 0
ordinary_owner_only = unittest.skipIf(
    POSIX_ROOT, "Native startup plan/run requires an ordinary POSIX owner; root guard not bypassed"
)

class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()/"private test"
        h.init(self.root)
        self.config=self.root/"config.json"
        self.native=s.host_platform()
        if self.native not in s.PLATFORMS:self.skipTest("native plan platform unavailable")

    def call(self, *args):
        return subprocess.run([sys.executable, ENTRY, *map(str,args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def preview(self, **kwargs):
        return s.plan(self.config,9271,**kwargs)

    def edit(self, **values):
        c=json.loads(self.config.read_text(encoding="utf-8"))
        c.update(values)
        self.config.write_text(json.dumps(c,ensure_ascii=False),encoding="utf-8")

    @ordinary_owner_only
    def test_private_preview_and_exclusive_output(self):
        # Generation must not construct a Gateway or run any service supervisor.
        # Windows SID and ACL metadata checks are native and are not service calls.
        old=self.config.read_bytes()
        with patch.object(h,"Gateway",side_effect=AssertionError("no backend calls")):
            report=self.preview(instance="home-a")
            self.assertFalse(report["template_written"])
            self.assertEqual(report["runtime_preflight"], "not_required")
            self.assertTrue(report["manual_activation_required"])
            self.assertFalse(report["service_started"])
            self.assertFalse(report["service_installed"])
            self.assertEqual(report["loopback"],"127.0.0.1:9271")
            destination=self.root/report["filename"]
            self.assertFalse(destination.exists())
            r=self.preview(instance="home-a",output=destination)
            self.assertTrue(r["template_written"])
            self.assertTrue(destination.is_file())
            verify_private(destination)
            template=destination.read_text(encoding="utf-8")
            secret=(self.root/"read.token").read_text(encoding="utf-8").strip()
            self.assertNotIn(secret,template)
            self.assertNotIn((self.root/"control.token").read_text(encoding="utf-8").strip(),template)
            self.assertIn(hashlib.sha256(old).hexdigest(),template)
            before=destination.read_bytes()
            with self.assertRaises(s.StartupError):
                self.preview(instance="home-a",output=destination)
            self.assertEqual(destination.read_bytes(),before)
        self.assertEqual(self.config.read_bytes(),old)

    @ordinary_owner_only
    def test_two_instance_templates_keep_ports_configs_separate(self):
        other=self.root.parent/"other household"
        h.init(other)
        cfg=other/"config.json"
        configuration=json.loads(cfg.read_text(encoding="utf-8"))
        configuration.update(allowed_hosts=["127.0.0.1:9272"],allowed_origins=[])
        cfg.write_text(json.dumps(configuration),encoding="utf-8")
        first=self.preview(instance="home-a")
        second=s.plan(cfg,9272,instance="home-b")
        self.assertNotEqual(first["filename"],second["filename"])
        self.assertEqual(first["loopback"],"127.0.0.1:9271")
        self.assertEqual(second["loopback"],"127.0.0.1:9272")
        a=s.launch_args(self.config,9271,hashlib.sha256(self.config.read_bytes()).hexdigest())
        b=s.launch_args(cfg,9272,hashlib.sha256(cfg.read_bytes()).hexdigest())
        self.assertEqual(a[0],b[0])
        self.assertEqual(a[a.index("--config")+1],str(self.config))
        self.assertEqual(b[b.index("--config")+1],str(cfg))
        self.assertEqual(a[a.index("--port")+1],"9271")
        self.assertEqual(b[b.index("--port")+1],"9272")
        self.assertNotEqual(a[-1],b[-1])
        with self.assertRaises(s.StartupError):
            s.plan(cfg,9271,instance="home-a")

    @ordinary_owner_only
    def test_cli_valid_plan_preview(self):
        result=self.call("plan","--config",self.config,"--port","9271")
        self.assertEqual(result.returncode,0,result.stderr)
        plan=json.loads(result.stdout)
        self.assertFalse(plan["template_written"])
        self.assertFalse((self.root/plan["filename"]).exists())

    def test_cli_invalid_binding(self):
        existing=set(p.name for p in self.root.iterdir())
        result=self.call("plan","--config",self.config,"--port","9272")
        self.assertEqual(result.returncode,78,result.stderr)
        self.assertIn("loopback_host_port_mismatch",result.stderr)
        self.assertFalse(result.stdout)
        self.assertEqual(set(p.name for p in self.root.iterdir()),existing)
        # A foreign Host or a remote Origin cannot be installed silently.
        for hosts,origins in (
            (["127.0.0.1:9271","*"],[]),
            (["127.0.0.1:9271"],["https://remote.example"]),
            (["127.0.0.1:9271","127.0.0.1:9271"],[]),
            (["localhost:9271"],[]),
        ):
            self.edit(allowed_hosts=hosts,allowed_origins=origins)
            with self.assertRaises(s.StartupBindingError):
                self.preview()

    def test_wrong_port_cli_refuses_plan_run_and_verify_without_change(self):
        # Exact owner-reported failure: config allows 19284, launch 19285.
        # No gateway construction, listener bind or unauthenticated probe.
        self.edit(allowed_hosts=["127.0.0.1:19284","localhost:19284"],
                  allowed_origins=["http://127.0.0.1:19284"])
        raw=self.config.read_bytes()
        token=(self.root/"read.token").read_bytes()
        sha=hashlib.sha256(raw).hexdigest()
        with patch.object(h,"Gateway",side_effect=AssertionError("no gateway allowed")), \
             patch.object(s,"LoopbackHTTPServer",side_effect=AssertionError("no listener allowed")), \
             patch.object(s,"probe_boundaries",side_effect=AssertionError("no probe allowed")):
            with self.assertRaisesRegex(s.StartupBindingError,"loopback_host_port_mismatch"):
                s.plan(self.config,19285)
            with self.assertRaisesRegex(s.StartupBindingError,"loopback_host_port_mismatch"):
                s.run(self.config,19285,sha)
            with self.assertRaisesRegex(s.StartupBindingError,"loopback_host_port_mismatch"):
                s.verify(self.config,19285)
        for command,extra in (("plan",()),("run",("--config-sha256",sha)),("verify",())):
            with self.subTest(command=command):
                result=self.call(command,"--config",self.config,"--port","19285",*extra)
                self.assertEqual(result.returncode,78,result.stderr)
                self.assertIn("loopback_host_port_mismatch",result.stderr)
                self.assertNotIn(str(self.root),result.stderr)
                self.assertFalse(result.stdout)
        self.assertEqual(raw,self.config.read_bytes())
        self.assertEqual(token,(self.root/"read.token").read_bytes())
        # Use the actual CLI/process identity: the valid binding is a preview
        # for an ordinary owner, but must still refuse plan/run under root.
        result=self.call("plan","--config",self.config,"--port","19284")
        if POSIX_ROOT:
            self.assertEqual(result.returncode,2,result.stderr)
            self.assertIn("native_startup_requires_ordinary_owner",result.stderr)
            self.assertFalse(result.stdout)
            # Reserve an unrelated ephemeral port even in a regression where
            # the root guard might fail; do not try to bind a household port.
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as reserved:
                reserved.bind(("127.0.0.1",0))
                port=reserved.getsockname()[1]
                self.edit(allowed_hosts=[f"127.0.0.1:{port}"],allowed_origins=[])
                digest=hashlib.sha256(self.config.read_bytes()).hexdigest()
                result=self.call("run","--config",self.config,"--port",str(port),
                                 "--config-sha256",digest)
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertIn("native_startup_requires_ordinary_owner",result.stderr)
                self.assertFalse(result.stdout)
        else:
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)["loopback"],"127.0.0.1:19284")

    @unittest.skipIf(os.name == "nt", "POSIX privileged-account refusal")
    def test_root_cli_prioritizes_binding_then_refuses_valid_owner_config(self):
        # Model the actual CLI root identity without elevating or installing services.
        raw=self.config.read_bytes()
        sha=hashlib.sha256(raw).hexdigest()
        with patch.object(s.os, "getuid", return_value=0), \
             patch.object(s, "config_snapshot", return_value=(self.config,json.loads(raw),sha)) as snapshot, \
             patch.object(s, "verify_ref", side_effect=AssertionError("no token metadata")), \
             patch.object(s, "check_runtime", side_effect=AssertionError("no runtime")), \
             patch.object(h, "Gateway", side_effect=AssertionError("no gateway")), \
             patch.object(s, "LoopbackHTTPServer", side_effect=AssertionError("no listener")), \
             patch.object(s, "probe_boundaries", side_effect=AssertionError("no probe")):
            for command,extra in (("plan",()),("run",("--config-sha256",sha)),("verify",())):
                cases=[(9272,78,"loopback_host_port_mismatch")]
                if command!="verify":
                    cases.append((9271,2,"native_startup_requires_ordinary_owner"))
                for port,code,reason in cases:
                    with self.subTest(command=command,port=port):
                        out,err=io.StringIO(),io.StringIO()
                        before=snapshot.call_count
                        with patch.object(s.sys,"argv",[ENTRY,command,"--config",str(self.config),"--port",str(port),*extra]), \
                             contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
                            self.assertEqual(s.main(),code)
                        self.assertEqual(snapshot.call_count,before+1)
                        self.assertIn(reason,err.getvalue())
                        self.assertFalse(out.getvalue())
                        self.assertNotIn(str(self.root),err.getvalue())
        self.assertEqual(raw,self.config.read_bytes())

    def test_correct_host_wrong_origin_receives_fixed_binding_error(self):
        self.edit(allowed_hosts=["127.0.0.1:9271"],allowed_origins=["http://localhost:9272"])
        result=self.call("plan","--config",self.config,"--port","9271")
        self.assertEqual(result.returncode,78,result.stderr)
        self.assertIn("loopback_origin_port_mismatch",result.stderr)
        with self.assertRaisesRegex(s.StartupBindingError,"loopback_origin_port_mismatch"):
            self.preview()

    def test_verify_detects_wrong_http_boundary_without_leaking_response(self):
        observed=[]
        class FakeService(BaseHTTPRequestHandler):
            mode="always403"
            def log_message(self,*a):pass
            def do_POST(self):
                observed.append((self.path,self.headers.get("Host"),self.headers.get("Origin"),
                                 self.headers.get("Authorization")))
                self.send_response(403 if self.mode=="always403" else 401)
                self.send_header("Content-Length","0")
                self.send_header("X-Private-Test","do-not-print-provider-detail")
                self.end_headers()
        with HTTPServer(("127.0.0.1",0),FakeService) as fake:
            port=fake.server_port
            self.edit(allowed_hosts=[f"127.0.0.1:{port}"],allowed_origins=[])
            worker=threading.Thread(target=fake.serve_forever,daemon=True)
            worker.start()
            try:
                result=self.call("verify","--config",self.config,"--port",str(port))
                self.assertEqual(result.returncode,1,result.stderr)
                self.assertIn("no_token; unexpected HTTP 403",result.stderr)
                self.assertFalse(result.stdout)
                self.assertNotIn("do-not-print-provider-detail",result.stderr)
                FakeService.mode="always401"
                result=self.call("verify","--config",self.config,"--port",str(port))
                self.assertEqual(result.returncode,1,result.stderr)
                self.assertIn("foreign_host; unexpected HTTP 401",result.stderr)
                self.assertEqual(len(observed),3)
                self.assertEqual(observed[0],("/mcp",f"127.0.0.1:{port}",None,None))
                self.assertEqual(observed[2],("/mcp",f"mhomebento.invalid:{port}",None,None))
            finally:
                fake.shutdown()
                worker.join(timeout=2)

    def test_write_mode_and_invalid_port_refused(self):
        self.edit(allow_writes=True)
        with self.assertRaisesRegex(s.StartupError,"explicitly read-only"):self.preview()
        self.edit(allow_writes=False)
        for port in (0, 22, 65536):
            with self.assertRaisesRegex(s.StartupError,"unprivileged TCP port"):s.plan(self.config,port)

    @ordinary_owner_only
    def test_client_write_grants_refused(self):
        self.edit(allow_writes=False,clients=[{"devices":{"living_room_light":["power"]},"token_file":"noop"}])
        with self.assertRaisesRegex(s.StartupError,"refuses client write grants"):self.preview()

    @ordinary_owner_only
    def test_refuses_output_outside_private_directory_and_unsafe_name(self):
        with self.assertRaises(s.StartupError):
            self.preview(output=self.root.parent/"local.mhomebento.home-9271.plist")
        with self.assertRaises(s.StartupError):
            self.preview(instance="other\n[Service]")
        self.assertFalse((self.root.parent/"local.mhomebento.home-9271.plist").exists())

    @unittest.skipIf(os.name=="nt","POSIX link and private mode test")
    def test_refuses_link_or_broad_config_and_hardlink(self):
        symlink=self.root/"linked.json";symlink.symlink_to(self.config)
        with self.assertRaises(s.StartupError):s.plan(symlink,9271)
        self.config.chmod(0o644)
        with self.assertRaises(Exception): self.preview()
        self.config.chmod(0o600)
        hard=self.root/"hard.json";os.link(self.config,hard)
        with self.assertRaises(s.MaintenanceError):self.preview()

    @ordinary_owner_only
    def test_hash_change_refused_before_gateway_construction(self):
        digest=hashlib.sha256(self.config.read_bytes()).hexdigest()
        self.edit(dashboard_enabled=False)
        with patch.object(h,"Gateway",side_effect=AssertionError("no backend allowed")):
            with self.assertRaisesRegex(s.StartupError,"changed"):
                s.run(self.config,9271,digest)

    def community_fixture(self):
        state=self.root/"provider";private_directory(state)
        # A real owner-installed provider is required at activation. Preview
        # checks only metadata; deliberately invalid token contents are safe.
        write_private_new(state/"auth.json","not real credentials")
        provider=self.root/("mijiaAPI.exe" if os.name=="nt" else "mijiaAPI")
        provider.write_text("must not execute",encoding="utf-8")
        provider.chmod(0o700)
        self.edit(backend="community_cloud",experimental_mi_home=True,
                  community_executable=str(provider), community_state_dir=str(state),
                  community_home_id="test-home",devices=[])
        return state

    def test_community_metadata_does_not_read_auth_or_invoke_provider(self):
        state=self.community_fixture()
        with patch.object(h,"Gateway",side_effect=AssertionError("no provider calls")), \
             patch("community_backend.check_community_mcp_runtime",create=True) as check:
            # Config hash stays unchanged if upstream refreshes auth.
            _,_,first=s.check_config(self.config,9271)
            (state/"auth.json").write_text("refreshed (synthetic)",encoding="utf-8")
            _,_,second=s.check_config(self.config,9271)
            self.assertEqual(first,second)
            check.assert_not_called()

    @ordinary_owner_only
    def test_community_owner_preview_checks_runtime_without_invoking_provider(self):
        self.community_fixture()
        with patch.object(h,"Gateway",side_effect=AssertionError("no provider calls")), \
             patch("community_backend.check_community_mcp_runtime",create=True) as check:
            report=self.preview()
            self.assertTrue(report["read_only"])
            self.assertEqual(report["runtime_preflight"],"community_mcp_compatible")
            check.assert_called_once_with()

    @ordinary_owner_only
    def test_community_runtime_failure_refuses_plan_and_run(self):
        from cloud_bridge import BridgeError
        state=self.community_fixture()
        # No service plan file should be created and no backend construction
        # or listener bind should occur when the gateway interpreter is bad.
        file_suffix={"linux":".service","macos":".plist","windows":".xml"}[self.native]
        destination=self.root/("local.mhomebento.home-9271"+file_suffix)
        digest=hashlib.sha256(self.config.read_bytes()).hexdigest()
        for category in ("gateway_dependency_missing","gateway_dependency_incompatible"):
            with self.subTest(category=category), \
                 patch("community_backend.check_community_mcp_runtime",create=True,
                       side_effect=BridgeError("synthetic secret not for logs",category=category)) as check, \
                 patch.object(h,"Gateway",side_effect=AssertionError("no backend allowed")), \
                 patch.object(s,"LoopbackHTTPServer",side_effect=AssertionError("no listener allowed")):
                with self.assertRaises(s.StartupRuntimeError) as plan_error:
                    self.preview(output=destination)
                self.assertEqual(plan_error.exception.category,category)
                self.assertFalse(destination.exists())
                with self.assertRaises(s.StartupRuntimeError) as run_error:
                    s.run(self.config,9271,digest)
                self.assertEqual(run_error.exception.category,category)
                self.assertEqual(check.call_count,2)
                self.assertEqual((state/"auth.json").read_text(),"not real credentials\n")

    @ordinary_owner_only
    def test_missing_sdk_cli_reports_fixed_category_before_bind(self):
        self.community_fixture()
        # -S excludes normal site-packages even when the test runner has MCP.
        # This exercises the actual CLI path rather than a patched preflight.
        env={k:v for k,v in os.environ.items() if k != "PYTHONPATH"}
        # Runtime guard has to behave identically after owner login/restart.
        digest=hashlib.sha256(self.config.read_bytes()).hexdigest()
        for command, extra in (("plan",[]),("run",["--config-sha256",digest])):
            with self.subTest(command=command):
                cmd=[sys.executable,"-S",ENTRY,command,"--config",str(self.config),"--port","9271",*extra]
                result=subprocess.run(cmd,env=env,capture_output=True,text=True,encoding="utf-8",timeout=60)
                self.assertEqual(result.returncode,78,result.stderr)
                self.assertIn("gateway_dependency_missing",result.stderr)
                self.assertNotIn(str(self.root),result.stderr)
                self.assertNotIn("not real credentials",result.stderr)
                self.assertEqual(result.stdout,"")

    @unittest.skipIf(os.name=="nt","POSIX venv executable symlink")
    def test_plan_preserves_gateway_venv_launcher(self):
        # Verify an interpreter symlink in a private venv is never replaced
        # by the base Python path on a saved restart plan.
        venv_bin=self.root/"venv bin"
        venv_bin.mkdir(mode=0o700)
        launcher=venv_bin/"python3"
        launcher.symlink_to(Path(sys.executable).resolve(strict=True))
        with patch.object(s.sys,"executable",str(launcher)):
            argv=s.launch_args(self.config,9271,"0"*64)
        self.assertEqual(argv[0],str(launcher))
        self.assertNotEqual(argv[0],str(launcher.resolve()))

    def test_cross_platform_renderers(self):
        # Parse actual serializations, not shell text or service installation.
        argv=["/opt/venv/python","-B","/opt/mhome/startup.py","run",
              "--config","/tmp/private test/config.json","--port","9271",
              "--config-sha256","0"*64]
        name="local.mhomebento.home-9271"
        plist=plistlib.loads(s.launchd_plist(name,argv).encode())
        self.assertEqual(plist["ProgramArguments"],argv)
        self.assertTrue(plist["RunAtLoad"])
        self.assertEqual(plist["KeepAlive"],{"SuccessfulExit":False})
        self.assertNotIn("UserName",plist)
        unit=s.systemd_user_unit(name,argv)
        self.assertIn('ExecStart="/opt/venv/python" "-B"',unit)
        self.assertIn('"/tmp/private test/config.json"',unit)
        self.assertIn("NoNewPrivileges=yes",unit)
        self.assertIn("RestartPreventExitStatus=78",unit)
        self.assertNotIn("User=root",unit)
        self.assertNotIn("sudo",unit)
        root=ET.fromstring(s.windows_task_xml(name,argv,FIXTURE_SID))
        namespace={"t":s.NS}
        self.assertEqual(root.findtext(".//t:LogonTrigger/t:UserId",namespaces=namespace),FIXTURE_SID)
        self.assertEqual(root.findtext(".//t:Principal/t:LogonType",namespaces=namespace),"InteractiveToken")
        self.assertEqual(root.findtext(".//t:Principal/t:RunLevel",namespaces=namespace),"LeastPrivilege")
        self.assertEqual(root.findtext(".//t:Exec/t:Command",namespaces=namespace),argv[0])
        self.assertIn('"/tmp/private test/config.json"',root.findtext(".//t:Arguments",namespaces=namespace))
        self.assertEqual(root.findtext(".//t:ExecutionTimeLimit",namespaces=namespace),"PT0S")

    def test_openwrt_foreground_only(self):
        with patch.object(s,"host_platform",return_value="openwrt"):
            with self.assertRaisesRegex(s.StartupError,"foreground"):
                s.choose_platform("auto")
            # Root stops before platform generation; an ordinary owner must
            # instead get the same platform-specific foreground error.
            reason="native_startup_requires_ordinary_owner" if POSIX_ROOT else "foreground"
            with self.assertRaisesRegex(s.StartupError,reason):
                self.preview()

    def test_numeric_loopback_bind_never_resolves_hostname(self):
        with patch("socket.getfqdn",side_effect=AssertionError("must not resolve hostname")):
            with s.LoopbackHTTPServer(("127.0.0.1",0),h.Handler) as server:
                self.assertEqual(server.server_name,"127.0.0.1")
                self.assertGreater(server.server_port,0)
                self.assertEqual(server.server_port,server.server_address[1])
            with self.assertRaises(s.StartupError):
                s.LoopbackHTTPServer(("0.0.0.0",0),h.Handler)

    def test_live_listener_is_exclusive_and_clean_restart(self):
        # Active listener must never be stolen, including by another gateway.
        with h.LoopbackHTTPServer(("127.0.0.1",0),h.Handler) as first:
            port=first.server_port
            with self.assertRaises(OSError):
                h.LoopbackHTTPServer(("127.0.0.1",port),h.Handler)
            with self.assertRaises(OSError):
                s.LoopbackHTTPServer(("127.0.0.1",port),h.Handler)
        with h.LoopbackHTTPServer(("127.0.0.1",port),h.Handler) as restarted:
            self.assertEqual(restarted.server_port,port)
        with self.assertRaises(h.Rejected):
            h.LoopbackHTTPServer(("0.0.0.0",0),h.Handler)

    @ordinary_owner_only
    def test_guarded_runtime_actual_readonly_mcp(self):
        # Start only a disposable loopback demo test child, not an OS service.
        listener=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        listener.bind(("127.0.0.1",0));port=listener.getsockname()[1];listener.close()
        self.edit(allowed_hosts=[f"127.0.0.1:{port}"],allowed_origins=[])
        digest=hashlib.sha256(self.config.read_bytes()).hexdigest()
        # POSIX can immediately rebind after clean shutdown; on Windows the
        # exclusive listener may retain TIME_WAIT, so the native runtime test
        # checks one launch and the separate no-connection test checks restart.
        original_token=(self.root/"read.token").read_bytes()
        runs=1 if os.name=="nt" else 2
        for _ in range(runs):
            process=subprocess.Popen([sys.executable, ENTRY,"run","--config",str(self.config),
                                      "--port",str(port),"--config-sha256",digest],
                                     stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                deadline=time.monotonic()+45
                while time.monotonic()<deadline:
                    try:
                        with socket.create_connection(("127.0.0.1",port),timeout=.2):break
                    except OSError:
                        if process.poll() is not None:
                            self.fail(f"Guarded demo listener exited with code {process.returncode}")
                        time.sleep(.1)
                else:self.fail("Guarded demo listener did not start within 45 seconds")
                def rpc(headers,method,params=None):
                    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
                    try:
                        conn.request("POST","/mcp",json.dumps(
                            {"jsonrpc":"2.0","id":1,"method":method,"params":params or {}}),
                            {"Content-Type":"application/json",**headers})
                        res=conn.getresponse()
                        raw=res.read()
                        return res.status,json.loads(raw) if raw else None
                    finally:conn.close()
                self.assertEqual(rpc({},"tools/list")[0],401)
                verification=self.call("verify","--config",self.config,"--port",str(port))
                self.assertEqual(verification.returncode,0,verification.stderr)
                report=json.loads(verification.stdout)
                self.assertEqual(report["http_status"],{"no_token":401,"foreign_host":403,"foreign_origin":403})
                self.assertFalse(report["auth_header_sent"])
                self.assertEqual(report["control_commands_sent"],0)
                self.assertFalse(report["gateway_identity_verified"])
                self.assertFalse(report["service_autostart_verified"])
                self.assertFalse(report["physical_appliance_verification"])
                token=(self.root/"read.token").read_text(encoding="utf-8").strip()
                code, body=rpc({"Authorization":"Bearer "+token},"tools/list")
                self.assertEqual(code,200)
                self.assertEqual(rpc({"Authorization":"Bearer "+token,"Host":"mhomebento.invalid"},"tools/list")[0],403)
                self.assertEqual(rpc({"Authorization":"Bearer "+token,"Origin":"http://mhomebento.invalid"},"tools/list")[0],403)
                self.assertNotIn("set_device",{t["name"] for t in body["result"]["tools"]})
                self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in body["result"]["tools"]))
                code,body=rpc({"Authorization":"Bearer "+token},"tools/call",{"name":"get_gateway_info","arguments":{}})
                self.assertEqual(code,200)
                data=json.loads(body["result"]["content"][0]["text"])
                self.assertEqual(data["mode"],"read_only")
                control=(self.root/"control.token").read_text(encoding="utf-8").strip()
                self.assertEqual(rpc({"Authorization":"Bearer "+control},"tools/list")[0],401)
            finally:
                process.terminate()
                try:process.communicate(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.communicate()
            self.assertEqual((self.root/"read.token").read_bytes(),original_token)
            self.assertEqual(hashlib.sha256(self.config.read_bytes()).hexdigest(),digest)

if __name__=="__main__":unittest.main()
