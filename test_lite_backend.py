"""Native plan and installer contract; no Docker, network, accounts or devices."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import lite_backend as lite
from private_files import verify_private

class LiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        # macOS tempfile may be under /var, a system symlink to /private/var.
        # Canonicalize the test parent we created, not untrusted production input.
        self.root=Path(self.tmp.name).resolve(strict=True)/"deployment"
    def ready(self):return lite.prepare(self.root,8127,True)
    def test_preview_is_nonmutating(self):
        self.assertTrue(lite.prepare(self.root,8127)["preview_only"])
        self.assertFalse(self.root.exists())
    def test_apply_private_and_loopback_no_auth(self):
        self.ready()
        for f in ("compose.yaml","deployment.json","gateway/config.json","gateway/read.token","gateway/control.token"):
            verify_private(self.root/f)
        cfg=json.loads((self.root/"gateway/config.json").read_text(encoding="utf-8"))
        text=(self.root/"compose.yaml").read_text(encoding="utf-8")
        self.assertEqual(cfg["ha_url"],"http://127.0.0.1:8127")
        self.assertFalse(cfg["allow_writes"])
        self.assertNotIn("privileged:",text);self.assertNotIn("network_mode:",text)
        self.assertIn("127.0.0.1:8127:8123",text)
        self.assertIn(lite.HA_IMAGE,text)
        self.assertFalse((self.root/"gateway/ha.token").exists())
        before=(self.root/"compose.yaml").read_bytes()
        with self.assertRaises(lite.LiteError):self.ready()
        self.assertEqual(before,(self.root/"compose.yaml").read_bytes())
    def test_bad_paths_and_port(self):
        with self.assertRaises(lite.LiteError):lite.prepare(Path("relative"),8127,True)
        with self.assertRaises(lite.LiteError):lite.prepare(self.root,80,True)
        self.assertFalse(self.root.exists())
    @unittest.skipIf(os.name=="nt","POSIX symlink fixture; Windows ACL/reparse guards tested separately")
    def test_symlink_parent_still_rejected(self):
        link=self.root.parent/"alias"
        actual=self.root.parent/"actual"
        actual.mkdir()
        link.symlink_to(actual,target_is_directory=True)
        with self.assertRaises(lite.LiteError):
            lite.prepare(link/"deployment",8127,True)
        self.assertFalse((actual/"deployment").exists())
    def test_plugin_preview_and_live_refusal(self):
        self.ready()
        with patch.object(lite,"run_git",side_effect=AssertionError("no clone")):
            self.assertTrue(lite.stage_plugin(self.root)["preview_only"])
        self.assertFalse((self.root/"config/custom_components").exists())
        (self.root/"config/.storage").mkdir()
        with self.assertRaises(lite.LiteError):lite.stage_plugin(self.root,True)
    def fake_git(self,*args,**kwargs):
        if args[0]=="clone":
            folder=Path(args[-1]);plugin=folder/"custom_components"/"xiaomi_home"
            plugin.mkdir(parents=True)
            (plugin/"manifest.json").write_text(json.dumps({"domain":"xiaomi_home","version":lite.PLUGIN_TAG}))
            (plugin/"__init__.py").write_text("# disposable fake fixture only")
            (folder/"LICENSE.md").write_text("fixture license")
            return ""
        return lite.PLUGIN_SHA
    def test_staging_checks_release_and_no_overwrite(self):
        self.ready()
        with patch.object(lite,"run_git",side_effect=self.fake_git):
            result=lite.stage_plugin(self.root,True)
            self.assertTrue(result["installed"])
            self.assertTrue((self.root/"config/custom_components/xiaomi_home/LICENSE.md").is_file())
            with self.assertRaises(lite.LiteError):lite.stage_plugin(self.root,True)
    def test_wrong_commit_refused(self):
        self.ready()
        def git(*args,**kw):
            result=self.fake_git(*args,**kw)
            return "0"*40 if args[0]!="clone" else result
        with patch.object(lite,"run_git",side_effect=git),self.assertRaises(lite.LiteError):
            lite.stage_plugin(self.root,True)
        self.assertFalse((self.root/"config/custom_components/xiaomi_home").exists())
    def test_binding_preview_no_read_or_tokens(self):
        self.ready()
        self.assertTrue(lite.bind_token(self.root)["preview_only"])
        self.assertFalse((self.root/"gateway/ha.token").exists())
        self.assertEqual(lite.status(self.root)["real_directory"],"not_verified")
    def test_token_requires_loaded_official_module(self):
        token="x"*50
        with patch.object(lite,"api",side_effect=[{"message":"API running."},{"components":["api"]}]),self.assertRaises(lite.LiteError):
            lite.check_token(8127,token)
        with patch.object(lite,"api",side_effect=[{"message":"API running."},{"components":["xiaomi_home"]},[{"entity_id":"light.test"}]]) as api:
            report=lite.check_token(8127,token)
            self.assertEqual(report["directory_reported_count"],1)
            self.assertFalse(report["oauth_or_physical_verification"])
            self.assertNotIn(token,json.dumps(report))
            self.assertTrue(all(c.args[0]=="http://127.0.0.1:8127" for c in api.call_args_list))
    def test_status_refuses_modified_gateway_origin(self):
        self.ready()
        p=self.root/"gateway/config.json"
        cfg=json.loads(p.read_text(encoding="utf-8"));cfg["ha_url"]="https://example.invalid"
        p.write_text(json.dumps(cfg),encoding="utf-8")
        lite.write_private_new(self.root/"gateway/ha.token","test"*20)
        with patch.object(lite,"api",side_effect=AssertionError("no request")),self.assertRaises(lite.LiteError):
            lite.status(self.root)
    def test_catalog_and_preview_only_enrollment(self):
        self.ready()
        row={"id":"light_test","entity_id":"light.test","ha_device_id":"a"*32,"kind":"light","room":"Study","name":"Test","allowed_ops":[]}
        class Backend:
            def discover(self):return [row]
        class Gateway:
            def __init__(self,*args):self.backend=Backend()
        cfg=json.loads((self.root/"gateway/config.json").read_text(encoding="utf-8"))
        with patch.object(lite,"bound_gateway",return_value=(Gateway(),cfg,{})),patch.object(lite,"Gateway",Gateway):
            out=lite.catalog(self.root)
            self.assertNotIn("ha_device_id",out["candidates"][0])
            report=lite.enroll(self.root,["light.test"],False)
        self.assertTrue(report["new_devices_read_only"])
        self.assertEqual(json.loads((self.root/"gateway/config.json").read_text(encoding="utf-8"))["devices"],[])
        preview=json.loads((self.root/"gateway/config-preview.json").read_text(encoding="utf-8"))
        self.assertEqual(preview["devices"][0]["allowed_ops"],[])
    def test_docker_remote_context_denied_without_probe(self):
        with patch.object(lite.shutil,"which",return_value="docker"),patch.dict(os.environ,{"DOCKER_HOST":"ssh://example.invalid"}),patch.object(lite.subprocess,"run",side_effect=AssertionError("no remote")):
            self.assertFalse(lite.docker_diag()["local_engine_verified"])

if __name__=="__main__":unittest.main()
