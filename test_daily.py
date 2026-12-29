"""v0.7 official directory status, device profiles, bounded room pages and private journal."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
import mhomebento as h

class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config";h.init(self.root)
        self.cfg=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.cfg["allow_writes"]=True
        self.g=h.Gateway(self.cfg,self.root)
        self.id="living_room_light"
    def history(self,id=None,limit=20):return self.g.tool("get_device_history",{"device_id":id or self.id,"limit":limit},"read")
    def test_demo_auth_no_fake_xiaomi_login(self):
        out=self.g.tool("get_connection_status",{},"read")
        self.assertTrue(out["mcp_authenticated"])
        self.assertEqual(out["directory_status"],"simulation")
        self.assertEqual(out["xiaomi_account_status"],"not_verified")
    def test_profile_is_simulation_and_does_not_grant_capability(self):
        r=self.g.tool("get_device_profile",{"device_id":self.id},"read")
        self.assertEqual(r["metadata_source"],"simulation")
        self.assertEqual(r["metadata"]["model"],"simulated_light")
        self.assertIn("power",r["detected_operations"])
        self.assertEqual(r["currently_verified_operations"],{})
    def test_room_overview_exact_and_paginated(self):
        self.g.backend.states["room_temperature"]["state"]="unknown"
        out=self.g.tool("get_room_overview",{"room":"客厅","limit":1},"read")
        self.assertEqual(out["enrolled_by_kind"],{"light":1,"sensor":1})
        self.assertEqual(out["next_offset"],1);self.assertEqual(out["page_status"]["reported"],1)
        next_page=self.g.tool("get_room_overview",{"room":"客厅","offset":1,"limit":1},"read")
        self.assertEqual(next_page["page_status"]["unknown"],1)
        with self.assertRaises(h.Rejected):self.g.tool("get_room_overview",{"room":"不匹配"},"read")
    def test_journal_is_opt_in_per_device_and_global(self):
        for global_enabled,device_enabled in ((False,True),(True,False)):
            c=copy.deepcopy(self.cfg);c["history_enabled"]=global_enabled;c["devices"][0]["record_history"]=device_enabled
            g=h.Gateway(c,self.root);g.tool("get_device_state",{"device_id":self.id},"read")
            self.assertFalse(g.tool("get_device_history",{"device_id":self.id},"read")["enabled"])
            self.assertEqual(len(g.history),0)
    def test_journal_bounded_and_limit_validated(self):
        c=copy.deepcopy(self.cfg);c["history_limit"]=16
        self.g=h.Gateway(c,self.root)
        for _ in range(30):self.g.tool("get_device_state",{"device_id":self.id},"read")
        result=self.history(limit=4)
        self.assertEqual(result["retained"],16);self.assertEqual(len(result["events"]),4)
        self.assertTrue(all(x["event"]=="observation" for x in result["events"]))
        for invalid in (0,51,True):
            with self.assertRaises(h.Rejected):self.history(limit=invalid)
        with self.assertRaises(h.Rejected):self.history("not_enrolled")
    def test_sensor_history_numeric_and_no_raw_personal_data(self):
        self.g.tool("get_device_state",{"device_id":"room_temperature"},"read")
        e=self.history("room_temperature")["events"][0]
        self.assertEqual(e["value"],24.1);self.assertEqual(e["unit"],"°C")
        self.g.backend.states["room_temperature"]["state"]="private-unstructured-value"
        self.g.tool("get_device_state",{"device_id":"room_temperature"},"read")
        self.assertNotIn("private-unstructured-value",json.dumps(self.history("room_temperature")))
    def test_control_history_reports_request_and_result_without_retry(self):
        self.g.tool("set_device",{"device_id":self.id,"operation":"power","value":True},"control")
        rows=self.history()["events"];control=[x for x in rows if x["event"]=="control"]
        self.assertEqual([x["status"] for x in control],["state_matches","requested"])
        self.assertEqual([x["value"] for x in control],[True,True])
        self.assertNotIn((self.root/"read.token").read_text().strip(),json.dumps(rows))
        self.g.last_write.clear();self.g.backend.set=MagicMock(side_effect=h.Rejected("uncertain"))
        with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":self.id,"operation":"power","value":False},"control")
        self.assertEqual(self.history()["events"][0]["status"],"uncertain")
        self.g.backend.set.assert_called_once()
    def test_no_records_on_read_only_write_attempt(self):
        with self.assertRaises(h.Rejected):self.g.tool("set_device",{"device_id":self.id,"operation":"power","value":True},"read")
        self.assertEqual(self.history()["retained"],0)
    def test_history_clears_on_restart(self):
        self.g.tool("get_device_state",{"device_id":self.id},"read")
        self.assertEqual(self.history()["retained"],1)
        self.g=h.Gateway(self.cfg,self.root)
        self.assertEqual(self.history()["retained"],0)
    def test_clean_attributes_reject_nested_and_nonfinite(self):
        attrs=h.clean_attrs({"brightness":10,"current_temperature":float("nan"),"preset_mode":{"unsafe":"private"},"private":1,"hvac_modes":["cool","off"],"filter_life_remaining":88})
        self.assertEqual(attrs,{"brightness":10,"hvac_modes":["cool","off"],"filter_life_remaining":88})
    def test_invalid_history_config_rejected(self):
        with self.assertRaises(h.Rejected):h.Gateway(dict(self.cfg,history_limit=100000),self.root)

if __name__=="__main__":unittest.main()
