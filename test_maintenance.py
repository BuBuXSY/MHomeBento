"""Offline lifecycle tests plus real disposable loopback recovery check."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import maintenance as m
from private_files import verify_private
import mhomebento
import lite_backend as lite

class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve(strict=True)
        self.root=self.base/"gateway"
        self.snap=self.base/"backup"
        self.rest=self.base/"recovered"

    def setup_gateway(self,mode="standalone"):
        with redirect_stdout(io.StringIO()):mhomebento.init(self.root,mode)
        return self.root

    def make_backup(self):
        self.setup_gateway()
        m.backup(self.root,self.snap,stopped=True,apply=True)

    def test_preview_no_stop_guard_and_restore_roundtrip(self):
        self.setup_gateway()
        token=(self.root/"read.token").read_bytes()
        original=(self.root/"config.json").read_bytes()
        r=m.backup(self.root,self.snap)
        self.assertTrue(r["preview_only"])
        self.assertFalse(self.snap.exists())
        self.assertNotIn(token.decode().strip(),json.dumps(r))
        with self.assertRaises(m.MaintenanceError):
            m.backup(self.root,self.snap,apply=True)
        self.assertFalse(self.snap.exists())
        r=m.backup(self.root,self.snap,stopped=True,apply=True)
        self.assertEqual(r["integrity"],"verified_sha256")
        self.assertFalse(r["service_stop_verified"])
        for d in (self.snap,self.snap/"data"):
            verify_private(d,directory=True)
        for f in (self.snap/"manifest.json",self.snap/"data/read.token",self.snap/"data/config.json"):
            verify_private(f)
        self.assertTrue(m.restore(self.snap,self.rest)["preview_only"])
        self.assertFalse(self.rest.exists())
        r=m.restore(self.snap,self.rest,apply=True)
        self.assertTrue(r["restored"])
        self.assertEqual((self.root/"config.json").read_bytes(),original)
        self.assertEqual((self.rest/"config.json").read_bytes(),original)
        self.assertEqual((self.rest/"read.token").read_bytes(),token)
        self.assertFalse((self.rest/"control.token").exists())
        self.assertTrue(m.check_config(self.rest)["configuration_verified"])
        with self.assertRaises(m.MaintenanceError):m.restore(self.snap,self.rest,apply=True)
        with self.assertRaises(m.MaintenanceError):m.backup(self.root,self.snap,stopped=True,apply=True)

    def test_tamper_fails_before_new_output(self):
        self.make_backup()
        p=self.snap/"data/read.token"
        p.write_bytes(b"x"*len(p.read_bytes()))
        with self.assertRaises(m.MaintenanceError):m.verify(self.snap)
        with self.assertRaises(m.MaintenanceError):m.restore(self.snap,self.rest,apply=True)
        self.assertFalse(self.rest.exists())

    def test_manifest_extra_path_and_partial_backup_rejected(self):
        self.make_backup()
        p=self.snap/"manifest.json"
        bad=json.loads(p.read_text(encoding="utf-8"))
        bad["files"]["../escape"]={"size":1,"sha256":"0"*64}
        p.write_text(json.dumps(bad),encoding="utf-8")
        with self.assertRaises(m.MaintenanceError):m.restore(self.snap,self.rest,apply=True)
        self.assertFalse(self.rest.exists())
        if os.name!="nt":
            bad_snap=self.base/"partial"
            with patch.object(m,"stream_digest",side_effect=m.MaintenanceError("fixture interrupted")):
                with self.assertRaises(m.MaintenanceError):m.backup(self.root,bad_snap,stopped=True,apply=True)
            self.assertFalse((bad_snap/"manifest.json").exists())
            with self.assertRaises(m.MaintenanceError):m.verify(bad_snap)

    def test_insufficient_disk_refused_before_creation(self):
        self.setup_gateway()
        with patch.object(m.shutil,"disk_usage",return_value=type("Usage",(),{"free":1})()):
            with self.assertRaises(m.MaintenanceError):
                m.backup(self.root,self.snap,stopped=True,apply=True)
        self.assertFalse(self.snap.exists())

    def test_handle_identity_matches_path_and_replacement_refused(self):
        # Real file identity regression: on NTFS path and fd stat have had
        # incompatible metadata; both now use native handle queries.
        self.setup_gateway()
        path=self.root/"read.token"
        expected=m.file_signature(path)
        f,actual=m.file_open(path,expected)
        with f:
            self.assertEqual(expected,actual)
            self.assertEqual(actual,m.fd_signature(f.fileno()))
            data=f.read()
            self.assertEqual(m.fd_signature(f.fileno()),expected)
        self.assertEqual(m.file_signature(path),expected)
        replacement=self.root/"replacement"
        replacement.write_bytes(data)
        previous=path.stat()
        os.utime(replacement,ns=(previous.st_atime_ns,previous.st_mtime_ns))
        replacement.replace(path)
        with self.assertRaises(m.MaintenanceError):m.file_open(path,expected)

    @unittest.skipUnless(os.name=="nt","Native Win32 HANDLE regression")
    def test_windows_file_identity_does_not_compare_crt_fstat(self):
        self.setup_gateway()
        path=self.root/"read.token"
        expected=m.file_signature(path)
        self.assertEqual(len(expected[1]),16) # full FILE_ID_INFO
        with patch.object(m.os,"fstat",side_effect=AssertionError("CRT fstat must not supply Windows identity")):
            f,actual=m.file_open(path,expected)
            with f:
                self.assertEqual(actual,m.fd_signature(f.fileno()))
                f.read()
                self.assertEqual(actual,m.fd_signature(f.fileno()))
        self.assertEqual(m.file_signature(path),expected)

    def test_external_token_path_denied(self):
        self.setup_gateway()
        p=self.root/"config.json"
        cfg=json.loads(p.read_text(encoding="utf-8"));cfg["read_token_file"]="../other.token"
        p.write_text(json.dumps(cfg),encoding="utf-8")
        with self.assertRaises(m.MaintenanceError):m.backup(self.root,self.snap,stopped=True,apply=True)
        self.assertFalse(self.snap.exists())

    def test_symlinks_and_hardlinks_refused(self):
        self.setup_gateway()
        with self.assertRaises(m.MaintenanceError):m.backup(self.root,self.root/"nested")
        # Hardlink cannot silently capture a file outside the owner-selected directory.
        external=self.base/"external";external.write_text("fixture")
        try:os.link(external,self.root/"hardlink")
        except OSError:self.skipTest("Fixture file system cannot create a hard link")
        with self.assertRaises(m.MaintenanceError):m.backup(self.root,self.snap)
        (self.root/"hardlink").unlink()
        if os.name!="nt":
            (self.root/"alias").symlink_to(external)
            with self.assertRaises(m.MaintenanceError):m.backup(self.root,self.snap)
        self.assertFalse(self.snap.exists())

    def test_nonportable_relative_paths(self):
        for name in ("../file","/abs","a//x","a\\x","C:folder","abc:stream","NUL.txt","foo. ","a/./b",""):
            with self.subTest(name=name),self.assertRaises(m.MaintenanceError):m.safe_rel(name)

    def test_native_upgrade_plan_static_version_no_exec(self):
        self.make_backup()
        candidate=self.base/"candidate";candidate.mkdir()
        (candidate/"mhomebento.py").write_text('VERSION="9.1.0"\nraise RuntimeError("do not execute")\n',encoding="utf-8")
        report=m.upgrade_plan("native","9.0.0","9.1.0",self.snap,candidate=candidate)
        self.assertTrue(report["plan_only"])
        self.assertFalse(report["release_provenance_or_compatibility_verified"])
        with self.assertRaises(m.MaintenanceError):
            m.upgrade_plan("native","9.0.0","9.2.0",self.snap,candidate=candidate)
        old="ghcr.io/example/app:9.0.0@sha256:"+"1"*64
        new="ghcr.io/example/app:9.1.0@sha256:"+"2"*64
        self.assertTrue(m.upgrade_plan("container","9.0.0","9.1.0",self.snap,current_image=old,target_image=new)["no_image_download_or_start"])
        with self.assertRaises(m.MaintenanceError):
            m.upgrade_plan("container","9.0.0","9.1.0",self.snap,current_image=old,target_image="app:latest")

    def test_ha_lite_preview_scope_stopped_and_version_pin(self):
        lite.prepare(self.root,8127,True)
        with self.assertRaises(m.MaintenanceError):
            m.backup(self.root,self.snap,"ha-lite",apply=True)
        # Native windows test keeps expensive ACL traversal to preview, full HA tested on Linux in fixtures.
        self.assertTrue(m.backup(self.root,self.snap,"ha-lite")["preview_only"])
        self.assertEqual(m.check_config(self.root/"gateway")["status"],"pending_local_HA_token")
        if os.name=="nt":return
        (self.root/"config"/"home-assistant_v2.db").write_bytes(b"stopped disposable database fixture")
        self.assertTrue(m.backup(self.root,self.snap,"ha-lite",stopped=True,apply=True)["snapshot_complete"])
        dest=m.restore(self.snap,self.rest,apply=True)
        self.assertTrue(dest["restored"])
        self.assertEqual((self.rest/"config"/"home-assistant_v2.db").read_bytes(),b"stopped disposable database fixture")
        target="ghcr.io/home-assistant/home-assistant:2027.1.0@sha256:"+"2"*64
        self.assertTrue(m.upgrade_plan("ha-lite","2026.12.4","2027.1.0",self.snap,current_image=lite.HA_IMAGE,target_image=target)["plan_only"])
        with self.assertRaises(m.MaintenanceError):
            m.upgrade_plan("ha-lite","2026.12.4","2027.1.0",self.snap,current_image=lite.HA_IMAGE,target_image="ghcr.io/example/ha:2027.1.0@sha256:"+"2"*64)

    def test_live_recovery_loopback_disposable(self):
        self.setup_gateway()
        if os.name=="nt":
            # Native ACL tests and POSIX live transport integration cover separate behaviors.
            with patch.object(m,"ReadLink") as reader:
                reader.return_value.check.return_value={"gateway":{"backend":"standalone","version":m.VERSION}}
                self.assertEqual(m.check_live(self.root,9271,m.VERSION)["status"],"loopback_mcp_read_only_verified")
            return
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        cfg_path=self.root/"config.json"
        cfg=json.loads(cfg_path.read_text());cfg["allowed_hosts"]=[f"127.0.0.1:{port}"]
        cfg_path.write_text(json.dumps(cfg),encoding="utf-8")
        def boot_and_check(root):
            server=subprocess.Popen([sys.executable,str(Path(__file__).with_name("mhomebento.py")),"serve","--config",str(root/"config.json"),"--port",str(port)],
                                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                result=None
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and server.poll() is None:
                    try:result=m.check_live(root,port,m.VERSION);break
                    except m.LinkError:time.sleep(0.1)
                self.assertIsNotNone(result)
                self.assertTrue(result["status"].startswith("loopback_mcp"))
                self.assertFalse(result["physical_appliance_verification"])
                with self.assertRaises(m.MaintenanceError):m.check_live(root,port,"9.9.9")
            finally:
                server.terminate();server.wait(timeout=5)
        boot_and_check(self.root)
        # Simulate clean offline recovery; real process stopped before snapshot.
        m.backup(self.root,self.snap,stopped=True,apply=True)
        m.restore(self.snap,self.rest,apply=True)
        boot_and_check(self.rest)

if __name__=="__main__":unittest.main()
