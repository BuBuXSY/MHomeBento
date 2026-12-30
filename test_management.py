"""v0.4 owner-only previews, bounded diagnostics, and real CLI entry points."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock
import mhomebento as h

class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config"
        h.init(self.root)
        self.path=self.root/"config.json"
        self.c=json.loads(self.path.read_text(encoding="utf-8"))
        self.d="living_room_light"
        self.g=h.Gateway(self.c,self.root)
    def cli(self,*args):
        return subprocess.run([sys.executable,str(Path(h.__file__).resolve()),*args],capture_output=True,text=True)
    def test_gateway_info_without_device_reads(self):
        self.g.backend.read=MagicMock(side_effect=AssertionError("no read permitted"))
        out=self.g.tool("get_gateway_info",{},"read")
        self.assertEqual(out["devices"],2)
        self.assertEqual(out["version"],h.VERSION)
        self.assertEqual(out["mode"],"read_only")
        self.assertNotIn("token",json.dumps(out))
        with self.assertRaises(h.Rejected):self.g.tool("get_gateway_info",{"raw":True},"read")
        self.g.backend.read.assert_not_called()
    def test_snapshot_filters_and_page_only_status(self):
        self.g.backend.states["room_temperature"]["state"]="unavailable"
        light=self.g.tool("get_home_snapshot",{"kind":"light"},"read")
        self.assertEqual(light["total"],1)
        self.assertEqual(light["page_status"],{"reported":1,"unavailable":0,"unknown":0})
        sensor=self.g.tool("get_home_snapshot",{"kind":"sensor","room":"客厅"},"read")
        self.assertEqual(sensor["page_status"],{"reported":0,"unavailable":1,"unknown":0})
        self.assertEqual(self.g.tool("get_home_snapshot",{"offset":100,"limit":1},"read")["page_status"],{"reported":0,"unavailable":0,"unknown":0})
        for bad in ([], "lock", 5):
            with self.assertRaises(h.Rejected):self.g.tool("get_home_snapshot",{"kind":bad},"read")
    def test_unknown_states_are_not_reported(self):
        self.assertEqual(h.page_status([{},{"state":None},{"state":"unknown"},{"state":"offline"},{"state":"on"}]),{"reported":1,"unavailable":1,"unknown":3})
    def test_owner_modifies_preview_only(self):
        old=copy.deepcopy(self.c)
        out=h.device_preview(self.c,self.d,name="书桌灯",room="书房",revoke=["brightness"])
        self.assertEqual(self.c,old)
        self.assertEqual(out["devices"][0]["id"],self.d)
        self.assertEqual(out["devices"][0]["name"],"书桌灯")
        self.assertEqual(out["devices"][0]["room"],"书房")
        self.assertEqual(out["devices"][0]["allowed_ops"],["power"])
        self.assertEqual(out["devices"][1],old["devices"][1])
        self.assertEqual(out["allow_writes"],old["allow_writes"])
    def test_preview_remove(self):
        out=h.device_preview(self.c,self.d,remove=True)
        self.assertEqual(len(out["devices"]),1)
        self.assertEqual(len(self.c["devices"]),2)
    def test_reject_permission_expansion_and_invalid_inputs(self):
        for kw in ({},{"revoke":["vacuum_start"]},{"name":"  "},{"room":"\nbad"},{"remove":True,"name":"bad"}):
            with self.subTest(kw=kw),self.assertRaises(h.Rejected):h.device_preview(self.c,self.d,**kw)
        with self.assertRaises(h.Rejected):h.device_preview(self.c,"not_enrolled",remove=True)
    def test_scene_references_prevent_removal_and_revocation(self):
        self.c["scenes"]=[{"id":"night","name":"夜间","actions":[{"device_id":self.d,"operation":"power","value":False}]}]
        for kw in ({"remove":True},{"revoke":["power"]}):
            with self.assertRaises(h.Rejected):h.device_preview(self.c,self.d,**kw)
        self.assertEqual(h.device_preview(self.c,self.d,name="新名字")["scenes"],self.c["scenes"])
    def test_cli_preview_refuses_overwrite_and_preserves_bytes(self):
        saved=self.path.read_bytes()
        out=self.root/"proposed.json"
        args=("device-preview","--config",str(self.path),"--device",self.d,"--room","书房","--revoke","brightness","--output",str(out))
        r=self.cli(*args)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertTrue(json.loads(r.stdout)["preview_only"])
        if os.name=='nt':h.verify_private(out)
        else:self.assertEqual(out.stat().st_mode&0o777,0o600)
        self.assertEqual(self.path.read_bytes(),saved)
        self.assertNotEqual(self.cli(*args).returncode,0)
        self.assertEqual(self.cli("check","--config",str(out)).returncode,0)
    def test_refuses_symlink_preview(self):
        out=self.root/"link.json"
        try:out.symlink_to(self.root/"missing.json")
        except OSError:self.skipTest("Symlink privilege unavailable")
        with self.assertRaises(h.Rejected):h.new_preview_file(self.path,out,self.c)
    def test_cli_probe_read_only_bounded(self):
        r=self.cli("probe","--config",str(self.path),"--kind","light","--limit","1")
        self.assertEqual(r.returncode,0,r.stderr)
        data=json.loads(r.stdout)
        self.assertEqual(data["matching_total"],1)
        self.assertEqual(data["page_status"]["reported"],1)
        self.assertEqual(data["results"][0]["id"],self.d)
        self.assertIn("brightness",data["results"][0]["detected_control_capabilities"])
        self.assertNotIn((self.root/"read.token").read_text().strip(),r.stdout)
        self.assertNotEqual(self.cli("probe","--config",str(self.path),"--limit","11").returncode,0)
    def test_probe_no_writes_even_with_control_enabled(self):
        self.c["allow_writes"]=True
        g=h.Gateway(self.c,self.root)
        g.backend.set=MagicMock()
        result=h.probe_devices(g,limit=1)
        self.assertEqual(result["gateway"]["mode"],"read_only")
        self.assertEqual(result["next_offset"],1)
        g.backend.set.assert_not_called()
    def test_version_cli(self):
        self.assertEqual(self.cli("version").stdout.strip(),h.VERSION)

if __name__=="__main__":unittest.main()
