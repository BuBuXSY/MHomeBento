import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock
import mhomebento as h
import mhome as terminal
import community_backend as c
import status_watch as watch
from private_files import private_directory,write_private_new

class IndependentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()/"config";private_directory(self.root)
        write_private_new(self.root/"read.token","r"*40)
        write_private_new(self.root/"control.token","c"*40)
        self.row={"id":"community_lamp","community_did":"lamp1","model":"yeelink.light.lamp4",
                  "category":"light","spec_type":"urn:miot-spec-v2:device:light:0000A001:yeelink-lamp4:1",
                  "kind":"light","name":"Lamp","room":"Study","allowed_ops":[]}
        self.cfg={"backend":"community_cloud","experimental_mi_home":True,"allow_writes":False,
                  "read_token_file":"read.token","devices":[self.row],"clients":[]}
    def test_provider_gateway_catalog_and_state(self):
        with patch.object(c,"MijiaProvider") as provider:
            p=provider.return_value;p.discover.return_value=[self.row]
            p.read.return_value={"state":"on","attributes":{}}
            g=h.Gateway(self.cfg,self.root)
            status=g.tool("get_connection_status",{},"read")
            self.assertEqual(status["directory_status"],"community_accessible")
            self.assertEqual(status["enrolled_verified"],1)
            self.assertFalse(status["device_control_available"])
            self.assertEqual(g.tool("get_device_state",{"device_id":"community_lamp"},"read")["state"],"on")
            compatibility=g.tool("get_device_compatibility",{"device_id":"community_lamp"},"read")
            self.assertEqual(compatibility["detected_operations"],{})
            self.assertEqual(compatibility["currently_verified_operations"],{})
            self.assertNotIn("set_device",{t["name"] for t in g.tools("read")})
            p.set.assert_not_called()
    def test_appliance_candidate_gateway_never_grants_actuation(self):
        row=dict(self.row,id="community_airer",category="airer",kind="sensor",
                 spec_type="urn:miot-spec-v2:device:airer:0000A00D:feibit-lch01sd:1")
        with patch.object(c,"MijiaProvider") as provider:
            p=provider.return_value
            p.discover.return_value=[row]
            p.read.return_value={"state":"measurement","attributes":{"airer_position_code":2,"remaining_minutes":12},
                "read_diagnostics":{"reason":"reported","counts":{"valid_property_value":2}}}
            g=h.Gateway(dict(self.cfg,devices=[row]),self.root)
            state=g.tool("get_device_state",{"device_id":row["id"]},"read")
            self.assertEqual(state["attributes"]["airer_position_code"],2)
            compat=g.tool("get_device_compatibility",{"device_id":row["id"]},"read")
            self.assertEqual(compat["detected_operations"],{})
            self.assertEqual(compat["currently_verified_operations"],{})
            observed=terminal.audit_values(compat["read_observation"])
            self.assertEqual(observed["attributes"],{"airer_position_code":2,"remaining_minutes":12})
            self.assertNotIn("set_device",{x["name"] for x in g.tools("read")})
            p.set.assert_not_called()
    def test_owner_read_snapshot_batches_two_and_scoped_stays_one(self):
        from datetime import datetime,timezone,timedelta
        d2=dict(self.row,id="community_lamp2",community_did="lamp2")
        d3=dict(self.row,id="community_lamp3",community_did="lamp3")
        write_private_new(self.root/"client-viewer.token","x"*40)
        config=dict(self.cfg,devices=[self.row,d2,d3],clients=[{"id":"viewer","token_file":"client-viewer.token",
            "expires_at":(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),"devices":{self.row["id"]:[],d2["id"]:[]}}])
        with patch.object(c,"MijiaProvider") as provider:
            p=provider.return_value;p.read.return_value={"state":"off","attributes":{}}
            p.read_many.return_value={"batch_states":[{"state":"on","attributes":{}},{"state":"off","attributes":{}}],
                "batch_timing_ms":{"session_ms":40,"directory_ms":25}}
            g=h.Gateway(config,self.root)
            result=g.tool("get_home_snapshot",{"limit":5},"read")
            self.assertEqual([x["device"]["id"] for x in result["devices"]],[self.row["id"],d2["id"]])
            self.assertEqual(result["next_offset"],2)
            self.assertEqual(result["provider_batch_timing_ms"]["session_ms"],40)
            p.read_many.assert_called_once()
            self.assertEqual([d["id"] for d in p.read_many.call_args.args[0]],[self.row["id"],d2["id"]])
            scoped=g.tool("get_home_snapshot",{"limit":5},"client:viewer")
            self.assertEqual(len(scoped["devices"]),1);self.assertEqual(scoped["total"],2)
            self.assertNotIn("provider_batch_timing_ms",scoped)
            p.read_many.assert_called_once()
            p.read_many.side_effect=c.BridgeError("failed")
            result=g.tool("get_home_snapshot",{"limit":2},"read")
            self.assertEqual(result["page_status"],{"reported":0,"unavailable":2,"unknown":0})
            self.assertEqual(result["provider_batch_timing_ms"],{})
            p.set.assert_not_called()

    def test_read_only_cloud_grant_refused(self):
        with self.assertRaises(h.Rejected):
            h.Gateway(dict(self.cfg,allow_writes=True,control_token_file="control.token"),self.root)
        bad=dict(self.row,allowed_ops=["power"])
        with self.assertRaises(h.Rejected):
            h.Gateway(dict(self.cfg,devices=[bad]),self.root)
    def test_community_enrollment_preview(self):
        config=dict(self.cfg,devices=[])
        proposed,added=h.enrollment_preview(config,{"review_required":True,"candidates":[self.row]},["lamp1"])
        self.assertEqual(len(added),1);self.assertEqual(added[0]["community_did"],"lamp1")
        self.assertEqual(added[0]["allowed_ops"],[]);self.assertEqual(config["devices"],[])
    def test_native_manual_control_catalog_not_broad_experimental(self):
        # Mock transport only; verify exact backend gate, never call a real device.
        link=object.__new__(terminal.ManualControlLink)
        link.send=MagicMock()
        link.rpc=MagicMock(side_effect=[{"protocolVersion":h.VERSIONS[0],"serverInfo":{"name":"MHomeBento"}},{"tools":[{"name":"set_device"}]}])
        link.remote_tool=MagicMock();link.decode_tool=MagicMock(return_value={"mode":"control","scope":"experimental_mi_home","backend":"miot_lan"})
        self.assertEqual(link.check_manual()["backend"],"miot_lan")
        link.rpc=MagicMock(return_value={"protocolVersion":h.VERSIONS[0],"serverInfo":{"name":"MHomeBento"}})
        link.decode_tool.return_value={"mode":"control","scope":"experimental_mi_home","backend":"community_cloud"}
        from mcp_client import LinkError
        with self.assertRaises(LinkError):link.check_manual()
    def test_overview_pretty(self):
        out=terminal.pretty("overview",{"total":1,"devices":[{"device":{"id":"lamp","kind":"light","room":"Study","name":"Lamp"},"state":"off"}]})
        self.assertIn("全屋",out);self.assertIn("Study / Lamp",out);self.assertIn("off",out)
    def test_watch_health_distinguishes_community_and_native(self):
        for backend,state,raw in [
          ("miot_lan","local_enrollment_ready",{"directory_status":"experimental_not_checked"}),
          ("community_cloud","community_directory_ready",{"directory_status":"community_accessible","enrolled_verified":1,"enrolled_total":1})]:
            link=MagicMock();link.check.return_value={"gateway":{"backend":backend,"scope":"experimental_mi_home","devices":1}}
            with patch.object(watch,"read_tool",return_value={"backend":backend,"mcp_authenticated":True,**raw}):
                report=watch.health(link)
                self.assertTrue(report["ready"]);self.assertEqual(report["status"],state);self.assertFalse(report["real_directory_verified"])
                self.assertFalse(watch.health(link,require_real=True)["ready"])
if __name__=="__main__":unittest.main()
