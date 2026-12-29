"""Container deployment and actual local HTTP contract, without a Docker daemon."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib import error, request

import container_backend as c
import container_runtime as runtime
from lite_backend import LiteError
from mhomebento import Rejected
from private_files import PrivateFileError, verify_private


POSIX_OWNER = os.name == "posix" and hasattr(os, "getuid") and os.getuid() > 0 and os.getgid() > 0


@unittest.skipUnless(POSIX_OWNER, "Container bind configuration needs ordinary POSIX owner")
class ContainerTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve(strict=True) / "deployment"

    def prepare(self, mode="standalone", **kwargs):
        return c.prepare(self.root, mode=mode, port=19271, image="mhomebento:0.10.0-test", apply=True, **kwargs)

    def mutate(self, **fields):
        f = self.root / "config" / "config.json"
        cfg = json.loads(f.read_text(encoding="utf-8"))
        cfg.update(fields)
        f.write_text(json.dumps(cfg), encoding="utf-8")

    def test_preview_performs_no_write_or_engine_call(self):
        with patch("subprocess.run", side_effect=AssertionError("no command")):
            result = c.prepare(self.root)
        self.assertTrue(result["preview_only"])
        self.assertFalse(result["starts_daemon"])
        self.assertFalse(self.root.exists())

    def test_generated_deployment_is_private_nonroot_loopback(self):
        self.prepare()
        for path in (self.root, self.root / "config"):
            verify_private(path, directory=True)
        for path in ("compose.yaml", "deployment.json", "config/config.json", "config/read.token"):
            verify_private(self.root / path)
        self.assertFalse((self.root / "config/control.token").exists())
        compose = (self.root / "compose.yaml").read_text()
        self.assertIn('127.0.0.1:19271:9271', compose)
        self.assertIn(f'user: "{os.getuid()}:{os.getgid()}"', compose)
        self.assertIn("read_only: true", compose)
        self.assertIn("cap_drop:", compose)
        self.assertIn("create_host_path: false", compose)
        self.assertNotIn("privileged", compose)
        self.assertNotIn("docker.sock", compose)
        self.assertEqual(c.status(self.root)["config_status"], "validated_locally")

    def test_no_overwrite_and_symlink_parent(self):
        self.prepare()
        before = (self.root / "config/read.token").read_bytes()
        with self.assertRaises(LiteError):
            self.prepare()
        self.assertEqual(before, (self.root / "config/read.token").read_bytes())
        link = self.root.parent / "linked"
        link.symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(LiteError):
            c.prepare(link / "another", apply=True)

    def test_reject_image_and_port_injection(self):
        for image in ("mhomebento:latest", "other/image:1.0.0", "mhomebento:1.0.0\nprivileged: true"):
            with self.subTest(image=image), self.assertRaises(runtime.ContainerError):
                c.prepare(self.root, image=image)
        for port in (True, 80, 65536):
            with self.subTest(port=port), self.assertRaises(runtime.ContainerError):
                c.prepare(self.root, port=port)
        self.assertFalse(self.root.exists())

    def test_container_ha_needs_exact_trusted_https_not_loopback(self):
        for url in ("http://localhost:8123", "http://ha.example:8123", "https://localhost:443",
                    "https://127.0.0.2:443", "https://[::ffff:127.0.0.1]", "https://user:secret@ha.example",
                    "https://ha.example/api", "https://ha.example?foo=bar", "https://ha.example#token"):
            with self.subTest(url=url), self.assertRaises(runtime.ContainerError):
                c.prepare(self.root, mode="ha", ha_url=url)
        self.assertFalse(self.root.exists())

    def test_ha_prepare_is_pending_and_read_only(self):
        self.prepare("ha", ha_url="https://ha.example:8443")
        self.assertFalse((self.root / "config/ha.token").exists())
        self.assertEqual(c.status(self.root)["config_status"], "awaiting_ha_token")
        with self.assertRaises(OSError):
            runtime.read_config(self.root / "config")
        self.assertEqual(runtime.read_config(self.root / "config", False)["devices"], [])
        with patch.object(c, "api", side_effect=AssertionError("unexpected network")):
            self.assertTrue(c.bind_ha_token(self.root)["preview_only"])
        self.assertFalse((self.root / "config/ha.token").exists())

    def test_bind_ha_requires_auth_and_official_integration(self):
        self.prepare("ha", ha_url="https://ha.example:8443")
        fixture = "Z" * 50
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(sys.stdout, "isatty", return_value=True):
            with patch.object(c, "api", side_effect=[{"message": "API running."}, {"components": ["api"]}]):
                with self.assertRaises(runtime.ContainerError):
                    c.bind_ha_token(self.root, True, reader=lambda _: fixture)
            self.assertFalse((self.root / "config/ha.token").exists())
            with patch.object(c, "api", side_effect=[{"message": "API running."},
                    {"components": ["xiaomi_home"]}, [{"entity_id": "light.example"}]]) as api:
                report = c.bind_ha_token(self.root, True, reader=lambda _: fixture)
                self.assertTrue(report["writes_token"])
                self.assertEqual(report["directory_reported_count"], 1)
                self.assertFalse(report["container_route_verified"])
                self.assertNotIn(fixture, json.dumps(report))
                self.assertTrue(all(call.args[0] == "https://ha.example:8443" for call in api.call_args_list))
        verify_private(self.root / "config/ha.token")
        self.assertEqual(c.status(self.root)["config_status"], "validated_locally")

    def test_ha_origin_change_detected_before_binding(self):
        self.prepare("ha", ha_url="https://ha.example:8443")
        self.mutate(ha_url="https://evil.invalid")
        with patch.object(c, "api", side_effect=AssertionError("unexpected network")), self.assertRaises(runtime.ContainerError):
            c.bind_ha_token(self.root)
        self.assertFalse((self.root / "config/ha.token").exists())

    def test_existing_tampered_compose_refused(self):
        self.prepare()
        f = self.root / "compose.yaml"
        f.write_text(f.read_text().replace("127.0.0.1", "0.0.0.0"))
        with self.assertRaises(runtime.ContainerError):
            c.status(self.root)

    def test_upgrade_preview_retains_old_metadata_compose_and_token(self):
        self.prepare()
        files = ["compose.yaml", "deployment.json", "config/config.json", "config/read.token"]
        before = {name: (self.root / name).read_bytes() for name in files}
        self.assertTrue(c.upgrade_preview(self.root, "mhomebento:0.11.0")["preview_only"])
        self.assertFalse((self.root / "compose-next.yaml").exists())
        result = c.upgrade_preview(self.root, "mhomebento:0.11.0", apply=True)
        self.assertFalse(result["service_changed"])
        for name in files:
            self.assertEqual(before[name], (self.root / name).read_bytes())
        self.assertIn("mhomebento:0.11.0", (self.root / "compose-next.yaml").read_text())
        next_meta = json.loads((self.root / "deployment-next.json").read_text())
        old_meta = json.loads((self.root / "deployment.json").read_text())
        self.assertEqual(dict(next_meta, image=old_meta["image"]), old_meta)
        with self.assertRaises(runtime.ContainerError):
            c.upgrade_preview(self.root, "mhomebento:0.12.0", True)

    def test_reject_external_tokens_and_broad_hosts(self):
        self.prepare()
        self.mutate(read_token_file="../read.token")
        with self.assertRaises(runtime.ContainerError):
            runtime.read_config(self.root / "config")
        self.mutate(read_token_file="read.token", allowed_hosts=["*", "127.0.0.1:9271"])
        with self.assertRaises(runtime.ContainerError):
            runtime.read_config(self.root / "config")

    def test_reject_broad_token_permissions(self):
        self.prepare()
        (self.root / "config/read.token").chmod(0o644)
        with self.assertRaises(Rejected) as e:
            runtime.read_config(self.root / "config")
        self.assertIn("Private path", str(e.exception))

    def test_http_access_auth_hosts_origins_and_health(self):
        self.prepare()
        config_dir = self.root / "config"
        server = runtime.build_server(config_dir)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.shutdown)
        port = server.server_port
        # Explicit health Host is fixed to the container's internal loopback;
        # user traffic Host is the published external port.
        self.assertTrue(runtime.health_check(config_dir, port))
        token = (config_dir / "read.token").read_text().strip()
        url = f"http://127.0.0.1:{port}/mcp"
        def rpc(headers, method="ping", params=None):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
            hdr = {"Content-Type": "application/json", "Host": "127.0.0.1:19271", **headers}
            op = request.build_opener(request.ProxyHandler({}))
            with op.open(request.Request(url, data=body, headers=hdr), timeout=4) as response:
                return json.loads(response.read())
        for headers, code in (({}, 401), ({"Authorization": "Bearer wrong"}, 401),
                              ({"Host": "evil.invalid", "Authorization": "Bearer " + token}, 403),
                              ({"Origin": "https://evil.invalid", "Authorization": "Bearer " + token}, 403)):
            with self.subTest(code=code), self.assertRaises(error.HTTPError) as ex:
                rpc(headers)
            self.assertEqual(ex.exception.code, code)
        auth = {"Authorization": "Bearer " + token}
        tools = rpc(auth, "tools/list")["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"get_gateway_info", "get_connection_status"})
        rejected = rpc(auth, "tools/call", {"name": "set_device", "arguments": {}})
        self.assertTrue(rejected["result"]["isError"])

    def test_cli_preview_json_and_apply(self):
        cmd = [sys.executable, str(Path(c.__file__).resolve()), "prepare", "--dir", str(self.root)]
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertTrue(json.loads(result.stdout)["preview_only"])
        self.assertFalse(self.root.exists())
        result = subprocess.run(cmd + ["--apply"], capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertFalse(json.loads(result.stdout)["preview_only"])
        token = (self.root / "config/read.token").read_text().strip()
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_runtime_rejects_root_entrypoint(self):
        with patch.object(runtime.os, "getuid", return_value=0), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(runtime.main(["serve"]), 1)


if __name__ == "__main__":
    unittest.main()
