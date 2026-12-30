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

    def cli(self, *args, token=None, device=None, demo=True):
        cmd = [sys.executable, str(Path(pilot.__file__).resolve()), "--url", self.url,
               "--control-token-file", str(token or self.control), "--device", device or self.device,
               "--target", "on"]
        if demo:
            cmd.append("--demo")
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=30,
                              env=dict(os.environ, PYTHONUTF8="1"), input="YES\n")

    def execute(self, answer, *, link=None, desired="on"):
        link = link or pilot.PilotLink(self.url, self.control, demo=True)
        return pilot.run_pilot(link, self.device, desired, apply=True, ask=answer, show=lambda _: None)

    def test_actual_cli_preview_is_read_only_and_sanitized(self):
        p = self.cli()
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["status"], "preview_ready")
        self.assertEqual(r["before_gateway_state"], "off")
        self.assertEqual(r["command_dispatch"], "not_attempted")
        self.assertFalse(r["physical_verification"])
        self.assertNotIn(self.device, p.stdout)
        self.assertNotIn("客厅", p.stdout)
        self.assertNotIn(self.control.read_text().strip(), p.stdout)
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
            self.assertEqual(json.loads(out)["status"], "simulation_match")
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
        self.assertEqual(self.execute(changed)["status"], "preflight_refused")
        self.gateway.backend.set.assert_not_called()

    def test_uncertain_write_never_repeated(self):
        self.gateway.backend.set.side_effect = OSError("private provider exception")
        r = self.execute(lambda _: "YES")
        self.assertEqual(r["status"], "dispatch_uncertain")
        self.assertEqual(r["command_dispatch"], "possibly_attempted")
        self.gateway.backend.set.assert_called_once()
        self.assertNotIn("private provider exception", json.dumps(r))

    def test_receipt_mismatch_never_repeated(self):
        self.gateway.backend.set.side_effect = lambda *_: None
        self.gateway.backend.set._mock_wraps = None
        r = self.execute(lambda _: "YES")
        self.assertEqual(r["status"], "gateway_readback_unverified")
        self.assertFalse(r["gateway_command_readback_matches"])
        self.gateway.backend.set.assert_called_once()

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


if __name__ == "__main__":
    unittest.main()
