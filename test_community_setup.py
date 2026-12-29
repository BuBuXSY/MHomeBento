import json
import os
from pathlib import Path
import tempfile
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
    def test_invalid_home(self):
        with self.assertRaises(BridgeError):c.prepare(self.dest,self.exe,self.state,"not/home")
        self.assertFalse(self.dest.exists())
if __name__=="__main__":unittest.main()
