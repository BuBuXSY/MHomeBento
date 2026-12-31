"""End-to-end terminal reads and manually-confirmed demo control; no appliances."""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import HTTPServer
from unittest.mock import MagicMock
import mhomebento as h
import mhome as t
from mcp_client import LinkError

class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-config";h.init(self.root)
        self.cfg=json.loads((self.root/"config.json").read_text(encoding="utf-8"))
        self.cfg["allow_writes"]=True
        self.s=HTTPServer(("127.0.0.1",0),h.Handler);self.host=f"127.0.0.1:{self.s.server_port}"
        self.cfg["allowed_hosts"]=[self.host]
        self.g=h.Gateway(self.cfg,self.root);self.s.gateway=self.g
        threading.Thread(target=self.s.serve_forever,daemon=True).start()
        self.addCleanup(self.s.server_close);self.addCleanup(self.s.shutdown)
        self.url=f"http://{self.host}/mcp";self.id="living_room_light"
        self.script=str(Path(t.__file__).resolve())
    def cli(self,*args):
        return subprocess.run([sys.executable,self.script,"--url",self.url,"--token-file",str(self.root/"read.token"),*args],capture_output=True,text=True)
    def test_menu_visual_layout_preserves_choices_and_read_only_boundary(self):
        import re
        for control in (False,True):
            menu=t.menu_layout(control)
            numbers=[int(x) for x in re.findall(r"(?:^|\s)(\d+) (?=\S)",menu)]
            self.assertEqual(sorted(numbers),list(range(12 if control else 11)))
            self.assertEqual("手动控制" in menu,control)
            self.assertNotIn("\x1b",menu)
            self.assertIn("MHomeBento",menu)
    def test_terminal_real_cli_home_and_rooms(self):
        r=self.cli("home");self.assertEqual(r.returncode,0,r.stderr);self.assertIn(f"MHomeBento {h.VERSION}",r.stdout)
        r=self.cli("rooms");self.assertEqual(r.returncode,0,r.stderr);self.assertIn("客厅",r.stdout)
    def test_terminal_exact_state_and_find(self):
        r=self.cli("--json","devices","--kind","light");self.assertEqual(r.returncode,0,r.stderr)
        rows=json.loads(r.stdout)["devices"];self.assertEqual([x["id"] for x in rows],[self.id])
        r=self.cli("state",self.id);self.assertEqual(r.returncode,0,r.stderr);self.assertIn("off",r.stdout)
        self.assertNotIn((self.root/"read.token").read_text().strip(),r.stdout)
    def test_auth_path_cli_and_legacy_rendering(self):
        r=self.cli("--json","auth")
        self.assertEqual(r.returncode,0,r.stderr)
        summary=json.loads(r.stdout)["authorization_path"]
        self.assertEqual(summary["status"],"simulation_only")
        self.assertFalse(summary["physical_verification"])
        self.assertIn("仅模拟",self.cli("auth").stdout)
        self.assertIn("旧网关",t.auth_path_text({}))
        self.assertIn("未知回执",t.auth_path_text({"authorization_path":{"schema_version":1,"status":[]}}))
        self.assertNotIn("private-value",t.auth_path_text({"authorization_path":{"schema_version":1,"status":"private-value"}}))
        self.assertIn("摘要不可用",t.auth_path_text({"authorization_path":{"schema_version":True,"status":"simulation_only"}}))

    def test_terminal_daily_commands(self):
        for cmd in (("auth",),("profile",self.id),("room","客厅"),("history",self.id)):
            with self.subTest(cmd=cmd):
                r=self.cli("--json",*cmd)
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertIsInstance(json.loads(r.stdout),dict)
    def test_audit_actual_cli_read_only(self):
        self.g.backend.set=MagicMock()
        r=self.cli("--json","audit","--limit","1")
        self.assertEqual(r.returncode,0,r.stderr)
        report=json.loads(r.stdout)
        self.assertTrue(report["simulation"])
        self.assertEqual(len(report["devices"]),1)
        self.assertEqual(report["counts"]["reported"],1)
        self.assertEqual(report["control_commands_sent"],0)
        self.assertFalse(report["physical_verification"])
        self.assertEqual(report["devices"][0]["currently_verified_operations"],[])
        self.g.backend.set.assert_not_called()

    def test_audit_progress_separate_json_stdout(self):
        r=self.cli("--json","audit","--progress","--limit","1")
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)["counts"]["reported"],1)
        self.assertIn("1/1",r.stderr)
        self.assertNotIn(self.id,r.stderr)
        self.assertIn("read_diagnostic_totals",json.loads(r.stdout))

    def test_audit_invalid_bounds_and_missing_report(self):
        for limit in (0,6):
            self.assertNotEqual(self.cli("audit","--limit",str(limit)).returncode,0)
        link=MagicMock()
        link.info={"mode":"read_only","scope":"simulation","devices":1}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":[{"id":"lamp","kind":"light"}]},{}]):
            report=t.audit(link)
        self.assertEqual(report["counts"]["query_failed"],1)
        self.assertEqual(report["devices"][0]["detected_operations"],[])

    def test_audit_profiles_only_bounded_known_timing(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud","devices":1}
        data={"device":{"id":"lamp"},"read_status":"reported","physical_verification":False,"read_diagnostics":{"reason":"reported","timing_ms":{"session_ms":24,"property_ms":1250,"directory_ms":-1,"secret":"never export","not_a_stage":99}}}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":[{"id":"lamp","kind":"light"}]},data]):report=t.audit(link)
        self.assertIn("elapsed_ms",report)
        self.assertIn("elapsed_ms",report["devices"][0])
        self.assertEqual(report["devices"][0]["provider_timing_ms"],{"session_ms":24,"property_ms":1250})
        self.assertEqual(report["provider_timing_aggregate"]["property_ms"],{"sum_ms":1250,"samples":1})

    def test_batch_audit_values_whitelist_and_timing(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud","client_id":"owner","devices":2}
        rows=[{"id":"one","kind":"switch"},{"id":"two","kind":"media_player"}]
        states=[{"device":rows[0],"state":"measurement","attributes":{"switch_channel_states":{"2:1":True,"3:1":False},"private":"no"},
                 "read_diagnostics":{"reason":"reported"}},
                {"device":rows[1],"state":"measurement","attributes":{"volume_percent":35,"muted":False,"playing_state_code":2,"fake_token":"not allowed"}}]
        data={"total":2,"devices":states,"provider_batch_timing_ms":{"session_ms":25,"directory_ms":1000,"invalid":12}}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},data]) as call:
            r=t.audit(link,limit=2,batch=True,values=True)
        self.assertEqual(r["counts"]["reported"],2)
        self.assertEqual(r["devices"][0]["read_observation"]["attributes"],{"switch_channel_states":{"2:1":True,"3:1":False}})
        self.assertEqual(r["devices"][1]["read_observation"]["attributes"],{"volume_percent":35,"muted":False,"playing_state_code":2})
        self.assertEqual(r["provider_batch_timing_aggregate"],{"session_ms":{"sum_ms":25,"samples":1},"directory_ms":{"sum_ms":1000,"samples":1}})
        self.assertEqual(call.call_count,2)
        self.assertEqual(r["control_commands_sent"],0)
        self.assertNotIn("fake_token",json.dumps(r))
        self.assertNotIn("elapsed_ms",r["devices"][0])
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},dict(data,devices=states[::-1])]):
            r=t.audit(link,limit=2,batch=True)
        self.assertEqual(r["counts"]["query_failed"],2)
        link.info["client_id"]="viewer"
        with self.assertRaises(LinkError):t.audit(link,batch=True)

    def test_batch_five_devices_reports_each_chunk_without_double_counting(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud","client_id":"owner","devices":5}
        rows=[{"id":f"d{i}","kind":"switch"} for i in range(5)]
        states=[{"device":row,"state":"unknown","attributes":{},"read_diagnostics":{"reason":"no_valid_value",
            "counts":{"provider_channel_read_error":2,"missing_channel_value":1,"raw":"SECRET"}}} for row in rows]
        states[-1]["read_diagnostics"]["timing_ms"]={"session_ms":13,"total_ms":40}
        first={"total":5,"devices":states[:2],"provider_batch_timing_ms":{"session_ms":11,"total_ms":60}}
        second={"total":5,"devices":states[2:4],"provider_batch_timing_ms":{"session_ms":12,"total_ms":70}}
        third={"total":5,"devices":states[4:]}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},first,second,third]):
            progress=MagicMock();r=t.audit(link,limit=5,batch=True,progress=progress)
        self.assertEqual([c.args[0] for c in progress.call_args_list],[2,4,5])
        self.assertEqual(r["read_diagnostic_totals"]["provider_channel_read_error"],10)
        self.assertEqual(r["provider_batch_timing_aggregate"]["session_ms"],{"sum_ms":23,"samples":2})
        self.assertEqual(r["provider_chunk_timing_aggregate"]["session_ms"],{"sum_ms":36,"samples":3})
        self.assertEqual(r["provider_timing_aggregate"]["session_ms"],{"sum_ms":13,"samples":1})
        self.assertEqual(r["provider_chunk_timing_coverage"],{"expected":3,"reported":3,"shared_expected":2,"shared_reported":2})
        self.assertEqual([x["timing_source"] for x in r["batch_chunks"]],["shared_session","shared_session","single_device"])
        self.assertEqual(r["devices"][0]["read_diagnostic_counts"],{"provider_channel_read_error":2,"missing_channel_value":1})
        self.assertNotIn("SECRET",json.dumps(r))
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},first,dict(second,provider_batch_timing_ms={}),third]):
            r=t.audit(link,limit=5,batch=True)
        self.assertEqual(r["provider_chunk_timing_coverage"],{"expected":3,"reported":2,"shared_expected":2,"shared_reported":1})
        self.assertEqual(r["batch_chunks"][1]["timing_source"],"missing")
        self.assertEqual(r["counts"]["unknown"],5)

    def test_batch_all_unavailable_and_singleton_failure_categories(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud",
                                  "client_id":"owner","devices":5}
        rows=[{"id":f"d{i}","kind":"switch"} for i in range(5)]
        categories=["gateway_dependency_missing","gateway_dependency_missing",
                    "provider_contract_mismatch","provider_contract_mismatch","SECRET_ERROR"]
        states=[{"device":row,"state":"unavailable","attributes":{},
                 "read_diagnostics":{"reason":"unavailable_or_query_failed","failure_category":category,
                                     "counts":{},"error":"PRIVATE_RAW_MESSAGE"}} for row,category in zip(rows,categories)]
        replies=[{"devices":rows}]+[{"total":5,"devices":states[i:i+2]} for i in range(0,5,2)]
        with unittest.mock.patch.object(t,"read_command",side_effect=replies) as call:
            report=t.audit(link,limit=5,batch=True,values=True)
        self.assertEqual(call.call_count,4)
        self.assertEqual(report["counts"]["unavailable"],5)
        self.assertEqual(report["read_reason_totals"],{"unavailable_or_query_failed":5})
        self.assertEqual(report["read_failure_category_counts"],{"gateway_dependency_missing":2,
                            "provider_contract_mismatch":2,"unclassified":1})
        self.assertEqual(report["devices"][-1]["read_failure_category"],"unclassified")
        self.assertEqual(report["provider_failure_reason_totals"],{})
        self.assertEqual(report["read_diagnostic_totals"],{})
        self.assertNotIn("SECRET_ERROR",json.dumps(report))
        self.assertNotIn("PRIVATE_RAW_MESSAGE",json.dumps(report))
        # Ordinary singleton path retains the same fixed category.
        single={"device":rows[-1],"read_status":"unavailable","physical_verification":False,
                "read_diagnostics":{"reason":"unavailable_or_query_failed","failure_category":"authorization_unverified"}}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},single]):
            ordinary=t.audit(link,offset=4,limit=1)
        self.assertEqual(ordinary["read_reason_totals"],{"unavailable_or_query_failed":1})
        self.assertEqual(ordinary["read_failure_category_counts"],{"authorization_unverified":1})

    def test_audit_failed_links_and_invalid_reply_do_not_claim_provider_or_auth(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud",
                                  "client_id":"owner","devices":3}
        rows=[{"id":f"d{i}","kind":"switch"} for i in range(3)]
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},LinkError("RAW SECRET"),{"total":3,"devices":[]}]):
            report=t.audit(link,limit=3,batch=True)
        self.assertEqual(report["counts"]["query_failed"],3)
        self.assertEqual(report["read_reason_totals"],{"gateway_query_failed":3})
        self.assertEqual(report["read_failure_category_counts"],{"gateway_read_failed":2,"gateway_reply_invalid":1})
        self.assertNotIn("RAW SECRET",json.dumps(report))
        link.info["backend"]="demo";link.info["scope"]="simulation"
        invalid={"device":rows[0],"read_status":"reported","physical_verification":False,
                 "read_diagnostics":{"reason":"reported","failure_category":"provider_timeout"}}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},invalid]):
            demo=t.audit(link,limit=1)
        self.assertNotIn("read_failure_category_counts",demo)
        self.assertNotIn("read_failure_category",demo["devices"][0])

    def test_generic_receipt_field_labels_are_finite(self):
        row={"id":"x","kind":"sensor"}
        counts={"provider_property_read_error":1,"valid_property_value":1}
        reasons={"reported_timeout":1}
        fields={"property:temperature":{"status":"valid_property_value"},
                "property:relative-humidity":{"status":"provider_property_read_error","provider_reason":"reported_timeout"}}
        reply={"device":row,"read_status":"reported","physical_verification":False,
               "read_diagnostics":{"reason":"reported","counts":counts,"provider_failure_reasons":reasons,"field_diagnostics":fields}}
        result=t.audit_record(row,reply,community=True)
        self.assertEqual(result["field_diagnostics"],fields)
        for bad in ("property:SECRET", "property:on", "switch_channel:2:1"):
            replaced={**fields,bad:fields["property:relative-humidity"]};del replaced["property:relative-humidity"]
            reply["read_diagnostics"]["field_diagnostics"]=replaced
            self.assertNotIn("field_diagnostics",t.audit_record(row,reply,community=True))

    def test_audit_provider_reason_basis_is_bounded_and_optional_for_old_reports(self):
        row={"id":"x","kind":"sensor"}
        error="property:temperature"
        valid="property:relative-humidity"
        counts={"provider_property_read_error":1,"valid_property_value":1}
        def reply(reason,basis=None,valid_basis=None):
            fields={error:{"status":"provider_property_read_error","provider_reason":reason},
                    valid:{"status":"valid_property_value"}}
            if basis is not None:fields[error]["provider_reason_basis"]=basis
            if valid_basis is not None:fields[valid]["provider_reason_basis"]=valid_basis
            return {"device":row,"read_status":"reported","physical_verification":False,"read_diagnostics":{
                       "reason":"reported","counts":counts,"provider_failure_reasons":{reason:1},"field_diagnostics":fields}}
        for reason,basis in [
            ("reported_invalid_certificate","generic_code"),
            ("reported_property_value_error","exact_named_code"),
            ("unclassified","named_identity_mismatch"),
            ("unclassified","generic_unclassified_code"),
            ("unclassified",None),
        ]:
            out=t.audit_record(row,reply(reason,basis),community=True)
            self.assertIn("field_diagnostics",out)
            self.assertEqual(out["field_diagnostics"][error].get("provider_reason_basis"),basis)
            self.assertEqual(out["provider_failure_reasons"],{reason:1})
        for reason,basis,valid_basis in [
            ("reported_timeout","PRIVATE RAW BASIS",None),
            ("reported_timeout","named_identity_mismatch",None),
            ("unclassified","generic_code",None),
            ("unclassified","unsafe_envelope","generic_code"),
        ]:
            out=t.audit_record(row,reply(reason,basis,valid_basis),community=True)
            self.assertNotIn("field_diagnostics",out)
            self.assertNotIn("PRIVATE RAW BASIS",json.dumps(out))

    def test_audit_without_optional_community_module(self):
        import builtins
        original=builtins.__import__
        def blocked(name,*args,**kwargs):
            if name=="community_backend":raise ImportError("Optional module omitted")
            return original(name,*args,**kwargs)
        row={"id":"lamp","kind":"light"}
        reply={"device":row,"read_status":"reported","physical_verification":False,
               "read_diagnostics":{"reason":"reported","counts":{}}}
        with unittest.mock.patch.object(builtins,"__import__",side_effect=blocked):
            self.assertEqual(t.audit_record(row,reply)["status"],"reported")
            # Failure reasons from a malformed backend cannot add dependencies.
            bad=dict(reply,read_diagnostics={"reason":"reported","counts":{"provider_property_read_error":1},
                "provider_failure_reasons":{"reported_timeout":1}})
            self.assertNotIn("provider_failure_reasons",t.audit_record(row,bad))

    def test_audit_finite_provider_reason_totals_and_consistency(self):
        link=MagicMock();link.info={"mode":"read_only","scope":"experimental_mi_home","backend":"community_cloud","client_id":"owner","devices":2}
        rows=[{"id":"d0","kind":"switch"},{"id":"d1","kind":"switch"}]
        diagnostics=[
            {"reason":"no_valid_value","counts":{"provider_channel_read_error":2},"provider_failure_reasons":{"reported_timeout":1,"unclassified":1,"private token":1}},
            {"reason":"no_valid_value","counts":{"provider_channel_read_error":1},"provider_failure_reasons":{"reported_timeout":8}},
        ]
        response={"total":2,"devices":[{"device":row,"state":"unknown","attributes":{},"read_diagnostics":d} for row,d in zip(rows,diagnostics)]}
        with unittest.mock.patch.object(t,"read_command",side_effect=[{"devices":rows},response]):
            report=t.audit(link,batch=True,limit=2)
        self.assertEqual(report["read_diagnostic_totals"]["provider_channel_read_error"],3)
        self.assertEqual(report["provider_failure_reason_totals"],{"reported_timeout":1,"unclassified":1})
        self.assertNotIn("provider_failure_reasons",report["devices"][1])
        self.assertNotIn("private token",json.dumps(report))
        self.assertEqual(report["counts"]["unknown"],2)

    def test_cli_community_gateway_receipts_and_error_reasons(self):
        import community_backend as c
        row={"id":"community_switch","community_did":"test_did","model":"yoohoo.switch.bln32","kind":"switch",
             "category":"switch","name":"Private switch","room":"Private room","allowed_ops":[],
             "spec_type":"urn:miot-spec-v2:device:switch:0000A003:yoohoo-bln32:1:0000C809"}
        gate=dict(row,id="community_gateway",community_did="gate",model="lumi.gateway.mgl03",
                  kind="sensor",category="gateway",spec_type="urn:miot-spec-v2:device:gateway:0000A019:lumi-mgl03:1")
        states=[{"state":"unknown","attributes":{"switch_channel_states":{"2:1":None,"3:1":None}},
                 "read_diagnostics":{"reason":"no_valid_value","counts":{"provider_channel_read_error":2},
                 "provider_failure_reasons":{"reported_timeout":1,"reported_property_unreadable":1},
                 "field_diagnostics":{"switch_channel:2:1":{"status":"provider_channel_read_error","provider_reason":"reported_timeout"},
                                      "switch_channel:3:1":{"status":"provider_channel_read_error","provider_reason":"reported_property_unreadable"}}}},
                {"state":"measurement","attributes":{"gateway_indicator_code":1},
                 "read_diagnostics":{"reason":"reported","counts":{"valid_property_value":1,"missing_or_ambiguous_property":1},"provider_failure_reasons":{},
                 "field_diagnostics":{"gateway_indicator_code":{"status":"valid_property_value"},
                                      "illumination_lux":{"status":"missing_or_ambiguous_property","detail":"public_readable_property_not_declared"}}}}]
        config={"backend":"community_cloud","experimental_mi_home":True,"allow_writes":False,"allowed_hosts":[self.host],
                "read_token_file":"read.token","devices":[row,gate],"clients":[]}
        with unittest.mock.patch.object(c,"MijiaProvider") as cls:
            provider=cls.return_value;provider.discover.return_value=[row,gate]
            provider.read_many.return_value={"batch_states":states}
            self.s.gateway=h.Gateway(config,self.root)
            r=self.cli("--json","audit","--batch","--values","--progress","--limit","2")
            self.assertEqual(r.returncode,1,r.stderr)
            report=json.loads(r.stdout)
            self.assertEqual(report["provider_failure_reason_totals"],{"reported_timeout":1,"reported_property_unreadable":1})
            self.assertEqual(report["devices"][1]["read_observation"]["attributes"],{"gateway_indicator_code":1})
            self.assertEqual(report["read_reason_totals"],{"reported":1,"no_valid_value":1})
            self.assertEqual(report["devices"][0]["field_diagnostics"]["switch_channel:2:1"]["provider_reason"],"reported_timeout")
            self.assertEqual(report["devices"][1]["field_diagnostics"]["illumination_lux"]["detail"],"public_readable_property_not_declared")
            import capability_matrix as matrix
            out=matrix.aggregate([report],config)
            self.assertEqual(out["provider_failure_reason_attribution_counts"],{"channel":2,"property":0,"unattributed":0})
            gateway=next(g for g in out["groups"] if g["category"]=="gateway")
            self.assertEqual(gateway["properties"]["illumination_lux"]["field_detail_counts"],{"public_readable_property_not_declared":1})
            self.assertEqual(report["counts"]["unknown"],1)
            self.assertEqual(report["counts"]["reported"],1)
            self.assertEqual(report["control_commands_sent"],0)
            self.assertNotIn("Private switch",r.stdout+r.stderr)
            self.assertNotIn("test_did",r.stdout+r.stderr)
            self.assertNotIn("Private room",r.stdout+r.stderr)
            provider.set.assert_not_called()

    def test_cli_generic_power_and_numeric_property_receipts(self):
        import community_backend as c
        import capability_matrix as matrix
        provider_type=c.MijiaProvider
        raw_light={"home_id":"synthetic-home","did":"synthetic-lamp","model":"yeelink.light.lamp4",
                   "spec_type":"urn:miot-spec-v2:device:light:0000A001:yeelink-lamp4:1",
                   "name":"Private lamp","room":"Private room","isOnline":True}
        raw_sensor=dict(raw_light,did="synthetic-sensor",model="lumi.sensor.ht",
                        spec_type="urn:miot-spec-v2:device:temperature-humidity-sensor:0000A00A:lumi-ht:1",
                        name="Private sensor")
        raw=[raw_light,raw_sensor]
        rows=[{k:v for k,v in row.items() if k!="_online"} for row in c.candidate_rows(raw,"synthetic-home")]
        self.assertEqual(len(rows),2)
        def prop(name,pid,ptype,unit=None,bounds=None):
            return {"name":name,"type":ptype,"rw":"r","method":{"siid":2,"piid":pid},
                    **({"unit":unit,"range":bounds} if unit is not None else {})}
        specs={
            raw_light["did"]:{"spec_type":raw_light["spec_type"],"properties":[
                prop("on",1,"bool"),prop("brightness",2,"int","percentage",[1,100,1]),
                prop("color-temperature",3,"int","kelvin",[2000,7000,1])]},
            raw_sensor["did"]:{"spec_type":raw_sensor["spec_type"],"properties":[
                prop("temperature",1,"float","celsius",[-20,60,1]),
                prop("relative-humidity",2,"float","percentage",[0,100,1])]},
        }
        receipts={raw_light["did"]:{"on":True,"brightness":65,"color-temperature":"<读取失败: PRIVATE ERROR>"},
                  raw_sensor["did"]:{"temperature":24,
                                     "relative-humidity":"<读取失败: code: -10050, message: PRIVATE ERROR>"}}
        # Drive the genuine provider generator using only synthetic directory/
        # specification/read data; no upstream session, login or network call.
        actual=object.__new__(provider_type);actual.home="synthetic-home"
        states=[]
        for row in rows:
            did=row["community_did"];steps=actual._read_steps(row)
            self.assertEqual(next(steps),("list_devices",{"home_id":"synthetic-home"}))
            self.assertEqual(steps.send(raw),("get_device_spec",{"spec_type":row["spec_type"]}))
            name,args=steps.send(specs[did]);self.assertEqual(name,"get_device_properties")
            self.assertEqual(args["did"],did)
            self.assertEqual(set(args["prop_names"]),set(receipts[did]))
            with self.assertRaises(StopIteration) as done:steps.send(receipts[did])
            states.append(done.exception.value)
        config={"backend":"community_cloud","experimental_mi_home":True,"allow_writes":False,"allowed_hosts":[self.host],
                "read_token_file":"read.token","devices":rows,"clients":[]}
        with unittest.mock.patch.object(c,"MijiaProvider") as cls:
            provider=cls.return_value
            provider.read_many.return_value={"batch_states":states}
            self.s.gateway=h.Gateway(config,self.root)
            r=self.cli("--json","audit","--batch","--values","--progress","--limit","2")
            self.assertEqual(r.returncode,0,r.stderr)
            report=json.loads(r.stdout)
            out=matrix.aggregate([report],config)
            self.assertEqual(out["read_reason_counts"],{"reported":2})
            self.assertEqual(out["receipt_reconciliation"]["property_receipts_total"],5)
            self.assertEqual(out["receipt_reconciliation"]["provider_reasons_by_scope"],{"channel":{},"property":{"unclassified":1,"reported_invalid_certificate":1},"unattributed":{}})
            by_id={device["id"]:device for device in report["devices"]}
            self.assertEqual(by_id[rows[0]["id"]]["field_diagnostics"]["property:color-temperature"]["provider_reason_basis"],
                             "malformed_or_unsupported_envelope")
            self.assertEqual(by_id[rows[1]["id"]]["field_diagnostics"]["property:relative-humidity"],
                             {"status":"provider_property_read_error","provider_reason":"reported_invalid_certificate",
                              "provider_reason_basis":"generic_code"})
            self.assertEqual(out["read_failure_category_counts"],{})
            lamp=next(g for g in out["groups"] if g["kind"]=="light")
            self.assertEqual(lamp["properties"]["power_state"]["reported_typed_observation"],1)
            self.assertEqual(lamp["properties"]["brightness_percent"]["reported_typed_observation"],1)
            self.assertEqual(lamp["properties"]["property:color-temperature"]["field_provider_failure_reasons"],{"unclassified":1})
            sensor=next(g for g in out["groups"] if g["kind"]=="sensor")
            self.assertEqual(sensor["properties"]["temperature"]["reported_typed_observation"],1)
            self.assertEqual(sensor["properties"]["property:temperature"]["field_diagnostic_sampled"],1)
            self.assertNotIn("PRIVATE ERROR",r.stdout+r.stderr)
            self.assertNotIn("Private lamp",json.dumps(out))
            provider.set.assert_not_called()

    def test_audit_standalone_not_a_verified_home(self):
        link=MagicMock()
        link.info={"mode":"read_only","scope":"awaiting_official_authorization","backend":"standalone"}
        report=t.audit(link)
        self.assertEqual(report["status"],"awaiting_authorization")
        self.assertIsNone(report["matching_total"])
        self.assertFalse(report["physical_verification"])
        link.remote_tool.assert_not_called()

    def test_terminal_pipe_cannot_control(self):
        r=self.cli("set",self.id,"power","true","--control-token-file",str(self.root/"control.token"))
        self.assertNotEqual(r.returncode,0)
        self.assertEqual(self.g.backend.states[self.id]["state"],"off")
    def test_manual_dry_confirm_cancel(self):
        link=t.ManualControlLink(self.url,self.root/"control.token")
        self.g.backend.set=MagicMock()
        result=link.control_once(self.id,"power",True,lambda prompt:False)
        self.assertEqual(result["status"],"cancelled");self.g.backend.set.assert_not_called()
    def test_manual_control_demo_once(self):
        link=t.ManualControlLink(self.url,self.root/"control.token")
        confirm=MagicMock(return_value=True)
        result=link.control_once(self.id,"power",True,confirm)
        self.assertEqual(result["status"],"state_matches");confirm.assert_called_once()
        self.assertEqual(self.g.backend.states[self.id]["state"],"on")
    def test_manual_invalid_or_read_token_never_dispatch(self):
        self.g.backend.set=MagicMock()
        for file,op,val in (("read.token","power",True),("control.token","brightness",999),("control.token","power",1),("control.token","vacuum_start",True)):
            with self.subTest(file=file,op=op,val=val),self.assertRaises(LinkError):
                t.ManualControlLink(self.url,self.root/file).control_once(self.id,op,val,lambda prompt:True)
        self.g.backend.set.assert_not_called()
    def test_terminal_names_strip_escape_and_newline(self):
        pretty=t.pretty("devices",{"devices":[{"id":"lamp","name":"x\x1b[2J\nspoof","kind":"light","room":"Study"}]})
        self.assertNotIn("\x1b",pretty);self.assertNotIn("\nspoof",pretty)
    def test_unofficial_requires_explicit_legacy_opt_in(self):
        for backend in ("miot_lan","mijia_cloud"):
            with self.subTest(backend=backend),self.assertRaisesRegex(h.Rejected,"experimental_mi_home"):
                h.Gateway(dict(self.cfg,backend=backend),self.root)
    def test_manual_batch_demo_preview_and_confirm(self):
        link=t.ManualControlLink(self.url,self.root/"control.token")
        actions=[{"device_id":self.id,"operation":"power","value":True}]
        self.assertEqual(link.batch_once(actions,lambda prompt:False)["status"],"cancelled")
        self.assertEqual(self.g.backend.states[self.id]["state"],"off")
        self.assertEqual(link.batch_once(actions,lambda prompt:True)["status"],"all_reported_states_match")
        self.assertEqual(self.g.backend.states[self.id]["state"],"on")
    def test_batch_cli_refuses_pipe(self):
        path=self.root/"actions.json";path.write_text(json.dumps([{"device_id":self.id,"operation":"power","value":True}]),encoding="utf-8")
        r=self.cli("batch","--actions-file",str(path),"--control-token-file",str(self.root/"control.token"))
        self.assertNotEqual(r.returncode,0);self.assertEqual(self.g.backend.states[self.id]["state"],"off")
    def test_terminal_control_uncertain_no_retry(self):
        link=t.ManualControlLink(self.url,self.root/"control.token")
        self.g.backend.set=MagicMock(side_effect=h.Rejected("timeout"))
        with self.assertRaises(LinkError):link.control_once(self.id,"power",True,lambda prompt:True)
        self.g.backend.set.assert_called_once()

if __name__=="__main__":unittest.main()
