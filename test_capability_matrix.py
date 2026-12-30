"""Offline matrix validation and actual demo CLI -> audit -> aggregate pipeline."""
import copy
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from http.server import HTTPServer

import capability_matrix as c
import mhomebento as h
import mhome as t
from private_files import private_directory, write_private_new

KIND = "switch"
MODEL = "yoohoo.switch.bln32"
SPEC = "urn:miot-spec-v2:device:switch:0000A003:yoohoo-bln32:1:0000C809"

def record(ident, status="reported", channels=None, values=True):
    row = {"id":ident,"kind":KIND,"status":status,
           "detected_operations":[],"currently_verified_operations":[]}
    if values:
        row["read_observation"]={"state":"measurement" if status == "reported" else status,
                                 "attributes":{"switch_channel_states":channels or {"2:1":False,"3:1":None}, "unknown_private":"PRIVATE_VALUE"}}
    return row

def page(rows, offset=0,total=None,limit=None,backend="community_cloud"):
    if total is None:total=len(rows)
    if limit is None:limit=max(1,len(rows))
    return {"backend":backend,"scope":"simulation" if backend=="demo" else "experimental_mi_home",
            "simulation":backend=="demo","version":"0.11.0","status":"page_checked","physical_verification":False,
            "control_commands_sent":0,"offset":offset,"limit":limit,"enrolled_total":total,
            "matching_total":total,"next_offset":offset+limit if offset+limit<total else None,
            "counts":{k:sum(r["status"]==k for r in rows) for k in c.STATUS},"devices":rows}

def config(*ids):
    return {"backend":"community_cloud","allow_writes":False,"community_state_dir":"/SECRET_AUTH_DIR",
            "devices":[{"id":i,"kind":KIND,"category":"switch","model":MODEL,"spec_type":SPEC,
                        "community_did":"PRIVATE_DID","name":"PRIVATE_NAME","room":"PRIVATE_ROOM"} for i in ids]}

def coverage():
    return {"returned_rows":4,"selected_home_rows":3,"physical_verification":False,
            "independent_cloud_control_verified":False,
            "counts":{"supported_candidates":2,"unsupported_category":1,"invalid_identity":0,
                      "outside_selected_home":1,"unknown_home":0,"invalid_row":0},
            "unsupported_models":{"PRIVATE_MODEL":1}}

class MatrixTests(unittest.TestCase):
    def test_model_and_property_group_counts(self):
        a = record("PRIVATE_ID_A",channels={"2:1":True,"3:1":False})
        b = record("PRIVATE_ID_B",channels={"2:1":False,"3:1":None})
        z = record("PRIVATE_ID_Z",status="query_failed",values=False)
        b["read_diagnostic_counts"]={"provider_channel_read_error":1,"untrusted_text":999}
        out=c.aggregate([page([a,b,z])],config(a["id"],b["id"],z["id"]),coverage())
        self.assertTrue(out["complete_for_enrolled_scope"])
        self.assertFalse(out["all_audited_status_reported"])
        self.assertEqual(out["physical_verification"],False)
        self.assertEqual(out["control_commands_sent"],0)
        group=out["groups"][0]
        self.assertEqual(group["model"],MODEL)
        self.assertEqual(group["properties"]["switch_channel:2:1"]["reported_typed_observation"],2)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["reported_typed_observation"],1)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["not_reported_in_sample"],1)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["not_sampled"],1)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["declared_model_support"],"unknown_from_audit")
        self.assertEqual(group["diagnostic_counts"],{"provider_channel_read_error":1})
        serialized=json.dumps(out)
        self.assertNotIn("PRIVATE_",serialized)
        self.assertNotIn("SECRET_AUTH",serialized)
        self.assertNotIn(SPEC,serialized)
        self.assertNotIn("true,false",serialized)
        self.assertEqual(out["provider_coverage"]["selected_home_rows"],3)

    def test_partial_channel_evidence_keeps_overall_unknown(self):
        row=record("a",status="unknown",channels={"2:1":False,"3:1":None})
        out=c.aggregate([page([row])],config("a"))
        group=out["groups"][0]
        self.assertEqual(group["status_counts"]["unknown"],1)
        self.assertEqual(group["status_counts"]["reported"],0)
        self.assertFalse(out["all_audited_status_reported"])
        self.assertEqual(group["properties"]["switch_channel:2:1"]["partial_typed_observation"],1)
        self.assertEqual(group["properties"]["switch_channel:2:1"]["reported_typed_observation"],0)
        self.assertEqual(group["properties"]["switch_channel:2:1"]["not_reported_in_sample"],0)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["partial_typed_observation"],0)
        self.assertEqual(group["properties"]["switch_channel:3:1"]["not_reported_in_sample"],1)

    def test_secondary_failure_counts_are_optional_strict_and_not_new_errors(self):
        row=record("a",status="unknown")
        row["read_diagnostic_counts"]={"provider_channel_read_error":2}
        row["provider_failure_reasons"]={"reported_timeout":1,"unclassified":1}
        report=page([row])
        report["provider_failure_reason_totals"]={"reported_timeout":1,"unclassified":1}
        # Permit the same public bounded code set when testing against an older branch.
        with patch.object(c,"PROVIDER_FAILURE_REASONS",frozenset({"reported_timeout","unclassified"})):
            out=c.aggregate([report])
            self.assertEqual(out["provider_failure_reason_totals"],{"reported_timeout":1,"unclassified":1})
            self.assertEqual(out["groups"][0]["provider_failure_reason_totals"],out["provider_failure_reason_totals"])
            self.assertEqual(out["groups"][0]["diagnostic_counts"],{"provider_channel_read_error":2})
            self.assertEqual(out["audited_devices"],1)
            self.assertEqual(out["status_counts"]["unknown"],1)
            for edit in (lambda p:p["devices"][0]["provider_failure_reasons"].update(reported_timeout=2),
                         lambda p:p["devices"][0]["provider_failure_reasons"].update(PRIVATE_RAW=1),
                         lambda p:p["devices"][0]["provider_failure_reasons"].update(reported_timeout=True),
                         lambda p:p["provider_failure_reason_totals"].update(reported_timeout=2)):
                bad=copy.deepcopy(report);edit(bad)
                with self.assertRaises(c.MatrixError):c.aggregate([bad])
            del report["provider_failure_reason_totals"]
            del row["provider_failure_reasons"]
            out=c.aggregate([report])
            self.assertEqual(out["provider_failure_reason_totals"],{})

    def test_exact_channel_outcomes_and_directory_reason_counts(self):
        row=record("private-a",status="unknown",channels={"2:1":None,"3:1":None})
        row["read_reason"]="no_valid_value"
        row["read_diagnostic_counts"]={"provider_channel_read_error":1,"null_channel_value":1}
        row["provider_failure_reasons"]={"reported_timeout":1}
        row["field_diagnostics"]={"switch_channel:2:1":{"status":"provider_channel_read_error","provider_reason":"reported_timeout"},
                                  "switch_channel:3:1":{"status":"null_channel_value"}}
        unavailable=record("private-b",status="unavailable")
        unavailable["read_observation"]={"state":"unavailable","attributes":{}}
        unavailable["read_reason"]="directory_reported_offline"
        report=page([row,unavailable])
        report["read_reason_totals"]={"no_valid_value":1,"directory_reported_offline":1}
        out=c.aggregate([report],config("private-a","private-b"))
        g=out["groups"][0]
        self.assertEqual(g["channel_receipt_counts"],{"valid":0,"missing":0,"null":1,"invalid":0,"provider_error":1,"total":2})
        self.assertEqual(out["provider_failure_reason_attribution_counts"],{"channel":1,"property":0,"unattributed":0})
        self.assertEqual(g["properties"]["switch_channel:2:1"]["field_provider_failure_reasons"],{"reported_timeout":1})
        self.assertEqual(g["properties"]["switch_channel:3:1"]["field_diagnostic_counts"],{"null_channel_value":1})
        self.assertEqual(g["properties"]["switch_channel:3:1"]["not_sampled"],1)
        self.assertEqual(out["read_reason_counts"],report["read_reason_totals"])
        self.assertNotIn("private-a",json.dumps(out))
        for edit in (lambda r:r["field_diagnostics"]["switch_channel:2:1"].update(provider_reason="SECRET"),
                     lambda r:r["field_diagnostics"]["switch_channel:3:1"].update(detail="SECRET"),
                     lambda r:r["field_diagnostics"]["switch_channel:3:1"].update(status="valid_channel_value"),
                     lambda r:r["field_diagnostics"].update({"switch_channel:7:1":{"status":"null_channel_value"}})):
            bad=copy.deepcopy(report);edit(bad["devices"][0])
            with self.assertRaises(c.MatrixError):c.aggregate([bad],config("private-a","private-b"))

    def test_receipt_reconciliation_metadata_and_legacy_reasons(self):
        row=record("switch-a",status="unknown",channels={"2:1":None,"3:1":None})
        row["read_diagnostic_counts"]={"provider_channel_read_error":2}
        row["provider_failure_reasons"]={"reported_timeout":2}
        row["field_diagnostics"]={
            "switch_channel:2:1":{"status":"provider_channel_read_error","provider_reason":"reported_timeout"},
            "switch_channel:3:1":{"status":"provider_channel_read_error","provider_reason":"reported_timeout"}}
        legacy=record("legacy-b",status="unknown",values=False)
        legacy["read_diagnostic_counts"]={"provider_channel_read_error":1}
        legacy["provider_failure_reasons"]={"unclassified":1}
        sensor={"id":"sensor-c","kind":"sensor","status":"reported",
                "detected_operations":[],"currently_verified_operations":[],
                "read_observation":{"state":"measurement","attributes":{"gateway_indicator_code":True}},
                "read_diagnostic_counts":{"valid_property_value":1,"missing_or_ambiguous_property":1},
                "field_diagnostics":{"gateway_indicator_code":{"status":"valid_property_value"},
                    "illumination_lux":{"status":"missing_or_ambiguous_property","detail":"public_readable_property_not_declared"}}}
        unspecified={"id":"sensor-d","kind":"sensor","status":"unknown",
                     "detected_operations":[],"currently_verified_operations":[],
                     "read_diagnostic_counts":{"provider_property_read_error":1,"unverified_numeric_metadata":1}}
        out=c.aggregate([page([row,legacy,sensor,unspecified])])
        d=out["receipt_reconciliation"]
        self.assertEqual(d["counted_diagnostics_total"],7)
        self.assertEqual(d["channel_receipts_total"],3)
        self.assertEqual(d["property_receipts_total"],2)
        self.assertEqual(d["metadata_exclusions"]["total"],2)
        self.assertEqual(d["metadata_exclusions"]["missing_or_ambiguous_property"],1)
        self.assertEqual(d["provider_errors_total"],4)
        self.assertEqual(d["provider_errors_with_reason"],3)
        self.assertEqual(d["provider_errors_without_reason"],1)
        self.assertEqual(d["provider_reasons_by_scope"],{"channel":{"reported_timeout":2},"property":{},"unattributed":{"unclassified":1}})
        self.assertEqual(out["provider_failure_reason_attribution_counts"],{"channel":2,"property":0,"unattributed":1})
        self.assertEqual(sum(g["receipt_reconciliation"]["counted_diagnostics_total"] for g in out["groups"]),7)
        self.assertNotIn("sensor-c",json.dumps(out))

    def test_read_failure_category_reconciles_per_group_and_page(self):
        def failed(ident,category,kind="switch",status="unavailable"):
            return {"id":ident,"kind":kind,"status":status,"detected_operations":[],
                    "currently_verified_operations":[],"read_reason":"gateway_query_failed" if status=="query_failed" else "unavailable_or_query_failed",
                    "read_failure_category":category}
        rows=[failed("private-a","gateway_dependency_missing"),failed("private-b","gateway_dependency_missing"),
              failed("private-c","provider_contract_mismatch","sensor"),failed("private-d","provider_contract_mismatch","sensor"),
              failed("private-e","gateway_reply_invalid","sensor","query_failed")]
        a=page(rows,offset=0,total=6,limit=5)
        a["read_failure_category_counts"]={"gateway_dependency_missing":2,"provider_contract_mismatch":2,"gateway_reply_invalid":1}
        a["read_reason_totals"]={"unavailable_or_query_failed":4,"gateway_query_failed":1}
        b=page([failed("private-f","gateway_read_failed",status="query_failed")],offset=5,total=6,limit=1)
        b["read_failure_category_counts"]={"gateway_read_failed":1}
        b["read_reason_totals"]={"gateway_query_failed":1}
        out=c.aggregate([a,b])
        self.assertTrue(out["complete_for_enrolled_scope"])
        self.assertEqual(out["read_failure_category_counts"],{"gateway_dependency_missing":2,"provider_contract_mismatch":2,"gateway_reply_invalid":1,"gateway_read_failed":1})
        self.assertEqual(sum(g["read_failure_category_counts"].get("gateway_dependency_missing",0) for g in out["groups"]),2)
        self.assertEqual(sum(out["read_reason_counts"].values()),6)
        self.assertEqual(out["receipt_reconciliation"]["provider_errors_total"],0)
        self.assertEqual(out["receipt_reconciliation"]["counted_diagnostics_total"],0)
        self.assertNotIn("private-",json.dumps(out))
        for edit in (lambda p:p["read_failure_category_counts"].update(gateway_dependency_missing=3),
                     lambda p:p["read_failure_category_counts"].update(gateway_dependency_missing=True),
                     lambda p:p["devices"][0].update(read_failure_category="SECRET"),
                     lambda p:p["devices"][0].update(read_failure_category="gateway_read_failed"),
                     lambda p:p["devices"][0].update(read_reason="directory_reported_offline")):
            bad=copy.deepcopy(a);edit(bad)
            with self.assertRaises(c.MatrixError):c.aggregate([bad,b])
        # Legacy pages can lack the category altogether without fabricated counts.
        legacy=copy.deepcopy(a)
        del legacy["read_failure_category_counts"]
        for r in legacy["devices"]:del r["read_failure_category"]
        self.assertEqual(c.aggregate([legacy])["read_failure_category_counts"],{})
        demo=page([{"id":"d","kind":"sensor","status":"reported","detected_operations":[],"currently_verified_operations":[]}],backend="demo")
        self.assertNotIn("read_failure_category_counts",c.aggregate([demo]))

    def test_generic_property_receipt_classification_not_typed_observation(self):
        row={"id":"sensor-private","kind":"sensor","status":"reported",
             "detected_operations":[],"currently_verified_operations":[],
             "read_observation":{"state":"measurement","attributes":{"temperature":23}},
             "read_diagnostic_counts":{"provider_property_read_error":1,"valid_property_value":1},
             "provider_failure_reasons":{"reported_timeout":1},
             "field_diagnostics":{"property:temperature":{"status":"valid_property_value"},
                 "property:relative-humidity":{"status":"provider_property_read_error","provider_reason":"reported_timeout"}}}
        out=c.aggregate([page([row])])
        self.assertEqual(out["receipt_reconciliation"]["provider_reasons_by_scope"]["property"],{"reported_timeout":1})
        props=out["groups"][0]["properties"]
        self.assertEqual(props["temperature"]["reported_typed_observation"],1)
        self.assertEqual(props["property:temperature"]["reported_typed_observation"],0)
        self.assertEqual(props["property:temperature"]["field_diagnostic_sampled"],1)
        self.assertEqual(props["property:relative-humidity"]["field_provider_failure_reasons"],{"reported_timeout":1})
        self.assertNotIn("sensor-private",json.dumps(out))
        bad=copy.deepcopy(row)
        bad["field_diagnostics"]["property:SECRET"]=bad["field_diagnostics"].pop("property:temperature")
        with self.assertRaises(c.MatrixError):c.aggregate([page([bad])])
        bad=copy.deepcopy(row)
        bad["read_observation"]["attributes"]={"humidity":23}
        with self.assertRaises(c.MatrixError):c.aggregate([page([bad])])
        sanitized=copy.deepcopy(row)
        sanitized["read_observation"]["attributes"]={}
        self.assertEqual(c.aggregate([page([sanitized])])["receipt_reconciliation"]["property_receipts_total"],2)

    def test_partial_and_gaps_must_not_be_complete(self):
        a=page([record("a")],offset=0,total=3,limit=1)
        b=page([record("b")],offset=2,total=3,limit=1)
        out=c.aggregate([b,a])
        self.assertEqual(out["missing_matching_rows"],1)
        self.assertFalse(out["complete_for_matching_scope"])
        self.assertFalse(out["complete_for_enrolled_scope"])
        self.assertTrue(out["all_audited_status_reported"])
        p=page([record("a")]);p["enrolled_total"]=4
        out=c.aggregate([p])
        self.assertTrue(out["complete_for_matching_scope"])
        self.assertFalse(out["complete_for_enrolled_scope"])

    def test_duplicates_and_inconsistent_pages_rejected(self):
        a=page([record("a")],offset=0,total=2,limit=1)
        b=page([record("b")],offset=1,total=2,limit=1)
        for edit in (lambda p:p.update(offset=0,next_offset=1),
                     lambda p:p["devices"][0].update(id="a"),
                     lambda p:p.update(simulation=True),
                     lambda p:p.update(control_commands_sent=1),
                     lambda p:p["counts"].update(reported=0),
                     lambda p:p.update(next_offset=100),
                     lambda p:p.update(version="bad-version")):
            mutated=copy.deepcopy(b);edit(mutated)
            with self.assertRaises(c.MatrixError):c.aggregate([a,mutated])
        self.assertTrue(c.aggregate([b,a])["complete_for_enrolled_scope"])

    def test_empty_unauthorized_and_ambiguous_model(self):
        result=c.aggregate([page([])])
        self.assertFalse(result["all_audited_status_reported"])
        p={"status":"awaiting_authorization","backend":"standalone","scope":"awaiting_official_authorization",
           "physical_verification":False,"control_commands_sent":0,"matching_total":None,"devices":[]}
        out=c.aggregate([p])
        self.assertEqual(out["status"],"awaiting_authorization")
        self.assertFalse(out["complete_for_matching_scope"])
        q=config("a");q["devices"][0]["model"]="private.identifier.serial"
        out=c.aggregate([page([record("a")])],q)
        self.assertIsNone(out["groups"][0]["model"])
        self.assertNotIn("private.identifier",json.dumps(out))
        with self.assertRaises(c.MatrixError):c.aggregate([page([record("a")])],config("b"))

    def test_permission_and_measurement_not_inferred(self):
        row={"id":"secret","kind":"light","status":"reported","detected_operations":["power"],
             "currently_verified_operations":[]}
        out=c.aggregate([page([row],backend="demo")])
        op=out["groups"][0]["operations"]["power"]
        self.assertEqual(op["detected_in_current_state"],1)
        self.assertEqual(op["currently_verified_for_read_token"],0)
        self.assertEqual(op["owner_control_permission"],"not_inferred")
        self.assertEqual(op["physically_verified"],0)
        row["currently_verified_operations"]=["power"]
        with self.assertRaises(c.MatrixError):c.aggregate([page([row],backend="demo")])
        row["currently_verified_operations"]=[]
        with self.assertRaises(c.MatrixError):c.aggregate([page([row])])
        out=c.aggregate([page([record("a",values=False)])],config("a"))
        self.assertEqual(out["groups"][0]["properties"]["power_state"]["not_sampled"],1)
        self.assertEqual(out["groups"][0]["properties"]["power_state"]["reported_typed_observation"],0)

    def test_numeric_channel_types_revalidated_no_values_echo(self):
        row=record("a",channels={"2:1":1})
        with self.assertRaises(c.MatrixError):c.aggregate([page([row])])
        row=record("a")
        row["read_observation"]["attributes"].update(temperature=True,brightness_percent=12.5,muted="false",contact_state_code=False)
        out=c.aggregate([page([row])])
        props=out["groups"][0]["properties"]
        self.assertEqual(props["temperature"]["reported_typed_observation"],0)
        self.assertEqual(props["brightness_percent"]["reported_typed_observation"],1)
        self.assertEqual(props["muted"]["reported_typed_observation"],0)
        self.assertEqual(props["contact_state_code"]["reported_typed_observation"],1)
        self.assertNotIn("12.5",json.dumps(out))

class MatrixCLITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()/"private";private_directory(self.root)
        self.cfg_root=self.root/"demo";h.init(self.cfg_root)
        cfg=json.loads((self.cfg_root/"config.json").read_text(encoding="utf-8"))
        server=HTTPServer(("127.0.0.1",0),h.Handler)
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        host=f"127.0.0.1:{server.server_port}";cfg["allowed_hosts"]=[host]
        self.gateway=h.Gateway(cfg,self.cfg_root);server.gateway=self.gateway
        self.gateway.backend.set=MagicMock()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.url=f"http://{host}/mcp"
        self.script=Path(c.__file__).resolve()

    def run_cli(self,*args):
        return subprocess.run([sys.executable,str(self.script),*map(str,args)],capture_output=True,text=True,timeout=20)

    def test_actual_demo_audit_pipeline(self):
        report=subprocess.run([sys.executable,str(Path(t.__file__).resolve()),"--url",self.url,
                               "--token-file",str(self.cfg_root/"read.token"),"--json","audit","--limit","5"],
                              capture_output=True,text=True,timeout=20)
        self.assertEqual(report.returncode,0,report.stderr)
        path=self.root/"audit.json";write_private_new(path,report.stdout)
        result=self.run_cli("--audit",path)
        self.assertEqual(result.returncode,0,result.stderr)
        out=json.loads(result.stdout)
        self.assertTrue(out["simulation"])
        self.assertTrue(out["complete_for_enrolled_scope"])
        self.assertEqual(out["audited_devices"],len(json.loads(report.stdout)["devices"]))
        self.assertNotIn("living_room_light",result.stdout)
        self.assertNotIn((self.cfg_root/"read.token").read_text().strip(),result.stdout)
        self.gateway.backend.set.assert_not_called()

    def test_cli_private_files_and_rejection_no_raw_error(self):
        path=self.root/"bad.json";write_private_new(path,'{"error":"PRIVATE_PAYLOAD","error":"x"}')
        result=self.run_cli("--audit",path)
        self.assertEqual(result.returncode,2)
        self.assertNotIn("PRIVATE_PAYLOAD",result.stdout+result.stderr)
        if os.name!="nt":
            path2=self.root/"loose.json";write_private_new(path2,json.dumps(page([record("a")])))
            path2.chmod(0o644)
            self.assertEqual(self.run_cli("--audit",path2).returncode,2)

if __name__=="__main__":
    unittest.main()
