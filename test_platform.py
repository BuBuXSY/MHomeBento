"""Native platform credential and installation entry-point smoke tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import private_files as pf
import mhomebento as h

class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)/"private-config"
        h.init(self.root)
    def test_init_secure_files_and_read(self):
        for file in ("read.token","control.token","config.json"):pf.verify_private(self.root/file)
        cfg=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.assertEqual(h.Gateway(cfg,self.root).tool("get_gateway_info",{},"read")["mode"],"read_only")
    def test_refuses_overwrite(self):
        p=self.root/"read.token";before=p.read_bytes()
        with self.assertRaises(OSError):h.write_new(p,"not-a-secret")
        self.assertEqual(p.read_bytes(),before)
    @unittest.skipUnless(os.name=="nt","Windows DACL test")
    def test_windows_rejects_broad_file_acl(self):
        path=self.root/"fake-test.token"
        pf.write_private_new(path,"test-only-not-secret")
        icacls=Path(os.environ["SystemRoot"])/"System32"/"icacls.exe"
        r=subprocess.run([str(icacls),str(path),"/grant","*S-1-1-0:(R)"],capture_output=True)
        self.assertEqual(r.returncode,0)
        with self.assertRaises(pf.PrivateFileError):pf.verify_private(path)
    @unittest.skipIf(os.name=="nt","POSIX mode test")
    def test_posix_rejects_broad_file_mode(self):
        p=self.root/"fake-test.token";pf.write_private_new(p,"test-only-not-secret");p.chmod(0o644)
        with self.assertRaises(pf.PrivateFileError):pf.verify_private(p)

if __name__=="__main__":unittest.main()
