"""Owner pilot regressions against actual loopback demo transport; no real appliances."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from http.server import HTTPServer

import control_acceptance as pilot
import mhomebento as h
from mcp_client import LinkError


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "private-config"
        h.init(self.root)
        self.cfg = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.cfg["allow_writes"] = True
        self.cfg["devices"][0]["allowed_ops"].append("color_temperature")
        self.cfg["devices"].append({"id":"ordinary_fan","kind":"fan","name":"Private fan","room":"Private room","allowed_ops":["power","percentage"]})
        self.server = HTTPServer(("127.0.0.1", 0), h.Handler)
        host = f"127.0.0.1:{self.server.server_port}"
        self.cfg["allowed_hosts"] = [host]
        self.gateway = h.Gateway(self.cfg, self.root)
        self.server.gateway = self.gateway
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://{host}/mcp"
        self.device = "living_room_light"
        self.read = self.root / "read.token"
        self.control = self.root / "control.token"
        self.gateway.backend.set = MagicMock(wraps=self.gateway.backend.set)

    def cli(self, *args, token=None, device=None, demo=True, operation="power", desired="on"):
        cmd = [sys.executable, str(Path(pilot.__file__).resolve()), "--url", self.url,
               "--control-token-file", str(token or self.control), "--device", device or self.device,
               "--operation", operation, "--target", str(desired)]
        if demo:
            cmd.append("--demo")
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=30,
                              env=dict(os.environ, PYTHONUTF8="1"), input="YES\n")

    def execute(self, answer, *, link=None, desired="on"):
        link = link or pilot.PilotLink(self.url, self.control, demo=True)
        return pilot.run_pilot(link, self.device, desired, apply=True, ask=answer, show=lambda _: None)

    def readiness_cli(self, *args, token=None, device=None, demo=True):
        cmd = [sys.executable, str(Path(pilot.__file__).resolve()), "--url", self.url,
               "--read-token-file", str(token or self.read), "--device", device or self.device,
               "--readiness"] + (["--demo"] if demo else []) + list(args)
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=30,
                              env=dict(os.environ, PYTHONUTF8="1"))

    def test_readiness_actual_loopback_only_read_token_and_anonymous_receipt(self):
        proc = self.readiness_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(r["status"], "simulation_readiness_only")
        self.assertTrue(r["exact_device_state_verified"])
        self.assertTrue(r["power_capability_detected"])
        self.assertFalse(r["physical_verification"])
        self.assertFalse(r["control_permission_verified"])
        self.assertEqual(r["control_commands_sent"], 0)
        for secret in (self.device, "客厅", self.read.read_text().strip(), self.url):
            self.assertNotIn(secret, proc.stdout)
        for args, kwargs in ((("--apply",), {}), (("--target", "on"), {}),
                             ((), {"token": self.control}), ((), {"demo": False}),
                             ((), {"device": "room_temperature"})):
            self.assertNotEqual(self.readiness_cli(*args, **kwargs).returncode, 0)
        self.gateway.backend.set.assert_not_called()

    def test_readiness_community_and_standalone_stop_before_any_device_query(self):
        for backend, status in (("community_cloud", "community_read_only_no_control_path"),
                                ("mijia_cloud", "community_read_only_no_control_path"),
                                ("standalone", "authorization_pending")):
            with self.subTest(backend=backend):
                link = MagicMock()
                link.check.return_value = {"gateway": {"backend": backend, "simulated": False}}
                r = pilot.inspect_readiness(link, self.device)
                self.assertEqual(r["status"], status)
                self.assertEqual(r["control_commands_sent"], 0)
                self.assertFalse(r["exact_device_state_verified"])
                link.remote_tool.assert_not_called()

    def test_readiness_exact_native_or_ha_evidence_no_write_and_drift_refused(self):
        for backend in ("miot_lan", "ha"):
            target = {"id": self.device, "kind": "light", "backend": backend,
                      "name": "Private test light", "room": "Private test room", "allowed_ops": []}
            compat = {"device": target, "write_access": False, "currently_verified_operations": {},
                      "physical_verification": False, "read_status": "reported",
                      "detected_operations": {"power": {"type": "boolean"}}}
            observed = {"device": target, "state": "off"}
            for override, expected in (({}, "ready_for_owner_grant_review"),
                                       ({"state": "unknown"}, "device_read_unverified"),
                                       ({"device": dict(target, id="wrong")}, "device_read_unverified")):
                link = MagicMock()
                link.check.return_value = {"gateway": {"backend": backend, "simulated": False,
                                                        "scope": pilot.REAL_BACKENDS[backend]}}
                link.decode_tool.side_effect = [compat, dict(observed, **override)]
                r = pilot.inspect_readiness(link, self.device)
                self.assertEqual(r["status"], expected)
                self.assertFalse(r["control_permission_verified"])
                self.assertEqual(r["control_commands_sent"], 0)
                self.assertEqual([c.args[0] for c in link.remote_tool.call_args_list],
                                 ["get_device_compatibility", "get_device_state"])
                self.assertNotIn("Private", json.dumps(r))
            link = MagicMock()
            link.check.return_value = {"gateway": {"backend": backend, "simulated": False,
                                                    "scope": pilot.REAL_BACKENDS[backend]}}
            link.decode_tool.side_effect = [dict(compat, detected_operations={}), observed]
            self.assertEqual(pilot.inspect_readiness(link, self.device)["status"],
                             "power_capability_unverified")

    def test_actual_cli_preview_is_read_only_and_sanitized(self):
        p = self.cli()
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["status"], "preview_ready")
        self.assertEqual(r["before_gateway_state"], "off")
        self.assertEqual(r["command_dispatch"], "not_attempted")
        self.assertEqual(r["dispatch_stage"], "not_started")
        self.assertFalse(r["owner_confirmation_received"])
        self.assertFalse(r["final_preflight_passed"])
        self.assertFalse(r["gateway_fresh_readback_matches"])
        self.assertFalse(r["physical_verification"])
        self.assertNotIn(self.device, p.stdout)
        self.assertNotIn("客厅", p.stdout)
        self.assertNotIn(self.control.read_text().strip(), p.stdout)
        self.gateway.backend.set.assert_not_called()

    def test_actual_cli_help_formats_numeric_target_without_credentials(self):
        proc = subprocess.run([sys.executable, str(Path(pilot.__file__).resolve()), "--help"],
                              capture_output=True, encoding="utf-8", timeout=15,
                              env=dict(os.environ, PYTHONUTF8="1"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("integer percent or K", proc.stdout)
        self.assertIn("--operation", proc.stdout)
        self.gateway.backend.set.assert_not_called()

    def test_noninteractive_apply_refused_and_wrong_modes(self):
        self.assertEqual(self.cli("--apply").returncode, 2)
        for kwargs in ({"demo": False}, {"token": self.read}, {"device": "room_temperature"}):
            r = self.cli(**kwargs)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout)["status"], "preflight_refused")
        self.gateway.backend.set.assert_not_called()

    def test_exact_one_demo_action_produces_simulation_only_receipt(self):
        r = self.execute(lambda _: "YES")
        self.assertEqual(r["status"], "simulation_match")
        self.assertTrue(r["gateway_command_readback_matches"])
        self.assertEqual(r["after_gateway_state"], "on")
        self.assertEqual(r["dispatch_stage"], "fresh_gateway_readback_matches")
        self.assertEqual(r["command_dispatch"], "receipt_received")
        self.assertTrue(r["owner_confirmation_received"])
        self.assertTrue(r["final_preflight_passed"])
        self.assertTrue(r["gateway_fresh_readback_matches"])
        self.assertFalse(r["physical_verification"])
        self.assertFalse(r["owner_observation_matches"])
        self.gateway.backend.set.assert_called_once()
        self.assertNotIn(self.device, json.dumps(r))

    @unittest.skipIf(os.name == "nt", "POSIX PTY integration only")
    def test_actual_interactive_cli_demo_one_action(self):
        import pty
        import select
        import time
        master, slave = pty.openpty()
        proc = None
        try:
            proc = subprocess.Popen([sys.executable, str(Path(pilot.__file__).resolve()), "--url", self.url,
                                     "--control-token-file", str(self.control), "--device", self.device,
                                     "--target", "on", "--demo", "--apply"],
                                    stdin=slave, stderr=slave, stdout=subprocess.PIPE,
                                    env=dict(os.environ, PYTHONUTF8="1"))
            os.close(slave)
            slave = None
            prompt = b""
            until = time.monotonic() + 20
            while b"YES" not in prompt and time.monotonic() < until:
                readable, _, _ = select.select([master], [], [], 0.25)
                if readable:
                    prompt += os.read(master, 4096)
            self.assertIn(b"YES", prompt)
            os.write(master, b"YES\n")
            out, _ = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 0)
            r=json.loads(out)
            self.assertEqual(r["status"], "simulation_match")
            self.assertEqual(r["dispatch_stage"], "fresh_gateway_readback_matches")
            self.assertTrue(r["gateway_fresh_readback_matches"])
            self.gateway.backend.set.assert_called_once()
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=5)
            os.close(master)
            if slave is not None:
                os.close(slave)

    def test_cancel_or_same_state_never_writes(self):
        self.assertEqual(self.execute(lambda _: "no")["status"], "cancelled")
        self.assertEqual(self.execute(lambda _: self.fail("unexpected prompt"), desired="off")["status"],
                         "already_in_requested_state")
        self.gateway.backend.set.assert_not_called()

    def test_state_changed_while_waiting_refuses(self):
        def changed(_):
            self.gateway.backend.states[self.device]["state"] = "on"
            return "YES"
        r=self.execute(changed)
        self.assertEqual(r["status"], "preflight_refused")
        self.assertTrue(r["owner_confirmation_received"])
        self.assertFalse(r["final_preflight_passed"])
        self.assertEqual(r["dispatch_stage"], "not_started")
        self.assertEqual(r["command_dispatch"], "not_attempted")
        self.gateway.backend.set.assert_not_called()

    def test_uncertain_write_never_repeated(self):
        self.gateway.backend.set.side_effect = OSError("private provider exception")
        r = self.execute(lambda _: "YES")
        self.assertEqual(r["status"], "dispatch_uncertain")
        self.assertEqual(r["command_dispatch"], "possibly_attempted")
        self.assertEqual(r["dispatch_stage"], "rpc_envelope_received")
        self.assertFalse(r["gateway_fresh_readback_matches"])
        self.gateway.backend.set.assert_called_once()
        self.assertNotIn("private provider exception", json.dumps(r))

    @staticmethod
    def is_write(data):
        if not data:
            return False
        obj=json.loads(data)
        params=obj.get("params", {})
        return obj.get("method")=="tools/call" and params.get("name")=="set_device"

    def test_exact_gateway_cooldown_receipt_for_power_and_all_numeric_operations(self):
        import time
        # The disposable gateway is first explicitly turned on. Refresh its
        # test-only clock stamp at confirmation so CI scheduling cannot spend
        # the short cooldown on initial read-only handshakes.
        for device in (self.device, "ordinary_fan"):
            link = pilot.PilotLink(self.url, self.control, demo=True)
            self.assertEqual(pilot.run_pilot(link, device, "on", apply=True, ask=lambda _: "YES",
                                            show=lambda _: None)["status"], "simulation_match")
        self.gateway.backend.set.reset_mock()
        for device, operation, target in (
            (self.device, "power", "off"), (self.device, "brightness", 60),
            (self.device, "color_temperature", 4500), ("ordinary_fan", "percentage", 50),
        ):
            with self.subTest(operation=operation):
                link = pilot.PilotLink(self.url, self.control, demo=True)
                before = self.gateway.backend.read(self.gateway.devices[device])
                previous_records = tuple(row for row in self.gateway.history if row["device_id"] == device and row["event"] == "control")
                stamps = []
                def confirm(_):
                    stamps.append(time.monotonic())
                    self.gateway.last_write[device] = stamps[0]
                    return "YES"
                if operation == "power":
                    r = pilot.run_pilot(link, device, target, apply=True, ask=confirm, show=lambda _: None)
                else:
                    r = pilot.run_setting_pilot(link, device, operation, target, apply=True,
                                                ask=confirm, show=lambda _: None)
                self.assertEqual(r["status"], "gateway_cooldown_refused")
                self.assertEqual(r["command_dispatch"], "rejected_before_dispatch")
                self.assertEqual(r["dispatch_stage"], "gateway_pre_dispatch_cooldown_rejected")
                self.assertTrue(r["owner_confirmation_received"])
                self.assertTrue(r["final_preflight_passed"])
                self.assertFalse(r["gateway_fresh_readback_matches"])
                self.assertFalse(r["physical_verification"])
                self.assertEqual(len(stamps), 1)
                self.assertEqual(self.gateway.last_write[device], stamps[0])
                self.assertEqual(tuple(row for row in self.gateway.history if row["device_id"] == device and row["event"] == "control"), previous_records)
                self.assertEqual(self.gateway.backend.read(self.gateway.devices[device]), before)
                self.assertNotIn(device, json.dumps(r))
        self.gateway.backend.set.assert_not_called()

    def test_legacy_generic_and_malformed_cooldown_errors_remain_uncertain(self):
        import time
        real_rpc = self.gateway.rpc
        for mutation in ("legacy", "wrong_type", "unknown_reason", "extra_field", "wrong_id", "error_result"):
            with self.subTest(mutation=mutation):
                def rpc(msg, role):
                    response = real_rpc(msg, role)
                    if msg.get("method") == "tools/call" and msg.get("params",{}).get("name") == "set_device":
                        self.assertTrue(response["result"]["isError"])
                        result = response["result"]
                        if mutation == "legacy":
                            result.pop("_meta")
                        elif mutation == "wrong_type":
                            result["_meta"][h.COOLDOWN_META_KEY]["schema_version"] = True
                        elif mutation == "unknown_reason":
                            result["_meta"][h.COOLDOWN_META_KEY]["reason"] = "provider_error"
                        elif mutation == "extra_field":
                            result["_meta"][h.COOLDOWN_META_KEY]["raw_private"] = "private"
                        elif mutation == "wrong_id":
                            response["id"] += 1
                        else:
                            response["error"] = {"code": -32000}
                    return response
                self.gateway.last_write.clear()
                def confirm(_):
                    self.gateway.last_write[self.device] = time.monotonic()
                    return "YES"
                with patch.object(self.gateway,"rpc",side_effect=rpc):
                    r = self.execute(confirm)
                self.assertEqual(r["status"], "dispatch_uncertain")
                self.assertEqual(r["command_dispatch"], "possibly_attempted")
                self.assertFalse(r["gateway_fresh_readback_matches"])
                self.assertNotIn("raw_private",json.dumps(r))
        self.gateway.backend.set.assert_not_called()

    def test_cooldown_metadata_never_for_read_only_invalid_or_batch_request(self):
        import time
        self.gateway.last_write[self.device] = time.monotonic()
        def rpc(name, arguments, role="control"):
            return self.gateway.rpc({"jsonrpc":"2.0", "id":42, "method":"tools/call",
                                     "params":{"name":name,"arguments":arguments}},role)["result"]
        action = {"device_id":self.device,"operation":"power","value":True}
        exact = rpc("set_device",action)
        self.assertTrue(exact["isError"])
        self.assertEqual(exact["_meta"],{
            "mhomebento/pre_dispatch_rejection":{"schema_version":1,"reason":"device_cooldown","before_dispatch":True}})
        for rejected in (rpc("set_device",action,"read"),
                         rpc("set_device",dict(action,value=1)),
                         rpc("preview_batch",{"actions":[action]})):
            self.assertTrue(rejected["isError"])
            self.assertNotIn("_meta",rejected)
        self.gateway.backend.set.assert_not_called()

    def test_preflight_read_or_capability_cannot_reuse_cooldown_evidence(self):
        import time
        # Capture a genuine local guard exception, then remove the simulated
        # timestamp. Inject both synthetic same-type errors and that earlier
        # real exception into each downstream preflight stage. Neither source
        # can establish that THIS gateway guard ran.
        self.gateway.last_write[self.device] = time.monotonic()
        with self.assertRaises(h._CooldownBeforeDispatch) as prior:
            self.gateway.preflight(self.gateway.devices[self.device],"power",True)
        self.gateway.last_write.clear()
        real_preflight = self.gateway.preflight
        for target, attr in ((self.gateway.backend,"read"),(self.gateway,"supported")):
            for exc in (h._CooldownBeforeDispatch(h.COOLDOWN_TEXT),prior.exception):
                with self.subTest(stage=attr,prior=exc is prior.exception):
                    def preflight(*args, **kwargs):
                        with patch.object(target,attr,side_effect=exc):
                            return real_preflight(*args,**kwargs)
                    with patch.object(self.gateway,"preflight",side_effect=preflight):
                        r = self.execute(lambda _: "YES")
                    self.assertEqual(r["status"], "dispatch_uncertain")
                    self.assertEqual(r["command_dispatch"], "possibly_attempted")
                    self.assertEqual(r["dispatch_stage"], "rpc_envelope_received")
                    self.assertTrue(r["final_preflight_passed"])
                    self.assertFalse(r["gateway_fresh_readback_matches"])
                    self.assertNotIn(self.device,self.gateway.last_write)
        self.gateway.backend.set.assert_not_called()

    def test_provider_matching_text_or_exception_type_cannot_forge_cooldown(self):
        for exc in (h.Rejected(h.COOLDOWN_TEXT), h._CooldownBeforeDispatch(h.COOLDOWN_TEXT),
                    h.Rejected(json.dumps({"_meta":{h.COOLDOWN_META_KEY:{
                        "schema_version":1,"reason":"device_cooldown","before_dispatch":True}}}))):
            self.gateway.last_write.clear()
            self.gateway.backend.set.reset_mock()
            self.gateway.backend.set.side_effect = exc
            r = self.execute(lambda _: "YES")
            self.assertEqual(r["status"], "dispatch_uncertain")
            self.assertEqual(r["command_dispatch"], "possibly_attempted")
            self.assertEqual(r["dispatch_stage"], "rpc_envelope_received")
            self.gateway.backend.set.assert_called_once()

    def test_before_transport_build_failure_is_proven_not_sent_both_pilots(self):
        from urllib import request
        original=request.Request
        attempts=[]
        def prepare(*args, **kw):
            if self.is_write(kw.get("data")):
                attempts.append(None)
                raise ValueError("private local serialization or request failure")
            return original(*args, **kw)
        with patch("mcp_client.request.Request", side_effect=prepare):
            r=self.execute(lambda _: "YES")
            self.set_demo_state(self.device, color_temp_kelvin=3000)
            s=self.execute_setting("color_temperature", 4500)
        self.assertEqual(len(attempts),2)
        for report in (r,s):
            self.assertEqual(report["status"],"dispatch_not_started")
            self.assertEqual(report["command_dispatch"],"not_attempted")
            self.assertEqual(report["dispatch_stage"],"request_preparing")
            self.assertTrue(report["owner_confirmation_received"])
            self.assertTrue(report["final_preflight_passed"])
            self.assertFalse(report["gateway_fresh_readback_matches"])
            self.assertNotIn("private local",json.dumps(report))
            self.assertNotIn(self.device,json.dumps(report))
        self.gateway.backend.set.assert_not_called()

    def test_after_transport_open_no_server_action_remains_uncertain(self):
        from urllib.error import URLError
        link=pilot.PilotLink(self.url,self.control,demo=True)
        orig=link.opener.open
        write_attempts=[]
        def fail(req,*args,**kw):
            if self.is_write(req.data):
                write_attempts.append(None)
                raise URLError("private connection failure")
            return orig(req,*args,**kw)
        with patch.object(link.opener,"open",side_effect=fail):
            r=self.execute(lambda _: "YES",link=link)
        self.assertEqual(r["status"], "dispatch_uncertain")
        self.assertEqual(r["dispatch_stage"], "transport_open_started")
        self.assertEqual(r["command_dispatch"], "possibly_attempted")
        self.assertTrue(r["final_preflight_passed"])
        self.assertEqual(len(write_attempts),1)
        self.gateway.backend.set.assert_not_called()
        self.assertNotIn("private connection",json.dumps(r))

    def test_response_body_loss_after_applied_demo_remains_uncertain_no_retry(self):
        from http.client import IncompleteRead
        link=pilot.PilotLink(self.url,self.control,demo=True)
        orig=link.opener.open
        calls=[]
        class ResponseLoss:
            status=200
            def __init__(self, headers):self.headers=headers
            def __enter__(self):return self
            def __exit__(self,*_):return False
            def read(self,*_):raise IncompleteRead(b"")
        def fail(req,*args,**kw):
            if self.is_write(req.data):
                calls.append(None)
                with orig(req,*args,**kw) as response:
                    return ResponseLoss(response.headers)
            return orig(req,*args,**kw)
        with patch.object(link.opener,"open",side_effect=fail):
            r=self.execute(lambda _: "YES",link=link)
        self.assertEqual(r["status"],"dispatch_uncertain")
        self.assertEqual(r["command_dispatch"],"possibly_attempted")
        self.assertEqual(r["dispatch_stage"],"http_response_started")
        self.assertEqual(len(calls),1)
        self.gateway.backend.set.assert_called_once()
        self.assertEqual(self.gateway.backend.states[self.device]["state"],"on")

    def test_http_error_response_is_not_non_execution_evidence(self):
        from urllib.error import HTTPError
        link=pilot.PilotLink(self.url,self.control,demo=True)
        orig=link.opener.open
        calls=[]
        def rejected(req,*args,**kw):
            if self.is_write(req.data):
                calls.append(None)
                raise HTTPError("http://127.0.0.1/mcp",403,"private context",{},None)
            return orig(req,*args,**kw)
        with patch.object(link.opener,"open",side_effect=rejected):
            r=self.execute(lambda _: "YES",link=link)
        self.assertEqual(r["status"],"dispatch_uncertain")
        self.assertEqual(r["command_dispatch"],"possibly_attempted")
        self.assertEqual(r["dispatch_stage"],"http_error_response_received")
        self.assertEqual(len(calls),1)
        self.gateway.backend.set.assert_not_called()
        self.assertNotIn("private context",json.dumps(r))

    def test_second_send_in_same_pilot_refused_without_erasing_phase(self):
        link=pilot.PilotLink(self.url,self.control,demo=True)
        call={"method":"tools/call","params":{"name":"set_device"}}
        link._request_progress(call,"request_preparing")
        link._request_progress(call,"transport_open_started")
        with self.assertRaises(LinkError):
            link._request_progress(call,"request_preparing")
        self.assertEqual(link._pilot_write_phase,"transport_open_started")
        self.gateway.backend.set.assert_not_called()

    def test_exact_receipt_then_fresh_readback_failure_not_claimed_success(self):
        link=pilot.PilotLink(self.url,self.control,demo=True)
        real=link.exact_snapshot
        invocations=[]
        def snapshot(device):
            invocations.append(None)
            if len(invocations)==3:
                raise LinkError("private readback failure")
            return real(device)
        with patch.object(link,"exact_snapshot",side_effect=snapshot):
            r=self.execute(lambda _: "YES",link=link)
        self.assertEqual(r["status"],"gateway_readback_unverified")
        self.assertEqual(r["command_dispatch"],"receipt_received")
        self.assertEqual(r["dispatch_stage"],"exact_receipt_received")
        self.assertTrue(r["gateway_command_readback_matches"])
        self.assertFalse(r["gateway_fresh_readback_matches"])
        self.gateway.backend.set.assert_called_once()
        self.assertNotIn("private readback",json.dumps(r))

    def test_second_independent_preview_resets_local_phase_no_replay(self):
        link=pilot.PilotLink(self.url,self.control,demo=True)
        self.assertEqual(self.execute(lambda _:"YES",link=link)["dispatch_stage"],"fresh_gateway_readback_matches")
        r=pilot.run_pilot(link,self.device,"off")
        self.assertEqual(r["status"],"preview_ready")
        self.assertEqual(r["dispatch_stage"],"not_started")
        self.assertEqual(r["command_dispatch"],"not_attempted")
        self.assertFalse(r["owner_confirmation_received"])
        self.gateway.backend.set.assert_called_once()

    def test_receipt_mismatch_never_repeated(self):
        self.gateway.backend.set.side_effect = lambda *_: None
        self.gateway.backend.set._mock_wraps = None
        r = self.execute(lambda _: "YES")
        self.assertEqual(r["status"], "gateway_readback_unverified")
        self.assertFalse(r["gateway_command_readback_matches"])
        self.gateway.backend.set.assert_called_once()

    def set_demo_state(self, device, **attrs):
        self.gateway.backend.states[device]["state"] = "on"
        self.gateway.backend.states[device]["attributes"].update(attrs)

    def execute_setting(self, operation, desired, answer=lambda _: "YES", device=None):
        link = pilot.PilotLink(self.url, self.control, demo=True)
        return pilot.run_setting_pilot(link, device or self.device, operation, desired,
                                       apply=True, ask=answer, show=lambda _: None)

    def test_real_cli_setting_preview_off_and_wrong_device_refused(self):
        self.assertEqual(json.loads(self.cli(operation="brightness", desired=60).stdout)["status"], "preflight_refused")
        self.assertEqual(self.execute(lambda _: "YES")["status"], "simulation_match")
        self.gateway.last_write.clear()
        self.gateway.backend.set.reset_mock()
        p = self.cli(operation="brightness", desired=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["before_gateway_value"], 40)
        self.assertEqual(r["requested_value"], 60)
        self.assertEqual(r["unit"], "%")
        self.assertEqual(r["status"], "preview_ready")
        self.assertEqual(r["command_dispatch"], "not_attempted")
        self.assertNotIn(self.device, p.stdout)
        self.assertNotIn(self.control.read_text().strip(), p.stdout)
        self.assertNotEqual(self.cli(operation="percentage", desired=30).returncode, 0)
        self.assertNotEqual(self.cli(operation="brightness", desired=101).returncode, 0)
        self.assertNotEqual(self.cli("--apply", operation="brightness", desired=60).returncode, 0)
        self.gateway.backend.set.assert_not_called()

    def test_brightness_percentage_and_kelvin_exact_setting_demo(self):
        for device in (self.device, "ordinary_fan"):
            link = pilot.PilotLink(self.url, self.control, demo=True)
            self.assertEqual(pilot.run_pilot(link, device, "on", apply=True, ask=lambda _: "YES", show=lambda _: None)["status"], "simulation_match")
        for device, op, desired, old, unit in [
            (self.device, "brightness", 60, 40, "%"),
            ("ordinary_fan", "percentage", 50, 25, "%"),
            (self.device, "color_temperature", 4500, 3000, "K"),
        ]:
            with self.subTest(op=op):
                # Test-only simulated clock cooldown, not used in product.
                self.gateway.last_write.clear()
                self.gateway.backend.set.reset_mock()
                r = self.execute_setting(op, desired, device=device)
                self.assertEqual(r["status"], "simulation_match")
                self.assertEqual(r["before_gateway_value"], old)
                self.assertEqual(r["after_gateway_value"], desired)
                self.assertEqual(r["unit"], unit)
                self.assertFalse(r["physical_numeric_verification"])
                self.gateway.backend.set.assert_called_once()

    def test_setting_state_drift_and_missing_numeric_refused(self):
        self.set_demo_state(self.device, brightness=102)
        def changed(_):
            self.gateway.backend.states[self.device]["state"] = "off"
            return "YES"
        self.assertEqual(self.execute_setting("brightness", 60, changed)["status"], "preflight_refused")
        self.set_demo_state(self.device, brightness=True)
        self.assertEqual(self.execute_setting("brightness", 60)["status"], "preflight_refused")
        self.set_demo_state("ordinary_fan", percentage="30")
        self.assertEqual(self.execute_setting("percentage", 60, device="ordinary_fan")["status"], "preflight_refused")
        self.gateway.backend.set.assert_not_called()

    def test_setting_cancel_same_target_and_drift(self):
        self.set_demo_state(self.device, brightness=102)
        self.assertEqual(self.execute_setting("brightness", 40)["status"], "already_in_requested_state")
        self.assertEqual(self.execute_setting("brightness", 60, lambda _: "no")["status"], "cancelled")
        def changed(_):
            self.set_demo_state(self.device, brightness=128)
            return "YES"
        self.assertEqual(self.execute_setting("brightness", 60, changed)["status"], "preflight_refused")
        self.gateway.backend.set.assert_not_called()

    def test_setting_uncertain_dispatch_no_retry(self):
        self.set_demo_state("ordinary_fan", percentage=25)
        self.gateway.backend.set.side_effect = OSError("private provider failure")
        r = self.execute_setting("percentage", 50, device="ordinary_fan")
        self.assertEqual(r["status"], "dispatch_uncertain")
        self.gateway.backend.set.assert_called_once()

    @unittest.skipIf(os.name == "nt", "POSIX PTY integration only")
    def test_actual_cli_setting_one_demo_action(self):
        for device,operation,old,target in ((self.device,"brightness",40,60),("ordinary_fan","percentage",25,50), (self.device,"color_temperature",3000,4500)):
            with self.subTest(operation=operation):
                self._actual_demo_setting(device,operation,old,target)

    @unittest.skipIf(os.name == "nt", "POSIX PTY integration only")
    def test_actual_cli_gateway_cooldown_refusal_exit_one(self):
        self._actual_demo_setting(self.device,"color_temperature",3000,4500,cooldown=True)

    def _actual_demo_setting(self,device,operation,old,target,*,cooldown=False):
        import pty
        import select
        import time
        link = pilot.PilotLink(self.url, self.control, demo=True)
        self.gateway.last_write.clear()
        self.assertIn(pilot.run_pilot(link, device, "on", apply=True, ask=lambda _: "YES", show=lambda _: None)["status"], ("simulation_match","already_in_requested_state"))
        self.gateway.last_write.clear()
        self.gateway.backend.set.reset_mock()
        preview=self.cli(operation=operation, desired=target, device=device)
        self.assertEqual(preview.returncode,0,preview.stderr)
        self.assertEqual(json.loads(preview.stdout)["before_gateway_value"],old)
        self.gateway.backend.set.assert_not_called()
        master, slave = pty.openpty()
        proc = None
        try:
            proc = subprocess.Popen([sys.executable, str(Path(pilot.__file__).resolve()), "--url", self.url,
                                     "--control-token-file", str(self.control), "--device", device,
                                     "--operation", operation, "--target", str(target), "--demo", "--apply"],
                                    stdin=slave, stderr=slave, stdout=subprocess.PIPE, env=dict(os.environ, PYTHONUTF8="1"))
            os.close(slave)
            slave = None
            prompt = b""
            until = time.monotonic()+20
            while b"YES" not in prompt and time.monotonic()<until:
                readable, _, _ = select.select([master], [], [], 0.25)
                if readable:
                    prompt += os.read(master, 4096)
            self.assertIn(b"YES", prompt)
            if cooldown:
                self.gateway.last_write[device] = time.monotonic()
            os.write(master, b"YES\n")
            out, _ = proc.communicate(timeout=20)
            self.assertEqual(proc.returncode, 1 if cooldown else 0)
            report = json.loads(out)
            if cooldown:
                self.assertEqual(report["status"], "gateway_cooldown_refused")
                self.assertEqual(report["command_dispatch"], "rejected_before_dispatch")
                self.assertEqual(report["dispatch_stage"], "gateway_pre_dispatch_cooldown_rejected")
                self.assertEqual(report["before_gateway_value"], old)
                self.assertFalse(report["gateway_fresh_readback_matches"])
                self.gateway.backend.set.assert_not_called()
                self.assertEqual(self.gateway.backend.states[device]["attributes"]["color_temp_kelvin"], old)
            else:
                self.assertEqual(report["status"], "simulation_match")
                self.assertEqual(report["after_gateway_value"], target)
                self.gateway.backend.set.assert_called_once()
            self.assertNotIn(device.encode(), out)
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=5)
            os.close(master)
            if slave is not None:
                os.close(slave)

    def test_wrong_backend_never_permits_cloud_or_implicit_demo(self):
        link = pilot.PilotLink(self.url, self.control, demo=False)
        with patch.object(pilot.ManualControlLink, "check_manual", return_value={
            "backend": "community_cloud", "scope": "xiaomi_home_only", "simulated": False
        }):
            with self.assertRaises(LinkError):
                link.check_manual()
        with self.assertRaises(LinkError):
            pilot.local_endpoint("https://example.com:443/mcp")
        with self.assertRaises(LinkError):
            pilot.local_endpoint("http://127.0.0.1:9271/mcp?secret=1")
        self.gateway.backend.set.assert_not_called()


class ObservationTests(unittest.TestCase):
    """Synthetic owner observations; not evidence of independently verified physics."""
    def link(self):
        link = MagicMock()
        link.demo = False
        link.backend = "ha"
        identity = ("lamp", "light", "ha", "secret name", "secret room")
        link.exact_snapshot.side_effect = [(identity, "off"), (identity, "off"), (identity, "on")]

        def control(device, op, val, confirm):
            self.assertEqual((device, op, val), ("lamp", "power", True))
            if not confirm("⚠️ secret room / secret name [lamp] · power = True"):
                return {"status": "cancelled"}
            return {"device_id": device, "status": "state_matches", "reported_state": {"state": "on"}}
        link.control_once.side_effect = control
        return link

    def test_matching_owner_observations_remain_self_reported(self):
        link = self.link()
        answers = iter(["off", "off", "YES", "on", "on"])
        r = pilot.run_pilot(link, "lamp", "on", apply=True, ask=lambda _: next(answers), show=lambda _: None)
        self.assertEqual(r["status"], "owner_observed_match")
        self.assertTrue(r["owner_observation_matches"])
        self.assertFalse(r["physical_verification"])
        self.assertNotIn("secret", json.dumps(r))
        self.assertNotIn("lamp", json.dumps(r))
        link.control_once.assert_called_once()

    def test_unknown_before_stops_without_dispatch(self):
        link = self.link()
        answers = iter(["unknown", "off"])
        r = pilot.run_pilot(link, "lamp", "on", apply=True, ask=lambda _: next(answers), show=lambda _: None)
        self.assertEqual(r["status"], "owner_baseline_unverified")
        link.control_once.assert_not_called()

    def test_mismatch_after_does_not_claim_success(self):
        link = self.link()
        answers = iter(["off", "off", "YES", "on", "unknown"])
        r = pilot.run_pilot(link, "lamp", "on", apply=True, ask=lambda _: next(answers), show=lambda _: None)
        self.assertEqual(r["status"], "owner_observation_unverified")
        self.assertFalse(r["owner_observation_matches"])
        link.control_once.assert_called_once()


class SettingObservationTests(unittest.TestCase):
    def link(self, *, returned=153, fresh=60):
        link = MagicMock()
        link.demo = False
        link.backend = "ha"
        identity = ("lamp", "light", "ha", "secret name", "secret room")
        bounds = (1, 100, 1)
        link.exact_setting_snapshot.side_effect = [(identity, 40, bounds), (identity, 40, bounds), (identity, fresh, bounds)]

        def control(device, op, val, confirm):
            self.assertEqual((device, op, val), ("lamp", "brightness", 60))
            if not confirm("⚠️ secret room / secret name [lamp] · brightness = 60"):
                return {"status": "cancelled"}
            return {"device_id": device, "status": "state_matches",
                    "reported_state": {"state": "on", "attributes": {"brightness": returned}}}
        link.control_once.side_effect = control
        return link

    def run_setting(self, link, answers):
        seq = iter(answers)
        return pilot.run_setting_pilot(link, "lamp", "brightness", 60, apply=True, ask=lambda _: next(seq), show=lambda _: None)

    def test_matching_app_and_power_never_verify_physical_magnitude(self):
        link = self.link()
        r = self.run_setting(link, ["on", "40", "YES", "on", "60"])
        self.assertEqual(r["status"], "owner_app_match_physical_value_unverified")
        self.assertTrue(r["owner_app_value_matches"])
        self.assertTrue(r["owner_power_observation_matches"])
        self.assertFalse(r["physical_verification"])
        self.assertFalse(r["owner_observation_matches"])
        self.assertFalse(r["physical_numeric_verification"])
        self.assertNotIn("lamp", json.dumps(r))
        self.assertNotIn("secret", json.dumps(r))

    def test_app_mismatch_or_non_on_baseline_stops(self):
        for answers in (["on", "40%"], ["unknown", "40"]):
            with self.subTest(answers=answers):
                link = self.link()
                r = self.run_setting(link, answers)
                self.assertEqual(r["status"], "owner_baseline_unverified")
                link.control_once.assert_not_called()

    def test_after_app_mismatch_and_gateway_mismatch_not_success(self):
        r = self.run_setting(self.link(), ["on", "40", "YES", "on", "59"])
        self.assertEqual(r["status"], "owner_observation_unverified")
        r = self.run_setting(self.link(returned=150), ["on", "40", "YES"])
        self.assertEqual(r["status"], "gateway_readback_unverified")
        r = self.run_setting(self.link(fresh=59), ["on", "40", "YES"])
        self.assertEqual(r["status"], "gateway_readback_unverified")

    def test_ha_fan_integer_lattice_and_metadata_conflicts(self):
        for attrs in ({"speed_count":4}, {"percentage_step":25.0}, {"speed_count":4,"percentage_step":25}):
            self.assertEqual(pilot.ha_fan_bounds({"attributes":attrs}, (1,100,1)), (25,100,25))
        self.assertEqual(pilot.ha_fan_bounds({"attributes":{"speed_count":4}}, (1,100,3)), (25,100,75))
        for attrs in ({}, {"speed_count":3}, {"percentage_step":33.33333}, {"speed_count":4,"percentage_step":20},
                      {"percentage_step":True}, {"percentage_step":"25"}, {"speed_count":0},
                      {"percentage_step":float("nan")}, {"percentage_step":float("inf")}):
            with self.subTest(attrs=attrs):
                with self.assertRaises(LinkError):
                    pilot.ha_fan_bounds({"attributes":attrs}, (1,100,1))

    def test_ha_fan_snapshot_intersects_cap_and_checks_current_and_desired(self):
        link = MagicMock()
        link.backend = "ha"
        row = {"id":"fan","kind":"fan","backend":"ha","name":"Private","room":"Private","allowed_ops":["percentage"]}
        report = {"device":row,"currently_verified_operations":{"percentage":{"type":"integer","unit":"%","minimum":1,"maximum":100}},
                  "read_status":"reported","physical_verification":False,"write_access":True}
        read = {"device":row,"state":"on","attributes":{"percentage":25,"speed_count":4,"percentage_step":25.0}}
        link.remote_tool.side_effect = [report,read]
        link.decode_tool.side_effect = lambda x:x
        ident, val, bounds = pilot.PilotLink.exact_setting_snapshot(link, "fan", "percentage", 75)
        self.assertEqual((ident[0],val,bounds), ("fan",25,(25,100,25)))
        for desired, attrs in [(60,read["attributes"]), (75,{"percentage":24,"speed_count":4}),
                               (75,{"percentage":25,"speed_count":3})]:
            link.remote_tool.side_effect = [report,dict(read,attributes=attrs)]
            with self.assertRaises(LinkError):
                pilot.PilotLink.exact_setting_snapshot(link, "fan", "percentage", desired)

    def test_numeric_types_units_range_and_color_mode_fail_closed(self):
        for cap in [{"type":"integer","minimum":1,"maximum":100,"unit":"K"},
                    {"type":"integer","minimum":True,"maximum":100,"unit":"%"},
                    {"type":"integer","minimum":1,"maximum":100,"unit":"%","step":0}]:
            with self.assertRaises(LinkError):
                pilot.setting_cap(cap, "brightness")
        self.assertFalse(pilot.in_cap(54, (25,100,25)))
        with self.assertRaises(LinkError):
            pilot.setting_value({"state":"on","attributes":{"color_temp_kelvin":3000,"color_mode":"rgb"}},
                                "color_temperature","ha")
        self.assertEqual(pilot.setting_value({"state":"on","attributes":{"color_temp_kelvin":3000,"color_mode":"color_temp"}},
                                "color_temperature","ha"), 3000)
        with self.assertRaises(LinkError):
            pilot.setting_value({"state":"on","attributes":{"percentage":30}}, "percentage","miot_lan")


if __name__ == "__main__":
    unittest.main()
