import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock
from private_files import private_directory,write_private_new,verify_private
import native_grant as n
from mhomebento import Rejected
class NativeGrantTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name).resolve();self.cfgdir=root/"config";private_directory(self.cfgdir)
        self.path=self.cfgdir/"config.json";self.out=self.cfgdir/"grant-preview.json"
        self.cfg={"backend":"miot_lan","experimental_mi_home":True,"allow_writes":False,"devices":[{"id":"lamp","kind":"light","allowed_ops":[]}],"scenes":[]}
        write_private_new(self.path,json.dumps(self.cfg))
    def test_preview_does_not_read_device(self):
        with patch.object(n,"Gateway",side_effect=AssertionError("no gateway")):
            self.assertTrue(n.plan(self.path,self.out,"lamp",["power"])["preview_only"])
        self.assertFalse(self.out.exists())
    def test_confirmed_read_only_probe_creates_new_grant(self):
        old=self.path.read_bytes()
        with patch.object(n,"Gateway") as cls:
            g=cls.return_value;g.devices={"lamp":self.cfg["devices"][0]};g.read_device.return_value={"state":"off"}
            g.supported.return_value={"power":{"type":"boolean"}}
            result=n.plan(self.path,self.out,"lamp",["power"],True,True)
            g.backend.set.assert_not_called()
        self.assertTrue(result["readback_verified"]);self.assertFalse(result["physical_control_sent"])
        cfg=json.loads(self.out.read_text(encoding="utf-8"))
        self.assertTrue(cfg["allow_writes"]);self.assertEqual(cfg["devices"][0]["allowed_ops"],["power"])
        verify_private(self.cfgdir/"control-native.token"); self.assertEqual(old,self.path.read_bytes())
    def test_no_confirm_no_apply(self):
        with self.assertRaises(Rejected):n.plan(self.path,self.out,"lamp",["power"],False,True)
        self.assertFalse(self.out.exists())
    def test_unknown_operation_rejected(self):
        with self.assertRaises(Rejected):n.plan(self.path,self.out,"lamp",["vacuum_start"],True,True)
    def test_preexisting_dormant_ops_refused(self):
        self.cfg["devices"].append({"id":"other","kind":"light","allowed_ops":["power"]})
        self.path.write_text(json.dumps(self.cfg),encoding="utf-8")
        with self.assertRaises(Rejected):n.plan(self.path,self.out,"lamp",["power"],True,True)
        self.assertFalse(self.out.exists())
if __name__=="__main__":unittest.main()
