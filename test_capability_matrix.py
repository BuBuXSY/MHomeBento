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

    def test_coverage_review_disjoint_accounting_and_partial_scope(self):
        rows=[record("PRIVATE_ID_1",status="unavailable",values=False),
              record("PRIVATE_ID_2",status="unknown",values=False),
              record("PRIVATE_ID_3",status="unknown",values=False),
              record("PRIVATE_ID_4",status="query_failed",values=False),
              record("PRIVATE_ID_5",channels={"2:1":True,"3:1":False})]
        rows[0]["read_reason"]="directory_reported_offline"
        rows[1]["read_diagnostic_counts"]={"provider_channel_read_error":2}
        rows[1]["provider_failure_reasons"]={"reported_timeout":2}
        rows[2]["read_reason"]="no_verified_property"
        out=c.aggregate([page(rows,total=7)])
        review=out["coverage_review"]
        counts=review["prioritized_row_counts"]
        self.assertEqual(sum(counts.values()),5)
        for expected in ("check_directory_offline","review_provider_timeout",
                         "review_public_spec_or_alias","review_gateway_or_provider_connection","reported_without_counted_issue"):
            self.assertEqual(counts[expected],1)
        self.assertEqual(review["unobserved_matching_rows"],2)
        self.assertFalse(review["scope_complete"])
        self.assertEqual(review["network_calls"],0)
        self.assertNotIn("PRIVATE_ID",json.dumps(out))

    def test_coverage_review_transaction_vs_unclassified(self):
        rows=[record("x"+str(i),status="unavailable",values=False) for i in range(4)]
        for row,failure in zip(rows,("gateway_dependency_incompatible","authorization_unverified","provider_timeout","unclassified")):
            row.update(read_reason="unavailable_or_query_failed",read_failure_category=failure)
        out=c.aggregate([page(rows)])
        counts=out["coverage_review"]["prioritized_row_counts"]
        for k in ("check_gateway_environment","review_owner_authorization","review_provider_timeout","review_unclassified_or_legacy_evidence"):
            self.assertEqual(counts[k],1)
        self.assertEqual(sum(counts.values()),4)

    def test_purifier_typed_receipts_and_old_generic_audit_compatibility(self):
        row={"id":"purifier","kind":"fan","status":"reported","detected_operations":[],
             "currently_verified_operations":[],"read_reason":"reported",
             "read_observation":{"state":"on","attributes":{"filter_life_percent":19,
                                "purifier_fan_level_code":1,"purifier_mode_code":2,"filter_used_hours":300}},
             "read_diagnostic_counts":{"valid_property_value":5,"unverified_numeric_metadata":1},
             "field_diagnostics":{**{k:{"status":"valid_property_value"} for k in (
                 "power_state","filter_life_percent","purifier_fan_level_code","purifier_mode_code","filter_used_hours")},
                 "pm25":{"status":"unverified_numeric_metadata"}}}
        cfg=config("purifier");cfg["devices"][0].update(kind="fan",category="air-purifier",
            model="zhimi.airpurifier.v6",spec_type="urn:miot-spec-v2:device:air-purifier:0000A007:zhimi-v6:1")
        out=c.aggregate([page([row])],cfg)
        props=out["groups"][0]["properties"]
        self.assertEqual(props["power_state"]["reported_typed_observation"],1)
        self.assertEqual(props["filter_life_percent"]["reported_typed_observation"],1)
        self.assertEqual(props["purifier_mode_code"]["reported_typed_observation"],1)
        self.assertEqual(out["coverage_review"]["prioritized_row_counts"]["review_public_spec_or_alias"],1)
        self.assertNotIn("PRIVATE_",json.dumps(out))
        old=dict(row,read_observation={"state":"measurement","attributes":{"humidity":50}},
                 read_diagnostic_counts={"valid_property_value":1},
                 field_diagnostics={"property:relative-humidity":{"status":"valid_property_value"}})
        out=c.aggregate([page([old])],cfg)
        self.assertEqual(out["groups"][0]["properties"]["humidity"]["reported_typed_observation"],1)
        self.assertEqual(out["groups"][0]["properties"]["filter_life_percent"]["not_reported_in_sample"],1)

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

    def test_failure_basis_is_independent_from_primary_reason_receipts(self):
        row=record("private-a",status="unknown",channels={"2:1":None,"3:1":None})
        row["read_reason"]="no_valid_value"
        row["read_diagnostic_counts"]={"provider_channel_read_error":2}
        row["provider_failure_reasons"]={"reported_timeout":1,"unclassified":1}
        row["field_diagnostics"]={
            "switch_channel:2:1":{"status":"provider_channel_read_error","provider_reason":"reported_timeout",
                                  "provider_reason_basis":"exact_named_code"},
            "switch_channel:3:1":{"status":"provider_channel_read_error","provider_reason":"unclassified",
                                  "provider_reason_basis":"named_identity_mismatch"}}
        legacy=record("private-b",status="unknown",values=False)
        legacy["read_diagnostic_counts"]={"provider_property_read_error":1}
        legacy["provider_failure_reasons"]={"unclassified":1}
        p=page([row,legacy])
        out=c.aggregate([p])
        self.assertEqual(out["provider_failure_reason_basis_counts"],{"exact_named_code":1,"named_identity_mismatch":1})
        self.assertEqual(out["provider_failure_reason_basis_coverage"],{"counted_provider_errors":3,"classified_basis_receipts":2,"without_basis":1})
        group=out["groups"][0];field=group["properties"]["switch_channel:2:1"]
        self.assertEqual(group["provider_failure_reason_basis_coverage"],out["provider_failure_reason_basis_coverage"])
        self.assertEqual(field["field_provider_failure_reason_basis_counts"],{"exact_named_code":1})
        self.assertEqual(field["field_provider_failure_reason_basis_coverage"],{"counted_provider_errors":1,"classified_basis_receipts":1,"without_basis":0})
        self.assertEqual(out["receipt_reconciliation"]["provider_errors_total"],3)
        bad=copy.deepcopy(p);bad["devices"][0]["field_diagnostics"]["switch_channel:2:1"]["provider_reason_basis"]="private raw response"
        with self.assertRaises(c.MatrixError):c.aggregate([bad])
        bad=copy.deepcopy(p);bad["devices"][0]["field_diagnostics"]["switch_channel:3:1"]["provider_reason_basis"]="exact_named_code"
        with self.assertRaises(c.MatrixError):c.aggregate([bad])
        no_basis=copy.deepcopy(p)
        for v in no_basis["devices"][0]["field_diagnostics"].values():del v["provider_reason_basis"]
        self.assertEqual(c.aggregate([no_basis])["provider_failure_reason_basis_coverage"],
                         {"counted_provider_errors":3,"classified_basis_receipts":0,"without_basis":3})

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

class ComparisonTests(unittest.TestCase):
    def private_config(self,*ids):
        cfg=config(*ids)
        cfg["community_home_id"]="SECRET_HOME_INTERNAL"
        for i,d in enumerate(cfg["devices"]):
            d["community_did"]="SECRET_DID_"+d["id"]
            d["allowed_ops"]=[]
        return cfg

    def channel_row(self,ident,outcome):
        if outcome=="offline":
            row=record(ident,status="unavailable",values=False)
            row["read_reason"]="directory_reported_offline"
            return row
        if outcome=="whole_timeout":
            row=record(ident,status="unavailable",values=False)
            row.update(read_reason="unavailable_or_query_failed",read_failure_category="provider_timeout")
            return row
        if outcome=="unverified":
            row=record(ident,status="unknown",values=False)
            row["read_reason"]="no_verified_property"
            return row
        good=outcome=="valid"
        row=record(ident,status="reported" if good else "unknown",
                   channels={"2:1":True if good else None,"3:1":False})
        row["read_reason"]="reported" if good else "no_valid_value"
        row["read_diagnostic_counts"]={"valid_channel_value":2 if good else 1}
        a={"status":"valid_channel_value"}
        if not good:
            row["read_diagnostic_counts"]["provider_channel_read_error"]=1
            row["provider_failure_reasons"]={"reported_timeout":1}
            a={"status":"provider_channel_read_error","provider_reason":"reported_timeout"}
        row["field_diagnostics"]={"switch_channel:2:1":a,"switch_channel:3:1":{"status":"valid_channel_value"}}
        return row

    def test_cohort_deltas_default_never_claim_same_device(self):
        previous=page([self.channel_row("previous-private-id","timeout"),self.channel_row("another-private-id","offline")])
        current=page([self.channel_row("unrelated-private-id","timeout"),self.channel_row("yet-another-id","valid")])
        cfg_a=self.private_config("previous-private-id","another-private-id")
        cfg_b=self.private_config("unrelated-private-id","yet-another-id")
        # Same public model/version/field, completely different private IDs.
        with patch("community_backend.MijiaProvider",side_effect=AssertionError("provider call forbidden")), \
             patch("community_backend.public_spec_metadata",side_effect=AssertionError("network call forbidden")):
            out=c.compare([previous],[current],cfg_a,cfg_b)
        self.assertTrue(out["both_complete_for_enrolled_scope"])
        self.assertEqual(out["comparison_basis"],"cohort_counts_only_no_same_device_correspondence")
        self.assertIsNone(out["exact_sampled_comparison"])
        self.assertEqual(out["status_count_delta"],{"query_failed":0,"reported":1,"unavailable":-1,"unknown":0})
        cohort=out["cohorts"][0]
        self.assertEqual(cohort["model"],MODEL)
        self.assertEqual(cohort["spec_version"],1)
        self.assertEqual(cohort["timeout_classification"],"timeouts_observed_in_both_snapshots")
        self.assertEqual(cohort["timeout_fields"]["switch_channel:2:1"]["current"]["timeout_receipts"],1)
        self.assertEqual(cohort["current_follow_up"]["unknown_rows"],1)
        serialized=json.dumps(out)
        for raw in ("previous-private-id","another-private-id","unrelated-private-id","yet-another-id","SECRET_HOME_INTERNAL","SECRET_DID_","PRIVATE_VALUE","PRIVATE_ROOM","SECRET_AUTH_DIR",SPEC):
            self.assertNotIn(raw,serialized)

    def test_exact_sampled_transitions_are_separate_from_cohort_counts(self):
        ids=("persistent","now_valid","not_resampled","offline_recovers","whole_timeout")
        previous=page([self.channel_row(ident,outcome) for ident,outcome in zip(ids,("timeout","timeout","timeout","offline","whole_timeout"))])
        current=page([self.channel_row(ident,outcome) for ident,outcome in zip(ids,("timeout","valid","unverified","valid","valid"))])
        cfg=self.private_config(*ids)
        out=c.compare([previous],[current],cfg,cfg,match_same_enrollment=True)
        exact=out["exact_sampled_comparison"]
        self.assertEqual(exact["matched_sampled_rows"],5)
        self.assertEqual(exact["reported_after_unknown_rows"],1)
        self.assertEqual(exact["reported_after_unavailable_rows"],2)
        self.assertEqual(exact["reported_after_explicit_directory_offline_rows"],1)
        self.assertEqual(exact["whole_read_timeout_then_reported_rows"],1)
        self.assertEqual(exact["timeout_field_transitions"]["switch_channel:2:1"],{
            "timeout_in_both_exact_fields":1,
            "timeout_then_valid_receipt":1,
            "prior_timeout_field_not_resampled":1})
        self.assertEqual(sum(exact["status_transitions"].values()),5)
        self.assertEqual(exact["groups"][0]["matched_sampled_rows"],5)
        self.assertEqual(exact["groups"][0]["spec_version"],1)
        self.assertNotIn("SECRET_DID",json.dumps(out))
        self.assertNotIn('"now_valid"',json.dumps(out))

    def test_partial_changed_version_or_binding_never_becomes_recovered_match(self):
        ids=("changed","steady","previous-only","current-only")
        cfg_a=self.private_config(*ids);cfg_b=copy.deepcopy(cfg_a)
        cfg_b["devices"][0]["spec_type"]=SPEC.replace(":1:",":2:")
        cfg_b["devices"][1]["community_did"]="SECRET_NEW_DID"
        # Independent partial pages, exact same layout cannot imply same device.
        previous=page([self.channel_row("changed","timeout"),self.channel_row("steady","offline"),
                       self.channel_row("previous-only","timeout")],offset=0,total=4,limit=3)
        current=page([self.channel_row("changed","valid"),self.channel_row("steady","valid"),
                      self.channel_row("current-only","unverified")],offset=0,total=4,limit=3)
        out=c.compare([previous],[current],cfg_a,cfg_b,match_same_enrollment=True)
        exact=out["exact_sampled_comparison"]
        self.assertFalse(out["both_complete_for_enrolled_scope"])
        self.assertEqual(exact["matched_sampled_rows"],0)
        self.assertEqual(exact["common_id_changed_or_unverifiable_binding_rows"],2)
        self.assertEqual(exact["previous_only_sampled_rows"],1)
        self.assertEqual(exact["current_only_sampled_rows"],1)
        self.assertEqual(exact["reported_after_explicit_directory_offline_rows"],0)
        self.assertEqual(exact["timeout_field_transitions"],{})
        self.assertEqual({g["spec_version"] for g in out["cohorts"]},{1,2})
        version2=next(g for g in out["cohorts"] if g["spec_version"]==2)
        self.assertIsNone(version2["previous"])
        self.assertIsNone(version2["status_count_delta"])
        # Gateway version changes are flagged even when same public cohort.
        current["version"]="0.11.1"
        out=c.compare([previous],[current],cfg_a,cfg_b)
        self.assertTrue(out["gateway_version_changed"])

    def test_matching_requires_both_explicit_identity_configs_and_unique_dids(self):
        p=page([self.channel_row("a","timeout"),self.channel_row("b","valid")])
        cfg=self.private_config("a","b")
        for edit in (lambda x:x.update(community_home_id="different-home"),
                     lambda x:x["devices"][1].update(community_did=x["devices"][0]["community_did"]),
                     lambda x:x["devices"][0].update(allowed_ops=["power"]),
                     lambda x:x["devices"].append(dict(x["devices"][0],id="extra",community_did="different"))):
            other=copy.deepcopy(cfg);edit(other)
            with self.assertRaises(c.MatrixError):c.compare([p],[p],cfg,other,match_same_enrollment=True)
        with self.assertRaises(c.MatrixError):c.compare([p],[p],match_same_enrollment=True)
        with self.assertRaises(c.MatrixError):c.compare([p],[p],cfg,None)
        # A model/spec mismatch alone cannot substantiate exact stable matching.
        bad=copy.deepcopy(cfg);bad["devices"][0]["model"]="other.switch.model"
        exact=c.compare([p],[p],bad,bad,match_same_enrollment=True)["exact_sampled_comparison"]
        self.assertEqual(exact["matched_sampled_rows"],1)
        self.assertEqual(exact["common_id_changed_or_unverifiable_binding_rows"],1)

    def test_comparison_rejects_adversarial_rows_and_backend_mismatch(self):
        p=page([self.channel_row("a","timeout")]);q=copy.deepcopy(p)
        q["devices"][0]["field_diagnostics"]["switch_channel:2:1"]["provider_reason"]="PRIVATE_RAW"
        with self.assertRaises(c.MatrixError):c.compare([p],[q])
        q=copy.deepcopy(p);q["counts"]["reported"]=1
        with self.assertRaises(c.MatrixError):c.compare([p],[q])
        q=copy.deepcopy(p);q["control_commands_sent"]=1
        with self.assertRaises(c.MatrixError):c.compare([p],[q])
        demo=page([{"id":"a","kind":"switch","status":"reported","detected_operations":[],"currently_verified_operations":[]}],backend="demo")
        with self.assertRaises(c.MatrixError):c.compare([p],[demo])

    def test_exact_spec_version_groups_do_not_mix_channel_counts(self):
        cfg=self.private_config("a","b")
        cfg["devices"][1]["spec_type"]=SPEC.replace(":1:",":2:")
        out=c.aggregate([page([self.channel_row("a","valid"),self.channel_row("b","timeout")])],cfg)
        self.assertEqual(len(out["groups"]),2)
        versions={g["spec_version"]:g for g in out["groups"]}
        self.assertEqual(versions[1]["channel_receipt_counts"]["provider_error"],0)
        self.assertEqual(versions[2]["channel_receipt_counts"]["provider_error"],1)
        self.assertNotIn(SPEC,json.dumps(out))


class AppParityTests(unittest.TestCase):
    def switch_fixture(self):
        cfg={"backend":"community_cloud","allow_writes":False,"community_home_id":"PRIVATE_SWITCH_HOME",
             "devices":[]}
        for ident,kind,category,model,slug in (
            ("switch_single","switch","switch","test.switch.single","test-single"),
            ("switch_multi","switch","switch","test.switch.multi","test-multi"),
            ("switch_partial","switch","switch","test.switch.multi","test-multi"),
            ("switch_outlet","switch","outlet","test.outlet.plug","test-plug"),
            ("switch_light","light","light","test.light.a","test-a"),
        ):
            cfg["devices"].append({"id":ident,"kind":kind,"category":category,"model":model,
                "spec_type":f"urn:miot-spec-v2:device:{category}:0000A001:{slug}:1",
                "community_did":"PRIVATE_DID_"+ident,"allowed_ops":[],"name":"PRIVATE_NAME"})
        def power(ident,kind):
            return {"id":ident,"kind":kind,"status":"reported","read_reason":"reported",
                    "read_observation":{"state":"on","attributes":{}},
                    "read_diagnostic_counts":{"valid_property_value":1},
                    "field_diagnostics":{"property:on":{"status":"valid_property_value"}},
                    "detected_operations":[],"currently_verified_operations":[]}
        comparator=ComparisonTests()
        rows=[power("switch_single","switch"),comparator.channel_row("switch_multi","valid"),
              comparator.channel_row("switch_partial","timeout"),power("switch_outlet","switch"),
              power("switch_light","light")]
        return cfg,page(rows)

    def test_mixed_switch_checklist_and_exact_receipt_evidence(self):
        cfg,p=self.switch_fixture()
        matrix,roster,_=c.app_owner_context([p],cfg)
        blank=c.app_worksheet(matrix,roster)
        self.assertEqual(blank["schema_version"],1)
        self.assertEqual(len(blank["devices"]),5)
        self.assertTrue(all(x["app_device_status"]=="unreviewed" and
                        all(v=="unreviewed" for v in x["features"].values()) for x in blank["devices"]))
        sw=next(x for x in blank["devices"] if x["id"]=="switch_multi")
        # Existing v1 worksheet prompts and binding shape remain compatible.
        self.assertEqual(set(sw["features"]),{"power_read","multiple_channel_states_read",
                                               "power_control","multiple_channel_controls"})
        self.assertEqual(set(sw),{"id",*c.APP_GROUP_KEYS,"local_binding_receipt","app_device_status","features"})
        sheet=self.owner_sheet(p,cfg)
        sheet["app_inventory_review_complete"]=True
        with patch("community_backend.MijiaProvider",side_effect=AssertionError("provider")), \
             patch("community_backend.public_spec_metadata",side_effect=AssertionError("network")), \
             patch("mhomebento.Gateway",side_effect=AssertionError("gateway")):
            report=c.app_parity([p],cfg,sheet)
        self.assertEqual(report["app_feature_profile_counts"],{"light":1,"switch":4})
        self.assertTrue(report["app_inventory_review_complete"])
        self.assertTrue(report["audit_complete_for_enrolled_scope"])
        self.assertTrue(report["owner_app_all_confirmed_features_reviewed"])
        groups={g["model"]:g["features"] for g in report["groups"]}
        single=groups["test.switch.single"]
        multi=groups["test.switch.multi"]
        outlet=groups["test.outlet.plug"]
        self.assertEqual(single["power_read"]["gateway_evidence_counts"],{"typed_observation_reported":1})
        self.assertEqual(single["multiple_channel_states_read"]["gateway_evidence_counts"],
                         {"multiple_channel_mapping_not_established":1})
        self.assertEqual(multi["multiple_channel_states_read"]["gateway_evidence_counts"],
                         {"typed_observation_reported":1,"partial_typed_observation":1})
        self.assertEqual(multi["power_read"]["gateway_evidence_counts"],
                         {"device_wide_power_not_established_by_channel_receipts":2})
        self.assertEqual(outlet["multiple_channel_states_read"]["gateway_evidence_counts"],
                         {"read_not_implemented_in_current_community_gateway":1})
        for feature in ("power_control","multiple_channel_controls"):
            self.assertEqual(multi[feature]["gateway_evidence_counts"],{"control_not_implemented":2})
            self.assertEqual(multi[feature]["current_read_token_verified_control_rows"],0)
        encoded=json.dumps(report)
        for text in ("switch_single","switch_multi","switch_partial","switch_outlet","PRIVATE_SWITCH_HOME",
                     "PRIVATE_DID","PRIVATE_NAME","switch_channel:2:1","switch_channel:3:1","left_switch","right_switch","middle_switch"):
            self.assertNotIn(text,encoded)
        self.assertFalse(report["physical_verification"])
        self.assertEqual(report["control_commands_sent"],0)

    def test_multichannel_requires_multiple_exact_receipts(self):
        cfg,p=self.switch_fixture()
        sheet=self.owner_sheet(p,cfg)
        old=copy.deepcopy(p)
        row=old["devices"][1]
        row.pop("field_diagnostics")
        report=c.app_parity([old],cfg,sheet)
        f=report["features"]["multiple_channel_states_read"]["gateway_evidence_counts"]
        self.assertEqual(f["channel_observation_without_complete_receipts"],1)
        self.assertNotIn("typed_observation_reported",f)
        single=copy.deepcopy(p)
        row=single["devices"][1]
        row["read_observation"]["attributes"]["switch_channel_states"]={"2:1":False}
        row["field_diagnostics"].pop("switch_channel:3:1")
        row["read_diagnostic_counts"]={"valid_channel_value":1}
        report=c.app_parity([single],cfg,sheet)
        f=report["features"]["multiple_channel_states_read"]["gateway_evidence_counts"]
        self.assertEqual(f["multiple_channel_mapping_not_established"],2)
        self.assertNotIn("typed_observation_reported",f)
        # Exact receipts alone (a --values-less audit) are not typed samples.
        no_values=copy.deepcopy(p)
        no_values["devices"][1].pop("read_observation")
        report=c.app_parity([no_values],cfg,sheet)
        f=report["features"]["multiple_channel_states_read"]["gateway_evidence_counts"]
        self.assertEqual(f["valid_receipt_without_typed_observation"],1)

    def test_switch_checklist_rejects_cross_scope_stale_and_tampering(self):
        cfg,p=self.switch_fixture()
        sheet=self.owner_sheet(p,cfg)
        scoped=page(p["devices"][:4])
        scoped["enrolled_total"]=5
        with self.assertRaisesRegex(c.AppChecklistError,"app_audit_scope_mismatch"):
            c.app_parity([scoped],cfg,sheet)
        for edit in (lambda x:x.update(community_home_id="OTHER_HOME"),
                     lambda x:x["devices"][1].update(community_did="OTHER_DID"),
                     lambda x:x["devices"][1].update(spec_type=x["devices"][1]["spec_type"].replace(":1",":2"))):
            stale=copy.deepcopy(cfg);edit(stale)
            with self.assertRaisesRegex(c.AppChecklistError,"app_worksheet_stale_or_invalid"):
                c.app_parity([p],stale,sheet)
        for edit in (lambda x:x["devices"][0]["features"].update(left_switch_control="visible_in_app"),
                     lambda x:x["devices"][0].update(app_feature_profile="sensor"),
                     lambda x:x["devices"][0].update(local_binding_receipt="0"*64)):
            bad=copy.deepcopy(sheet);edit(bad)
            with self.assertRaisesRegex(c.AppChecklistError,"app_worksheet_stale_or_invalid"):
                c.app_parity([p],cfg,bad)
        duplicate=copy.deepcopy(cfg)
        duplicate["devices"][1]["community_did"]=duplicate["devices"][0]["community_did"]
        with self.assertRaisesRegex(c.AppChecklistError,"app_enrollment_binding_invalid"):
            c.app_owner_context([p],duplicate)
        bad=copy.deepcopy(cfg)
        bad["devices"][1]["category"]="PRIVATE_UNSUPPORTED_CATEGORY"
        with self.assertRaisesRegex(c.AppChecklistError,"app_enrollment_category_kind_mismatch"):
            c.app_owner_context([p],bad)
        bad=copy.deepcopy(cfg)
        bad["devices"][1]["kind"]="PRIVATE_UNSUPPORTED_KIND"
        with self.assertRaisesRegex(c.AppChecklistError,"app_enrollment_kind_unsupported"):
            c.app_owner_context([p],bad)
        broken=copy.deepcopy(p)
        broken["counts"]["reported"]=99
        with self.assertRaisesRegex(c.AppChecklistError,"app_audit_or_enrollment_invalid"):
            c.app_owner_context([broken],cfg)

    def community_fixture(self):
        cfg={"backend":"community_cloud","allow_writes":False,"community_home_id":"PRIVATE_HOUSEHOLD",
             "community_state_dir":"/PRIVATE_AUTH_FOLDER","devices":[]}
        for ident,kind,category,model,slug in (
            ("private_ac","climate","air-conditioner","xiaomi.aircondition.ac1","xiaomi-ac1"),
            ("private_cover","cover","curtain","lumi.curtain.c1","lumi-c1"),
            ("private_purifier","fan","air-purifier","zhimi.airpurifier.v6","zhimi-v6"),
            ("private_vacuum","vacuum","vacuum","roborock.vacuum.s1","roborock-s1"),
            ("private_unknown","climate","air-conditioner","xiaomi.aircondition.ac1","xiaomi-ac1"),
        ):
            cfg["devices"].append({"id":ident,"kind":kind,"category":category,"model":model,
                "spec_type":f"urn:miot-spec-v2:device:{category}:0000A001:{slug}:2",
                "community_did":"PRIVATE_DID_"+ident,"allowed_ops":[],"room":"PRIVATE_ROOM","name":"PRIVATE_NAME"})
        rows=[
            {"id":"private_ac","kind":"climate","status":"reported","read_reason":"reported",
             "read_observation":{"state":"on","attributes":{"temperature":23,"target_temperature":25}},
             "read_diagnostic_counts":{"valid_property_value":3,"provider_property_read_error":1},
             "provider_failure_reasons":{"reported_timeout":1},
             "field_diagnostics":{"property:on":{"status":"valid_property_value"},"property:temperature":{"status":"valid_property_value"},
                 "property:target-temperature":{"status":"valid_property_value"},
                 "property:relative-humidity":{"status":"provider_property_read_error","provider_reason":"reported_timeout"}}},
            {"id":"private_cover","kind":"cover","status":"reported","read_reason":"reported",
             # Valid old sanitized receipt without a value in this audit.
             "read_diagnostic_counts":{"valid_property_value":1},"field_diagnostics":{"property:current-position":{"status":"valid_property_value"}}},
            {"id":"private_purifier","kind":"fan","status":"unavailable","read_reason":"directory_reported_offline"},
            {"id":"private_vacuum","kind":"vacuum","status":"unknown","read_reason":"no_verified_property",
             "read_diagnostic_counts":{"missing_or_ambiguous_property":1},
             "field_diagnostics":{"property:battery-level":{"status":"missing_or_ambiguous_property"}}},
        ]
        for row in rows:row.update(detected_operations=[],currently_verified_operations=[])
        return cfg,page(rows,offset=0,total=5,limit=4)

    def owner_sheet(self,p,cfg):
        matrix,roster,_=c.app_owner_context([p],cfg)
        sheet=c.app_worksheet(matrix,roster)
        sheet["owner_attested_same_household_and_enrollment"]=True
        for row in sheet["devices"]:
            row["app_device_status"]="identity_uncertain" if row["id"]=="private_unknown" else "confirmed_same_device"
            if row["app_device_status"]=="confirmed_same_device":
                row["features"]={f:"visible_in_app" for f in row["features"]}
        return sheet

    def test_purifier_app_fan_read_is_raw_code_not_percentage(self):
        cfg,p=self.community_fixture()
        row=p["devices"][2]
        row.update(status="reported",read_reason="reported",
                   read_observation={"state":"measurement","attributes":{"purifier_fan_level_code":2}},
                   read_diagnostic_counts={"valid_property_value":1},
                   field_diagnostics={"purifier_fan_level_code":{"status":"valid_property_value"}})
        p["counts"]={k:sum(r["status"]==k for r in p["devices"]) for k in c.STATUS}
        sheet=self.owner_sheet(p,cfg)
        summary,private=c.review_worklist([p],cfg,sheet)
        item=next(x for x in private["devices"] if x["id"]=="private_purifier")
        self.assertEqual(item["app_visible_read_evidence"]["fan_speed_read"],"raw_level_code_reported_not_percentage")
        self.assertEqual(summary["app_visible_read_evidence_counts"]["raw_level_code_reported_not_percentage"],1)
        bad=copy.deepcopy(p);bad["devices"][2]["read_observation"]["attributes"]["purifier_fan_level_code"]=True
        with self.assertRaises(c.MatrixError):
            c.aggregate([bad],cfg)
        legacy=copy.deepcopy(p);legacy["devices"][2].pop("field_diagnostics")
        report=c.app_parity([legacy],cfg,sheet)
        purifier=next(g for g in report["groups"] if g["app_feature_profile"]=="air-purifier")
        self.assertEqual(purifier["features"]["fan_speed_read"]["gateway_evidence_counts"],
                         {"raw_level_observation_without_exact_receipt":1})

    def test_purifier_exact_offline_enum_recheck_and_unknown_revision(self):
        cfg,p=self.community_fixture()
        device=cfg["devices"][2]
        device["spec_type"]=c.PURIFIER_EXACT_SPEC[3]
        row=p["devices"][2]
        row.update(status="reported",read_reason="reported",
                   read_observation={"state":"measurement","attributes":{
                       "purifier_fan_level_code":2,"purifier_mode_code":0}},
                   read_diagnostic_counts={"valid_property_value":2},
                   field_diagnostics={f:{"status":"valid_property_value"} for f in c.PURIFIER_ENUM_NAMES})
        p["counts"]={k:sum(r["status"]==k for r in p["devices"]) for k in c.STATUS}
        sheet=self.owner_sheet(p,cfg)
        with patch("community_backend.public_spec_metadata",side_effect=AssertionError("no upstream")), \
             patch("community_backend.MijiaProvider",side_effect=AssertionError("no provider")):
            matrix=c.aggregate([p],cfg)
            self.assertEqual(matrix["purifier_enum_recheck_counts"],{"exact_public_spec_enum_rechecked":2})
            summary,private=c.review_worklist([p],cfg,sheet)
            entry=next(e for e in private["devices"] if e["id"]=="private_purifier")
            self.assertEqual(entry["purifier_enum_recheck"],{f:"exact_public_spec_enum_rechecked" for f in c.PURIFIER_ENUM_NAMES})
            self.assertEqual(summary["purifier_enum_recheck_counts"],matrix["purifier_enum_recheck_counts"])
            self.assertEqual(c.app_parity([p],cfg,sheet)["purifier_enum_recheck_counts"],matrix["purifier_enum_recheck_counts"])
            # No config, a different version, or a different URN are shape-only;
            # never promote by model name or category alone.
            self.assertEqual(c.aggregate([p])["purifier_enum_recheck_counts"],{"shape_only_spec_not_rechecked":2})
            for urn in (c.PURIFIER_EXACT_SPEC[3][:-1]+"2",c.PURIFIER_EXACT_SPEC[3].replace("0000A007","0000A001")):
                other=copy.deepcopy(cfg);other["devices"][2]["spec_type"]=urn
                self.assertEqual(c.aggregate([p],other)["purifier_enum_recheck_counts"],{"shape_only_spec_not_rechecked":2})
            for field in c.PURIFIER_ENUM_NAMES:
                for code in (99,-1,3,True,2.0,65536,-65537):
                    for legacy in (False,True):
                        bad=copy.deepcopy(p)
                        bad["devices"][2]["read_observation"]["attributes"][field]=code
                        if legacy:bad["devices"][2].pop("field_diagnostics")
                        with self.subTest(field=field,code=code,legacy=legacy), self.assertRaises(c.MatrixError):
                            c.aggregate([bad],cfg)
            unknown=copy.deepcopy(cfg);unknown["devices"][2]["spec_type"]=c.PURIFIER_EXACT_SPEC[3][:-1]+"2"
            shape_only=copy.deepcopy(p)
            shape_only["devices"][2]["read_observation"]["attributes"]["purifier_fan_level_code"]=99
            self.assertEqual(c.aggregate([shape_only],unknown)["purifier_enum_recheck_counts"],{"shape_only_spec_not_rechecked":2})
            for code in (0,1,2):
                good=copy.deepcopy(p)
                good["devices"][2]["read_observation"]["attributes"]={f:code for f in c.PURIFIER_ENUM_NAMES}
                self.assertEqual(c.aggregate([good],cfg)["purifier_enum_recheck_counts"],{"exact_public_spec_enum_rechecked":2})

    def test_review_progress_separates_feature_and_device_counts(self):
        cfg,p=self.community_fixture()
        sheet=self.owner_sheet(p,cfg)
        ac=next(r for r in sheet["devices"] if r["id"]=="private_ac")
        feature=next(iter(ac["features"]))
        ac["features"][feature]="unreviewed"
        cover=next(r for r in sheet["devices"] if r["id"]=="private_cover")
        cover["app_device_status"]="not_found_in_app"
        cover["features"]={f:"unreviewed" for f in cover["features"]}
        summary,private=c.review_worklist([p],cfg,sheet)
        self.assertEqual(summary["owner_app_review_progress_counts"],
            {"confirmed_features_pending":1,"confirmed_features_reviewed":2,"identity_uncertain":1,"not_found_in_app":1})
        self.assertEqual(summary["owner_app_confirmed_feature_counts"]["unreviewed"],1)
        expected=sum(len(r["features"]) for r in sheet["devices"] if r["app_device_status"]=="confirmed_same_device")
        self.assertEqual(sum(summary["owner_app_confirmed_feature_counts"].values()),expected)
        self.assertEqual(sum(summary["owner_app_review_progress_counts"].values()),5)
        self.assertEqual(next(r for r in private["devices"] if r["id"]=="private_ac")["app_review_progress"],"confirmed_features_pending")
        no_sheet,_=c.review_worklist([p],cfg)
        self.assertEqual(no_sheet["owner_app_review_progress_counts"],{"worksheet_not_supplied":5})
        self.assertEqual(sum(no_sheet["owner_app_confirmed_feature_counts"].values()),0)

    def test_review_worklist_prioritizes_exact_rows_without_values(self):
        cfg,p=self.community_fixture()
        sheet=self.owner_sheet(p,cfg)
        with patch("community_backend.MijiaProvider",side_effect=AssertionError("no provider")), \
             patch("community_backend.public_spec_metadata",side_effect=AssertionError("no live spec")), \
             patch("mhomebento.Gateway",side_effect=AssertionError("no gateway")):
            summary,private=c.review_worklist([p],cfg,sheet)
        self.assertEqual(summary["enrolled_rows"],5)
        self.assertEqual(summary["audited_rows"],4)
        self.assertEqual(sum(summary["next_check_counts"].values()),5)
        self.assertFalse(summary["audit_complete_for_enrolled_scope"])
        self.assertEqual([x["next_check"] for x in private["devices"]],
                         ["check_directory_offline","review_provider_timeout","review_public_spec_or_alias",
                          "collect_typed_sample_when_authorized","not_sampled"])
        timeout=private["devices"][1]
        self.assertEqual(timeout["field_issues"]["property:relative-humidity"]["provider_reason"],"reported_timeout")
        self.assertEqual(timeout["app_visible_read_evidence"]["humidity_read"],"provider_field_read_error")
        self.assertEqual(timeout["app_visible_control_evidence"]["cooling_temperature_control"],"backend_strictly_read_only")
        self.assertEqual(summary["owner_app_device_review_counts"],{"confirmed_same_device":4,"identity_uncertain":1})
        self.assertEqual(summary["network_calls"],0)
        self.assertEqual(summary["control_commands_sent"],0)
        self.assertNotIn("private_",json.dumps(summary).replace("private_device_review_worklist_created",""))
        for secret in ("PRIVATE_DID","PRIVATE_ROOM","PRIVATE_NAME","PRIVATE_AUTH_FOLDER","PRIVATE_HOUSEHOLD","binding_salt","local_binding_receipt","read_observation"):
            self.assertNotIn(secret,json.dumps(private))
        empty_summary,empty_private=c.review_worklist([p],cfg)
        self.assertEqual(empty_summary["owner_app_device_review_counts"],{"worksheet_not_supplied":5})
        self.assertEqual(empty_summary["app_visible_read_evidence_counts"],{})
        self.assertTrue(all(not x["app_visible_read_evidence"] for x in empty_private["devices"]))
        stale=copy.deepcopy(cfg)
        stale["devices"][0]["community_did"]="DifferentDID"
        with self.assertRaisesRegex(c.AppChecklistError,"app_worksheet_stale_or_invalid"):
            c.review_worklist([p],stale,sheet)

    def test_app_parity_partial_evidence_priority_appliances(self):
        cfg,p=self.community_fixture()
        with patch("community_backend.MijiaProvider",side_effect=AssertionError("no provider allowed")), \
             patch("community_backend.public_spec_metadata",side_effect=AssertionError("no online spec allowed")), \
             patch("mhomebento.Gateway",side_effect=AssertionError("no live gateway allowed")):
            sheet=self.owner_sheet(p,cfg)
            report=c.app_parity([p],cfg,sheet)
        self.assertFalse(report["app_inventory_review_complete"])
        self.assertIsNone(report["owner_reported_app_inventory_total"])
        self.assertFalse(report["audit_complete_for_enrolled_scope"])
        self.assertEqual(report["owner_app_confirmed_rows"],4)
        self.assertEqual(report["gateway_device_status_counts"],{"reported":2,"unavailable":1,"unknown":1,"not_sampled":1})
        by_profile={g["app_feature_profile"]:g for g in report["groups"]}
        ac=by_profile["climate"]["features"]
        self.assertEqual(ac["room_temperature_read"]["app_visibility_gateway_cross_counts"],
                         {"visible_in_app":{"typed_observation_reported":1},"unreviewed":{"property_not_sampled":1}})
        self.assertEqual(ac["humidity_read"]["gateway_evidence_counts"],{"provider_field_read_error":1,"property_not_sampled":1})
        self.assertEqual(ac["cooling_temperature_control"]["gateway_evidence_counts"],{"backend_strictly_read_only":2})
        self.assertEqual(ac["hvac_mode_read"]["gateway_evidence_counts"],{"read_not_implemented_in_current_community_gateway":2})
        cover=by_profile["cover"]["features"]
        self.assertEqual(cover["position_read"]["gateway_evidence_counts"],{"valid_receipt_without_typed_observation":1})
        self.assertEqual(cover["position_control"]["gateway_evidence_counts"],{"control_not_implemented":1})
        purifier=by_profile["air-purifier"]["features"]
        self.assertEqual(purifier["pm25_read"]["gateway_evidence_counts"],{"gateway_unavailable":1})
        vacuum=by_profile["vacuum"]["features"]
        self.assertEqual(vacuum["battery_read"]["gateway_evidence_counts"],{"metadata_excluded_or_ambiguous":1})
        self.assertEqual(vacuum["map_display"]["gateway_evidence_counts"],{"read_not_implemented_in_current_community_gateway":1})
        for group in report["groups"]:
            self.assertEqual(group["spec_version"],2)
            for f in group["features"].values():
                self.assertEqual(sum(f["owner_app_visibility_counts"].values()),sum(f["gateway_evidence_counts"].values()))
                self.assertEqual(f["current_read_token_verified_control_rows"],0)
                self.assertEqual(f["physically_verified_rows"],0)
        serialized=json.dumps(report)
        for private in ("private_ac","private_cover","private_purifier","private_vacuum","private_unknown",
                        "PRIVATE_DID","PRIVATE_ROOM","PRIVATE_NAME","PRIVATE_AUTH_FOLDER","PRIVATE_HOUSEHOLD","0000A001"):
            self.assertNotIn(private,serialized)
        self.assertEqual(report["control_commands_sent"],0)
        self.assertFalse(report["physical_verification"])

    def test_checklist_attestation_inventory_and_adversarial_input(self):
        cfg,p=self.community_fixture();sheet=self.owner_sheet(p,cfg)
        for edit in (
            lambda x:x.update(owner_attested_same_household_and_enrollment=False),
            lambda x:x.update(app_inventory_review_complete=True), # unresolved identity
            lambda x:x["devices"][0].update(id="PRIVATE_WRONG_DEVICE"),
            lambda x:x["devices"][0].update(model="not.same.model"),
            lambda x:x["devices"][0].update(spec_version=True),
            lambda x:x["devices"][0]["features"].update(external_url="PRIVATE_TOKEN"),
            lambda x:x["devices"][0].update(device_state="on"),
            lambda x:x["devices"][0]["features"].update(power_read="on"),
            lambda x:x.update(app_only_kind_counts={"private arbitrary category":1}),
            lambda x:x.update(app_only_kind_counts={"climate":True}),
        ):
            bad=copy.deepcopy(sheet);edit(bad)
            with self.assertRaises(c.MatrixError):c.app_parity([p],cfg,bad)
        sheet["app_inventory_review_complete"]=True
        sheet["app_only_kind_counts"]={"air_purifier":2}
        for r in sheet["devices"]:
            if r["id"]=="private_unknown":r["app_device_status"]="not_found_in_app"
        report=c.app_parity([p],cfg,sheet)
        self.assertTrue(report["app_inventory_review_complete"])
        self.assertEqual(report["owner_reported_app_inventory_total"],6)
        self.assertFalse(report["audit_complete_for_enrolled_scope"])
        self.assertEqual(report["owner_app_confirmed_rows"],4)
        stale=copy.deepcopy(cfg);stale["devices"][0]["spec_type"]=stale["devices"][0]["spec_type"].replace(":2",":3")
        with self.assertRaises(c.MatrixError):c.app_parity([p],stale,sheet)
        reused=copy.deepcopy(cfg);reused["devices"][0]["community_did"]="PRIVATE_NEW_DID"
        with self.assertRaises(c.MatrixError):c.app_parity([p],reused,sheet)
        tampered=copy.deepcopy(sheet);tampered["devices"][0]["local_binding_receipt"]="0"*64
        with self.assertRaises(c.MatrixError):c.app_parity([p],cfg,tampered)
        serialized=json.dumps(report)
        self.assertNotIn(sheet["binding_salt"],serialized)
        for row in sheet["devices"]:self.assertNotIn(row["local_binding_receipt"],serialized)
        duplicate=copy.deepcopy(cfg);duplicate["devices"][1]["community_did"]=duplicate["devices"][0]["community_did"]
        with self.assertRaises(c.MatrixError):c.app_parity([p],duplicate,sheet)

    def test_permission_config_not_live_access_and_simulation(self):
        cfg={"backend":"demo","allow_writes":True,"devices":[{"id":"lamp","kind":"light","allowed_ops":["power"]}]}
        p=page([{"id":"lamp","kind":"light","status":"reported","detected_operations":["power","brightness"],
                 "currently_verified_operations":[]}],backend="demo")
        sheet=self.owner_sheet(p,cfg)
        out=c.app_parity([p],cfg,sheet)
        self.assertTrue(out["simulation"])
        f=out["features"]
        self.assertEqual(f["power_read"]["gateway_evidence_counts"],{"property_detail_not_audited_for_backend":1})
        self.assertEqual(f["power_control"]["gateway_evidence_counts"],{"operation_detected_in_sample":1})
        self.assertEqual(f["power_control"]["owner_config_permission_counts"],{"configured_allowlisted_global_writes_enabled_unverified":1})
        self.assertEqual(f["brightness_control"]["owner_config_permission_counts"],{"not_allowlisted_in_owner_config":1})
        self.assertEqual(f["power_control"]["current_read_token_verified_control_rows"],0)
        self.assertFalse(out["physical_verification"])
        cfg["allow_writes"]=False
        with self.assertRaises(c.MatrixError):c.app_parity([p],cfg,sheet)
        sheet=self.owner_sheet(p,cfg)
        out=c.app_parity([p],cfg,sheet)
        self.assertEqual(out["features"]["power_control"]["owner_config_permission_counts"],{"configured_allowlisted_global_writes_disabled":1})
        wrong=copy.deepcopy(p);wrong["devices"][0]["currently_verified_operations"]=["power"]
        with self.assertRaises(c.MatrixError):c.app_parity([wrong],cfg,sheet)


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

    def test_cli_snapshot_comparison_private_inputs_and_exit_codes(self):
        # Existing private audit format, no live gateway dependency.
        fixtures=ComparisonTests()
        a=page([fixtures.channel_row("PRIVATE_COMPARE_ID","timeout")])
        b=page([fixtures.channel_row("PRIVATE_COMPARE_ID","valid")])
        cfg=fixtures.private_config("PRIVATE_COMPARE_ID")
        obj=[("old-page.json",a),("new-page.json",b),("cfg.json",cfg)]
        for name,data in obj:write_private_new(self.root/name,json.dumps(data))
        old,new,conf=(self.root/name for name,_ in obj)
        result=self.run_cli("--audit",new,"--previous-audit",old,
                            "--community-config",conf,"--previous-community-config",conf,
                            "--match-same-enrollment")
        self.assertEqual(result.returncode,1,result.stderr)
        out=json.loads(result.stdout)
        self.assertEqual(out["exact_sampled_comparison"]["timeout_field_transitions"]["switch_channel:2:1"],{"timeout_then_valid_receipt":1})
        self.assertNotIn("PRIVATE_COMPARE_ID",result.stdout+result.stderr)
        self.assertNotIn("SECRET_DID_",result.stdout+result.stderr)
        self.assertEqual(self.run_cli("--audit",new,"--previous-audit",new).returncode,2)
        self.assertEqual(self.run_cli("--audit",new,"--match-same-enrollment").returncode,2)
        self.assertEqual(self.run_cli("--audit",new,"--previous-audit",old,"--community-config",conf).returncode,2)
        malformed=copy.deepcopy(a)
        malformed["devices"][0]["field_diagnostics"]["switch_channel:2:1"]["provider_reason"]="PRIVATE_RAW_REASON"
        bad=self.root/"bad-previous.json";write_private_new(bad,json.dumps(malformed))
        refused=self.run_cli("--audit",new,"--previous-audit",bad)
        self.assertEqual(refused.returncode,2)
        self.assertNotIn("PRIVATE_RAW_REASON",refused.stdout+refused.stderr)
        if os.name!="nt":
            old.chmod(0o644)
            self.assertEqual(self.run_cli("--audit",new,"--previous-audit",old).returncode,2)
        self.gateway.backend.set.assert_not_called()


    def test_review_worklist_cli_private_new_and_no_overwrite(self):
        fixture=AppParityTests();cfg,p=fixture.community_fixture()
        conf=self.root/"work-owner.json";audit=self.root/"work-audit.json";sheet=self.root/"work-sheet.json"
        for path,obj in ((conf,cfg),(audit,p),(sheet,fixture.owner_sheet(p,cfg))):
            write_private_new(path,json.dumps(obj))
        plan=self.root/"worklist.json"
        args=("--audit",audit,"--app-owner-config",conf,"--new-review-worklist",plan,
              "--review-app-checklist",sheet)
        result=self.run_cli(*args)
        self.assertEqual(result.returncode,0,result.stderr)
        summary=json.loads(result.stdout)
        self.assertEqual(summary["next_check_counts"]["review_provider_timeout"],1)
        self.assertEqual(summary["next_check_counts"]["not_sampled"],1)
        self.assertNotIn("private_ac",result.stdout+result.stderr)
        self.assertNotIn(str(plan),result.stdout+result.stderr)
        private=plan.read_text(encoding="utf-8")
        self.assertIn("private_ac",private)
        self.assertNotIn("PRIVATE_DID",private)
        self.assertNotIn("PRIVATE_NAME",private)
        if os.name!="nt":self.assertEqual(plan.stat().st_mode&0o077,0)
        self.assertEqual(self.run_cli(*args).returncode,2)
        self.assertEqual(plan.read_text(encoding="utf-8"),private)
        self.assertEqual(self.run_cli("--audit",audit,"--review-app-checklist",sheet).returncode,2)
        self.assertEqual(self.run_cli("--audit",audit,"--app-owner-config",conf,"--new-review-worklist",sheet).returncode,2)
        self.gateway.backend.set.assert_not_called()

    def test_exact_enum_cli_refusal_does_not_create_worklist(self):
        fixture=AppParityTests();cfg,p=fixture.community_fixture()
        cfg["devices"][2]["spec_type"]=c.PURIFIER_EXACT_SPEC[3]
        row=p["devices"][2]
        row.update(status="reported",read_reason="reported",
                   read_observation={"state":"measurement","attributes":{"purifier_fan_level_code":99}},
                   read_diagnostic_counts={"valid_property_value":1},
                   field_diagnostics={"purifier_fan_level_code":{"status":"valid_property_value"}})
        p["counts"]={k:sum(r["status"]==k for r in p["devices"]) for k in c.STATUS}
        conf=self.root/"enum-owner.json";audit=self.root/"enum-audit.json"
        for path,obj in ((conf,cfg),(audit,p)):
            write_private_new(path,json.dumps(obj))
        plan=self.root/"enum-worklist.json"
        before=audit.read_bytes()
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--new-review-worklist",plan)
        self.assertEqual(result.returncode,2)
        self.assertFalse(plan.exists())
        self.assertEqual(audit.read_bytes(),before)
        for secret in ("PRIVATE_DID","private_purifier",str(plan),str(audit)):
            self.assertNotIn(secret,result.stdout+result.stderr)
        self.gateway.backend.set.assert_not_called()

    def test_app_checklist_cli_private_template_and_aggregate(self):
        fixture=AppParityTests()
        cfg,p=fixture.community_fixture()
        conf=self.root/"app-owner-config.json";write_private_new(conf,json.dumps(cfg))
        audit=self.root/"app-audit.json";write_private_new(audit,json.dumps(p))
        sheet_path=self.root/"blank-app-sheet.json"
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--new-app-checklist",sheet_path)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotIn("private_ac",result.stdout+result.stderr)
        self.assertNotIn(str(sheet_path),result.stdout)
        private=sheet_path.read_text(encoding="utf-8")
        self.assertIn("private_ac",private)
        self.assertNotIn("PRIVATE_DID",private)
        self.assertNotIn("PRIVATE_NAME",private)
        self.assertNotIn("PRIVATE_AUTH_FOLDER",private)
        blank=json.loads(private)
        self.assertNotIn(blank["binding_salt"],result.stdout+result.stderr)
        self.assertNotIn(blank["devices"][0]["local_binding_receipt"],result.stdout+result.stderr)
        if os.name!="nt":self.assertEqual(sheet_path.stat().st_mode&0o077,0)
        self.assertEqual(self.run_cli("--audit",audit,"--app-owner-config",conf,"--new-app-checklist",sheet_path).returncode,2)
        self.assertEqual(sheet_path.read_text(encoding="utf-8"),private)
        reviewed=self.root/"reviewed-app-sheet.json"
        write_private_new(reviewed,json.dumps(fixture.owner_sheet(p,cfg)))
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--app-checklist",reviewed)
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertEqual(json.loads(result.stdout)["owner_app_confirmed_rows"],4)
        self.assertNotIn("private_ac",result.stdout+result.stderr)
        bad=self.root/"invalid-app-sheet.json"
        corrupted=fixture.owner_sheet(p,cfg);corrupted["devices"][0]["features"]["PRIVATE_ARBITRARY_FIELD"]="visible_in_app"
        write_private_new(bad,json.dumps(corrupted))
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--app-checklist",bad)
        self.assertEqual(result.returncode,2)
        self.assertNotIn("PRIVATE_ARBITRARY_FIELD",result.stdout+result.stderr)
        if os.name!="nt":
            reviewed.chmod(0o644)
            self.assertEqual(self.run_cli("--audit",audit,"--app-owner-config",conf,"--app-checklist",reviewed).returncode,2)
        self.gateway.backend.set.assert_not_called()

    def test_app_checklist_cli_mixed_switch_and_safe_scope_errors(self):
        fixture=AppParityTests()
        cfg,p=fixture.switch_fixture()
        conf=self.root/"switch-owner.json";write_private_new(conf,json.dumps(cfg))
        audit=self.root/"switch-audit.json";write_private_new(audit,json.dumps(p))
        sheet_path=self.root/"switch-checklist.json"
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--new-app-checklist",sheet_path)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)["app_feature_profile_counts"],{"light":1,"switch":4})
        blank=json.loads(sheet_path.read_text(encoding="utf-8"))
        self.assertEqual(len(blank["devices"]),5)
        reviewed=self.root/"switch-reviewed.json"
        sheet=fixture.owner_sheet(p,cfg);sheet["app_inventory_review_complete"]=True
        write_private_new(reviewed,json.dumps(sheet))
        result=self.run_cli("--audit",audit,"--app-owner-config",conf,"--app-checklist",reviewed)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)["owner_app_confirmed_rows"],5)
        # Report is reviewed/coverage complete, not physical or capability parity.
        self.assertFalse(json.loads(result.stdout)["physical_verification"])
        scoped=page(p["devices"][:4]);scoped["enrolled_total"]=5
        bad_audit=self.root/"switch-scoped.json";write_private_new(bad_audit,json.dumps(scoped))
        refused_path=self.root/"switch-refused.json"
        result=self.run_cli("--audit",bad_audit,"--app-owner-config",conf,"--new-app-checklist",refused_path)
        self.assertEqual(result.returncode,2)
        self.assertIn("app_audit_scope_mismatch",result.stderr)
        self.assertNotIn("PRIVATE",result.stdout+result.stderr)
        self.assertFalse(refused_path.exists())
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
