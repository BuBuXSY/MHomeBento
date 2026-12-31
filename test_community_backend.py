import asyncio
import builtins
import importlib.util
from importlib import metadata
import json
import os
import tempfile
from pathlib import Path
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from community_backend import (
    BridgeError, MijiaProvider, candidate_rows, catalog_coverage, decode_json_result, check_identity,
    check_community_mcp_runtime,
)

HOME = "owner-home"
LIGHT = {
    "home_id": HOME, "did":"lamp_1", "model":"yeelink.light.abc",
    "spec_type":"urn:miot-spec-v2:device:light:0000A001:yeelink-lamp4:1",
    "name":"客厅灯", "room":"客厅", "isOnline":True,
}

SPEC = {"spec_type":LIGHT["spec_type"],"properties":[{"name":"on","type":"bool","rw":"r","method":{"siid":2,"piid":1}}]}

class CommunityTests(unittest.TestCase):
    def provider(self, reply):
        p = object.__new__(MijiaProvider)
        p.home = HOME
        p._lock = threading.RLock()
        p.call = Mock(side_effect=reply)
        p._private = Mock()
        # Keep step-validation unit tests independent from transport. Actual
        # stdio lifecycle and exact call sequencing are tested separately.
        def drive_steps(steps):
            result=None
            try:
                while True:
                    try:
                        name,args=steps.send(result)
                    except StopIteration as done:
                        return done.value
                    p._validate_call(name,args)
                    result=p.call(name,args)
            finally:
                steps.close()
        p._read_transaction=lambda d:drive_steps(p._read_steps(d))
        async def fake_session(steps,timeout):
            self.assertEqual(timeout,90)
            return drive_steps(steps)
        p._session_steps=fake_session
        return p

    def test_read_failure_scope_and_categories(self):
        from cloud_bridge import bridge_failure_category, BRIDGE_FAILURE_CATEGORIES
        for error,expected in [
            (TimeoutError("PRIVATE TOKEN"),"provider_timeout"),
            (ConnectionError("PRIVATE TOKEN"),"provider_unreachable"),
            (ValueError("authorization expired PRIVATE TOKEN"),"unclassified"),
            (BridgeError("fixed local error","provider_read_failed"),"provider_read_failed"),
            (BridgeError("fixed local error","PRIVATE TOKEN"),"unclassified"),
            (ExceptionGroup("PRIVATE TOKEN",[ExceptionGroup("nested",[TimeoutError("PRIVATE TOKEN")])]),"provider_timeout"),
            (ExceptionGroup("PRIVATE TOKEN",[TimeoutError("PRIVATE TOKEN"),ConnectionError("PRIVATE TOKEN")]),"unclassified"),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(bridge_failure_category(error),expected)
                self.assertIn(bridge_failure_category(error),BRIDGE_FAILURE_CATEGORIES)
                p=self.provider([error])
                with self.assertRaises(BridgeError) as caught:
                    p.read(candidate_rows([LIGHT],HOME)[0])
                self.assertEqual(caught.exception.category,expected)
                self.assertNotIn("PRIVATE TOKEN",str(caught.exception))
                self.assertEqual(p.call.call_count,1)
        p=self.provider([])
        p._private.side_effect=BridgeError("Local auth unavailable","authorization_unverified")
        with self.assertRaises(BridgeError) as caught:
            p.read_many([candidate_rows([LIGHT],HOME)[0]])
        self.assertEqual(caught.exception.category,"authorization_unverified")
        p.call.assert_not_called()

    def test_runtime_preflight_missing_wrong_version_and_import_failure(self):
        for reply,expected in [(metadata.PackageNotFoundError("PRIVATE"),"gateway_dependency_missing"),
                               ("2.4.1","gateway_dependency_incompatible")]:
            with self.subTest(expected=expected), patch("cloud_bridge.metadata.version",
                    side_effect=reply if isinstance(reply,Exception) else None,
                    return_value=reply if isinstance(reply,str) else None), \
                    patch("subprocess.run") as spawn, patch("community_backend.verify_private") as private:
                with self.assertRaises(BridgeError) as caught:
                    check_community_mcp_runtime()
                self.assertEqual(caught.exception.category,expected)
                self.assertNotIn("PRIVATE",str(caught.exception))
                spawn.assert_not_called();private.assert_not_called()
        original=builtins.__import__
        def import_missing(name,*args,**kwargs):
            if name=="mcp":raise ImportError("PRIVATE dependency path")
            return original(name,*args,**kwargs)
        with patch("cloud_bridge.metadata.version",return_value="1.29.0"), \
                patch("builtins.__import__",side_effect=import_missing):
            with self.assertRaises(BridgeError) as caught:
                check_community_mcp_runtime()
        self.assertEqual(caught.exception.category,"gateway_dependency_missing")
        self.assertNotIn("PRIVATE",str(caught.exception))

    @unittest.skipUnless(importlib.util.find_spec("mcp"),"optional gateway SDK unavailable")
    def test_runtime_preflight_actual_and_shadowed_tool_contract(self):
        # Actual installed test venv: purely local model/API construction.
        with patch("subprocess.run") as spawn,patch("community_backend.verify_private") as private:
            self.assertIsNone(check_community_mcp_runtime())
            spawn.assert_not_called();private.assert_not_called()
        # Local metadata says pinned, but the imported Tool contract differs.
        with patch("mcp.types.Tool",return_value=SimpleNamespace(input_schema={})):
            with self.assertRaises(BridgeError) as caught:
                check_community_mcp_runtime()
        self.assertEqual(caught.exception.category,"gateway_dependency_incompatible")

    def test_catalog_exact_home_and_supported_category(self):
        other = dict(LIGHT, home_id="another")
        lock = dict(LIGHT, did="lock",
            spec_type="urn:miot-spec-v2:device:door-lock:0000A069:test:1")
        rows=candidate_rows([LIGHT,other,lock],HOME)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["community_did"],"lamp_1")
        self.assertEqual(rows[0]["allowed_ops"],[])
        self.assertTrue(rows[0]["id"].startswith("community_"))

    def test_coverage_accounts_for_exclusions_without_exporting_private_fields(self):
        lock = dict(LIGHT, did="secret_lock", name="Private Door", spec_type="urn:miot-spec-v2:device:door-lock:0000A069:test:1")
        rows, report = catalog_coverage([LIGHT, lock, dict(LIGHT,home_id="other"), dict(LIGHT,home_id=None), dict(LIGHT,did="/invalid"), None],HOME)
        self.assertEqual(len(rows),1)
        self.assertEqual(report["counts"]["invalid_identity"],1)
        self.assertEqual(report["returned_rows"],6)
        self.assertEqual(sum(report["counts"].values()),6)
        self.assertEqual(report["counts"]["unsupported_category"],1)
        self.assertEqual(report["unsupported_categories"],{"door-lock":1})
        self.assertEqual(report["unsupported_models"],{"yeelink.light.abc":1})
        self.assertEqual(report["counts"]["outside_selected_home"],1)
        self.assertEqual(report["counts"]["unknown_home"],1)
        self.assertEqual(report["counts"]["invalid_row"],1)
        self.assertFalse(report["physical_verification"])
        self.assertNotIn("secret_lock",str(report))
        self.assertNotIn("Private Door",str(report))
        self.assertNotIn("lamp_1",str(report))
        self.assertNotIn(HOME,str(report))

    def test_coverage_duplicate_including_unsupported_refused(self):
        duplicate = dict(LIGHT,spec_type="urn:miot-spec-v2:device:door-lock:0000A069:test:1")
        with self.assertRaises(BridgeError):
            catalog_coverage([LIGHT,duplicate],HOME)

    def test_inventory_one_catalog_call(self):
        p=self.provider([[LIGHT]])
        rows,report=p.inventory()
        self.assertEqual(len(rows),1)
        self.assertEqual(report["counts"]["supported_candidates"],1)
        self.assertNotIn("_online",rows[0])
        p.call.assert_called_once_with("list_devices",{"home_id":HOME})

    def test_coverage_one_catalog_call(self):
        p=self.provider([[LIGHT]])
        self.assertEqual(p.coverage()["counts"]["supported_candidates"],1)
        p.call.assert_called_once_with("list_devices",{"home_id":HOME})

    def test_duplicate_identity_is_not_accepted(self):
        with self.assertRaises(BridgeError):
            candidate_rows([LIGHT,LIGHT],HOME)

    def test_read_revalidates(self):
        p=self.provider([[LIGHT],SPEC,{"on":True,"brightness":10,"temperature":"not a fact"}])
        d=candidate_rows([LIGHT],HOME)[0]
        state=p.read(d)
        self.assertEqual(state["state"],"on")
        self.assertEqual(state["attributes"],{})
        self.assertEqual(p.call.call_args_list[-1].args[1]["did"], "lamp_1")

    def test_model_change_fails_before_read(self):
        p=self.provider([[dict(LIGHT,model="yeelink.light.new")]])
        with self.assertRaises(BridgeError):
            p.read(candidate_rows([LIGHT],HOME)[0])
        self.assertEqual(p.call.call_count,1)

    def test_offline_no_property_call(self):
        p=self.provider([[dict(LIGHT,isOnline=False)]])
        self.assertEqual(p.read(candidate_rows([LIGHT],HOME)[0])["state"],"unavailable")
        self.assertEqual(p.call.call_count,1)

    def test_directory_availability_reason_does_not_infer_physical_state(self):
        for raw,reason in [(False,"directory_reported_offline"),(None,"directory_online_unknown"),("false","directory_online_unknown")]:
            p=self.provider([[dict(LIGHT,isOnline=raw)]])
            r=p.read(candidate_rows([LIGHT],HOME)[0])
            self.assertEqual(r["state"],"unavailable")
            self.assertEqual(r["read_diagnostics"]["reason"],reason)
            self.assertEqual(p.call.call_count,1)

    def test_unsupported_ownership_not_inferred_and_write_rejected(self):
        p=self.provider([])
        d=candidate_rows([LIGHT],HOME)[0]
        with self.assertRaises(BridgeError):
            p.set(d,"power",True)
        p.call.assert_not_called()
        with self.assertRaises(BridgeError):
            check_identity(dict(d,allowed_ops=["power"]))

    def test_login_and_speaker_never_exposed(self):
        p=object.__new__(MijiaProvider)
        for name in ("login","login_status","run_speaker_command","set_device_property","run_scene"):
            with self.assertRaises(BridgeError):
                p.call(name,{})

    def test_new_independent_categories_only_read_candidates(self):
        cats={"switch":"switch","outlet":"switch","night-light":"light","occupancy-sensor":"binary_sensor","magnet-sensor":"binary_sensor","motion-sensor":"binary_sensor","television":"media_player"}
        inputs=[dict(LIGHT,did=f"dev{i}",spec_type=f"urn:miot-spec-v2:device:{cat}:0000A001:test:1") for i,cat in enumerate(cats)]
        inputs.append(dict(LIGHT,did="excluded",spec_type="urn:miot-spec-v2:device:camera:0000A001:test:1"))
        rows,report=catalog_coverage(inputs,HOME)
        self.assertEqual({r["category"]:r["kind"] for r in rows},cats)
        self.assertEqual(report["counts"]["unsupported_category"],1)
        self.assertTrue(all(r["allowed_ops"]==[] for r in rows))
        import mhomebento as gateway
        for r in rows:
            check_identity(r)
            self.assertIn(r["kind"],gateway.DOMAINS)

    def test_appliance_exact_public_service_and_typed_receipts(self):
        for category,service,extra,expected in [
            ("airer","airer",("current-position",3,"uint",None,None,[0,1,2],2),"airer_position_code"),
            ("pet-drinking-fountain","filter",("filter-left-time",3,"uint","days",[0,30,1],None,12),"filter_remaining_days"),
            ("water-dispenser","water-dispenser",("temperature",5,"uint","celsius",[0,100,1],None,42),"temperature"),
        ]:
            with self.subTest(category=category):
                row=dict(LIGHT,spec_type=f"urn:miot-spec-v2:device:{category}:0000A001:public-test:1")
                d=candidate_rows([row],HOME)[0]
                self.assertEqual(d["kind"],"sensor");self.assertEqual(d["allowed_ops"],[])
                name,pid,fmt,unit,bounds,enum,value=extra
                vl=[{"value":v,"description":"public code"} for v in enum] if enum else None
                p1={"name":name,"method":{"siid":2,"piid":pid},"rw":"r","type":fmt,"range":bounds,"value-list":vl}
                public={"service":service,"property":name,"siid":2,"piid":pid,"format":"uint8","unit":unit,"range":bounds,"values":vl}
                unrelated={"name":"on","method":{"siid":4,"piid":1},"rw":"rw","type":"bool"}
                spec={"spec_type":row["spec_type"],"properties":[p1,unrelated]}
                p=self.provider([[row],spec,{name:value,"on":True}])
                with patch("community_backend.public_spec_metadata",return_value=[public]):
                    state=p.read(d)
                self.assertEqual(state["state"],"measurement");self.assertEqual(state["attributes"],{expected:value})
                self.assertEqual(p.call.call_args.args[1]["prop_names"],[name])
                self.assertEqual(state["read_diagnostics"]["counts"]["valid_property_value"],1)
                for bad in (dict(public,service="other"),dict(public,piid=99)):
                    p=self.provider([[row],spec])
                    with patch("community_backend.public_spec_metadata",return_value=[bad]):
                        self.assertEqual(p.read(d)["state"],"unknown")
                    self.assertEqual(p.call.call_count,2)
                with self.assertRaises(BridgeError):p.set(d,"power",True)

    def test_appliance_values_error_privacy_and_strict_enum(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:airer:0000A00D:public-test:1")
        d=candidate_rows([row],HOME)[0]
        vl=[{"value":0},{"value":1}]
        props=[{"name":key,"rw":"r","type":"uint","method":{"siid":2,"piid":pid},"value-list":vl}
               for key,pid in [("fault",1),("status",2),("current-position",3)]]
        pub=[{"service":"airer","property":q["name"],"siid":2,"piid":q["method"]["piid"],"format":"uint8","values":vl} for q in props]
        spec={"spec_type":row["spec_type"],"properties":props}
        p=self.provider([[row],spec,{"fault":"<读取失败: secret account data>","status":None,"current-position":True}])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            result=p.read(d)
        self.assertEqual(result["state"],"unknown")
        counts=result["read_diagnostics"]["counts"]
        self.assertEqual(counts["provider_property_read_error"],1)
        self.assertEqual(counts["null_property_value"],1)
        self.assertEqual(counts["invalid_property_value"],1)
        self.assertNotIn("secret account data",json.dumps(result))
        p=self.provider([[row],dict(spec,properties=props+[dict(props[0],name="fault-4")]),{"status":8}])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            result=p.read(d)
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(result["read_diagnostics"]["counts"]["missing_property_value"],1)
        self.assertNotIn("fault",p.call.call_args.args[1]["prop_names"])

    def test_single_property_read_failure_classified_without_raw_detail(self):
        p=self.provider([[LIGHT],SPEC,{"on":"<读取失败: private token>"}])
        r=p.read(candidate_rows([LIGHT],HOME)[0])
        self.assertEqual(r["state"],"unknown")
        diag=r["read_diagnostics"]
        self.assertEqual(diag["counts"]["provider_property_read_error"],1)
        self.assertEqual(diag["field_diagnostics"],{
            "property:on":{"status":"provider_property_read_error","provider_reason":"unclassified",
                           "provider_reason_basis":"malformed_or_unsupported_envelope"},
            "property:brightness":{"status":"missing_or_ambiguous_property"},
            "property:color-temperature":{"status":"missing_or_ambiguous_property"}})
        self.assertNotIn("private token",json.dumps(r))

    def test_ordinary_fields_reconcile_exact_property_receipts_and_metadata(self):
        from collections import Counter
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:air-conditioner:0000A001:public:1")
        props=[
            {"name":"on","type":"bool","rw":"r","method":{"siid":2,"piid":1}},
            {"name":"temperature","type":"float","rw":"r","method":{"siid":3,"piid":1},"range":[-40,85,0.1],"unit":"celsius"},
            {"name":"target-temperature","type":"float","rw":"r","method":{"siid":4,"piid":1},"range":[16,32,1],"unit":"celsius"},
        ]
        p=self.provider([[row],{"spec_type":row["spec_type"],"properties":props},{
            "on":True,"temperature":"<读取失败: code: -10006, message: PRIVATE TOKEN>",
            "target-temperature":None,"raw-secret":"PRIVATE TOKEN"}])
        r=p.read(candidate_rows([row],HOME)[0])
        diag=r["read_diagnostics"]
        self.assertEqual(r["state"],"on")
        self.assertEqual(diag["field_diagnostics"],{
            "property:on":{"status":"valid_property_value"},
            "property:temperature":{"status":"provider_property_read_error","provider_reason":"reported_timeout",
                                    "provider_reason_basis":"generic_code"},
            "property:target-temperature":{"status":"null_property_value"},
            "property:relative-humidity":{"status":"missing_or_ambiguous_property"}})
        self.assertEqual(Counter(x["status"] for x in diag["field_diagnostics"].values()),diag["counts"])
        self.assertEqual(diag["provider_failure_reasons"],{"reported_timeout":1})
        self.assertNotIn("PRIVATE TOKEN",json.dumps(r))
        self.assertNotIn("raw-secret",json.dumps(r))

    def test_provider_failure_categories_exact_shape_and_no_private_names(self):
        from community_backend import classify_provider_failure
        label="Private switch room"
        cases=[
            (-704042011,"reported_device_offline"),
            (-704030013,"reported_property_unreadable"),
            (-704053036,"reported_timeout"),
            (-704010000,"reported_authorization_error"),
            (-10007,"reported_device_offline_or_missing"),
            (-704040003,"reported_property_missing"),
            (-987654321,"unclassified"),
        ]
        for code,reason in cases:
            msg=f"<读取失败: 获取设备 '{label}' 的属性 'on-2' 时失败, code: {code}, message: PRIVATE>"
            self.assertEqual(classify_provider_failure(msg,label,"on-2"),reason)
            self.assertEqual(classify_provider_failure(msg,label,"on-3"),"unclassified")
            self.assertEqual(classify_provider_failure(msg,"wrong label","on-2"),"unclassified")
        for arbitrary in ("private code: -704042011", "<读取失败: secret code: -704042011>",
                          "<读取失败: code: -704042011, message: x\nprivate>",
                          "<读取失败: code: -704042011, message: x><payload>",
                          "<读取失败: code: -704042011, message: "+"X"*512+">"):
            self.assertEqual(classify_provider_failure(arbitrary,label,"on-2"),"unclassified")
        self.assertEqual(classify_provider_failure("<读取失败: code: -10005, message: PRIVATE>",label,"on-2"),"reported_permission_denied")

    def test_documented_read_code_categories_with_bounded_evidence_bases(self):
        from community_backend import classify_provider_failure_evidence,PROVIDER_REASON_BASES
        name="PRIVATE DEVICE"
        key="temperature"
        known={
            -10002:"reported_invalid_request_parameters",
            -10003:"reported_insufficient_resources",
            -10004:"reported_internal_error",
            -10040:"reported_invalid_message_format",
            -10050:"reported_invalid_certificate",
            -704040999:"reported_feature_unavailable",
            -704220008:"reported_invalid_id",
            -704220043:"reported_property_value_error",
            -706012043:"reported_property_value_error",
        }
        for code,reason in known.items():
            generic=f"<读取失败: code: {code}, message: PRIVATE>"
            exact=f"<读取失败: 获取设备 '{name}' 的属性 '{key}' 时失败, code: {code}, message: PRIVATE>"
            self.assertEqual(classify_provider_failure_evidence(generic,name,key),(reason,"generic_code"))
            self.assertEqual(classify_provider_failure_evidence(exact,name,key),(reason,"exact_named_code"))
            self.assertEqual(classify_provider_failure_evidence(exact,name,"humidity"),("unclassified","named_identity_mismatch"))
            self.assertEqual(classify_provider_failure_evidence(exact,"WRONG",key),("unclassified","named_identity_mismatch"))
        # The explicit unknown, write/action-only and positive codes do not
        # silently become a cause. In particular HTTP-looking 401 in a raw
        # provider text/code envelope is not authenticated HTTP status.
        for code in (-10000,-987654321,-704030023,-704220035,401,0,-1):
            generic=f"<读取失败: code: {code}, message: PRIVATE>"
            exact=f"<读取失败: 获取设备 '{name}' 的属性 '{key}' 时失败, code: {code}, message: PRIVATE>"
            self.assertEqual(classify_provider_failure_evidence(generic,name,key),("unclassified","generic_unclassified_code"))
            self.assertEqual(classify_provider_failure_evidence(exact,name,key),("unclassified","exact_named_unclassified_code"))
        cases=[
            ("<读取失败: code: -010006, message: PRIVATE>","malformed_or_unsupported_envelope"),
            ("<读取失败: code: +10006, message: PRIVATE>","malformed_or_unsupported_envelope"),
            ("<读取失败: code: -10006, message: private><payload>","malformed_or_unsupported_envelope"),
            ("<读取失败: secret timeout PRIVATE>","malformed_or_unsupported_envelope"),
            ("<读取失败: code: -10006, message: PRIVATE\n>","unsafe_envelope"),
            ("<读取失败: code: -10006, message: PRIVATE\u202e>","unsafe_envelope"),
            ("<读取失败: code: -10006, message: "+"X"*512+">","unsafe_envelope"),
        ]
        for value,basis in cases:
            result=classify_provider_failure_evidence(value,name,key)
            self.assertEqual(result,("unclassified",basis))
            self.assertIn(result[1],PROVIDER_REASON_BASES)
            self.assertNotIn("PRIVATE",str(result))
        self.assertEqual(classify_provider_failure_evidence("<读取失败: code: -10006, message: X>",
                         None,key),("unclassified","binding_unavailable"))

    def test_multichannel_provider_reports_not_physical_state(self):
        row=dict(LIGHT,name="Private apartment",spec_type="urn:miot-spec-v2:device:switch:0000A003:yoohoo-bln32:1:0000C809")
        props=[{"name":f"on-{sid}","type":"bool","rw":"rw","method":{"siid":sid,"piid":1}} for sid in (2,3)]
        pub=[{"service":"switch","property":"on","siid":sid,"piid":1,"format":"bool"} for sid in (2,3)]
        flat={"spec_type":row["spec_type"],"properties":props}
        reply={"on-2":"<读取失败: 获取设备 'Private apartment' 的属性 'on-2' 时失败, code: -704030013, message: PRIVATE>",
               "on-3":"<读取失败: code: -704042011, message: PRIVATE TOKEN>","other":"<读取失败: code: -10006, message: unrelated>"}
        p=self.provider([[row],flat,reply])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(result["attributes"],{"switch_channel_states":{"2:1":None,"3:1":None}})
        self.assertEqual(result["read_diagnostics"]["counts"]["provider_channel_read_error"],2)
        self.assertEqual(result["read_diagnostics"]["provider_failure_reasons"],{"reported_property_unreadable":1,"reported_device_offline":1})
        self.assertEqual(p.call.call_count,3)
        self.assertNotIn("PRIVATE",json.dumps(result))
        self.assertNotIn("Private apartment",json.dumps(result))

    def test_purifier_v6_official_tuple_coverage_and_no_indicator_read(self):
        # Exact public registry specimen zhimi-v6:1; no user data or live device.
        urn="urn:miot-spec-v2:device:air-purifier:0000A007:zhimi-v6:1"
        row=dict(LIGHT,model="zhimi.airpurifier.v6",spec_type=urn)
        codes=[{"value":n} for n in (0,1,2)]
        public=[]; flat=[]
        for service,key,alias,sid,pid,fmt,unit,bounds,values in [
          ("air-purifier","on","on-2",2,1,"bool",None,None,None),
          ("air-purifier","fan-level","fan-level",2,2,"uint8",None,None,codes),
          ("air-purifier","mode","mode",2,3,"uint8",None,None,codes),
          ("environment","relative-humidity","relative-humidity",3,1,"uint8","percentage",[0,100,1],None),
          ("environment","pm2.5-density","pm2.5-density",3,2,"float",None,[0,600,1],None),
          ("environment","temperature","temperature",3,3,"float","celsius",[-40,125,0.1],None),
          ("filter","filter-life-level","filter-life-level",4,1,"uint8","percentage",[0,100,1],None),
          ("filter","filter-used-time","filter-used-time",4,2,"uint16","hours",[0,10000,1],None),
          ("indicator-light","on","on-5",5,1,"bool",None,None,None),
        ]:
            public.append({"service":service,"property":key,"siid":sid,"piid":pid,"format":fmt,
                           "unit":unit,"range":bounds,"values":values})
            flat.append({"name":alias,"type":"uint" if fmt.startswith("uint") else fmt,"rw":"r",
                         "range":bounds,"value-list":values,"method":{"siid":sid,"piid":pid}})
        values={"on-2":True,"on-5":False,"fan-level":1,"mode":2,"relative-humidity":50,
                "pm2.5-density":30,"temperature":21.5,"filter-life-level":19,"filter-used-time":400}
        spec={"spec_type":urn,"properties":flat}
        d=candidate_rows([row],HOME)[0]
        self.assertEqual(d["allowed_ops"],[])
        with patch("community_backend.public_spec_metadata",return_value=public):
            p=self.provider([[row],spec,values]);out=p.read(d)
            self.assertEqual(out["state"],"on")
            self.assertEqual(out["attributes"],{"purifier_fan_level_code":1,"purifier_mode_code":2,
                  "humidity":50,"temperature":21.5,"filter_life_percent":19,"filter_used_hours":400})
            asked=p.call.call_args.args[1]["prop_names"]
            self.assertEqual(set(asked),set(values)-{"on-5","pm2.5-density"})
            self.assertEqual(len(asked),7); self.assertEqual(p.call.call_count,3)
            fields=out["read_diagnostics"]["field_diagnostics"]
            self.assertEqual(fields["pm25"]["status"],"unverified_numeric_metadata")
            self.assertEqual(fields["power_state"]["status"],"valid_property_value")
            from mhome import checked_field_diagnostics,audit_values
            self.assertIsNotNone(checked_field_diagnostics(fields,out["read_diagnostics"]["counts"],{},"fan"))
            self.assertNotIn("on-5",json.dumps(audit_values(out)))
            with self.assertRaises(BridgeError):p.set(d,"power",False)
            # Malformed alias cannot redirect the actual requested tuple; duplicate
            # tuple/name or wrong declared service excludes power.
            for malformed in (flat+[dict(flat[0],name="other")],
                              [dict(flat[0],name="on-5"),*flat[1:]],
                              [dict(flat[0],method={"siid":5,"piid":1}),*flat[1:]]):
                p=self.provider([[row],dict(spec,properties=malformed),values]); bad=p.read(d)
                self.assertEqual(bad["state"],"measurement")
                self.assertNotIn("on-2",p.call.call_args.args[1]["prop_names"])
                self.assertNotIn("on-5",p.call.call_args.args[1]["prop_names"])
            invalid=dict(values,**{"mode":True,"filter-life-level":101,"fan-level":9})
            p=self.provider([[row],spec,invalid]); bad=p.read(d)
            self.assertNotIn("purifier_mode_code",bad["attributes"])
            self.assertNotIn("filter_life_percent",bad["attributes"])
            self.assertNotIn("purifier_fan_level_code",bad["attributes"])
        with patch("community_backend.public_spec_metadata",side_effect=OSError("private")):
            p=self.provider([[row],spec]);out=p.read(d)
            self.assertEqual(out["state"],"unknown")
            self.assertEqual(p.call.call_count,2)
            self.assertNotIn("private",json.dumps(out))

    def test_gateway_only_indicator_and_illumination_observations(self):
        for sid,pid,fmt,key,service,field,val,bounds,unit,codes in [
            (6,6,"uint8","on","indicator-light","gateway_indicator_code",1,None,None,[0,1]),
            (8,1,"uint32","illumination","illumination-sensor","illumination_lux",123,[0,100000,1],"lux",None),
        ]:
            row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:gateway:0000A019:public:1")
            actual=[{"value":v} for v in codes] if codes else None
            prop={"name":key,"type":"uint","rw":"r","method":{"siid":sid,"piid":pid},"value-list":actual,"range":bounds}
            pub={"service":service,"property":key,"siid":sid,"piid":pid,"format":fmt,"values":actual,"range":bounds,"unit":unit}
            unapproved=[dict(prop,name=name,method={"siid":20+i,"piid":1}) for i,name in enumerate(
                ("ppp-encrypted-password","wifi-ssid","alarm","firmware-revision","brightness"))]
            p=self.provider([[row],{"spec_type":row["spec_type"],"properties":[prop,*unapproved]},{key:val,"alarm":"secret"}])
            d=candidate_rows([row],HOME)[0]
            self.assertEqual(d["kind"],"sensor")
            self.assertEqual(d["allowed_ops"],[])
            with patch("community_backend.public_spec_metadata",return_value=[pub]):
                state=p.read(d)
            self.assertEqual(state["attributes"],{field:val})
            self.assertEqual(state["state"],"measurement")
            p.call.assert_called_with("get_device_properties",{"did":row["did"],"prop_names":[key]})
            with self.assertRaises(BridgeError):p.set(d,"power",True)
            # Same alias bound to a normal light is not gateway indicator data.
            p=self.provider([[row],{"spec_type":row["spec_type"],"properties":[prop,*unapproved]}])
            with patch("community_backend.public_spec_metadata",return_value=[dict(pub,service="light")]):
                result=p.read(d)
            self.assertEqual(result["state"],"unknown")
            self.assertEqual(p.call.call_count,2)
        router=dict(LIGHT,spec_type="urn:miot-spec-v2:device:router:0000A036:public:1")
        self.assertEqual(candidate_rows([router],HOME),[])

    def test_public_gateway_hub1_and_lonink_absence_is_not_timeout(self):
        for model,service,sid,indicator in [("xiaomi-hub1","indicator-light",3,True),("qdhkl-lonink","gateway",2,None)]:
            urn="urn:miot-spec-v2:device:gateway:0000A019:"+model+":1"
            row=dict(LIGHT,spec_type=urn)
            flat={"name":"on","type":"bool","rw":"rw","method":{"siid":sid,"piid":1}}
            pub={"service":service,"property":"on","siid":sid,"piid":1,"format":"bool"}
            replies=[[row],{"spec_type":urn,"properties":[flat]}]
            if indicator is not None:replies.append({"on":indicator})
            p=self.provider(replies)
            with patch("community_backend.public_spec_metadata",return_value=[pub]):
                result=p.read(candidate_rows([row],HOME)[0])
            diagnostics=result["read_diagnostics"]
            self.assertEqual(diagnostics["field_diagnostics"]["illumination_lux"],
                {"status":"missing_or_ambiguous_property","detail":"public_readable_property_not_declared"})
            if indicator is not None:
                self.assertEqual(result["attributes"],{"gateway_indicator_code":True})
                self.assertEqual(diagnostics["field_diagnostics"]["gateway_indicator_code"],{"status":"valid_property_value"})
                self.assertEqual(p.call.call_count,3)
            else:
                self.assertEqual(result["state"],"unknown")
                self.assertEqual(diagnostics["field_diagnostics"]["gateway_indicator_code"]["detail"],"public_readable_property_not_declared")
                self.assertEqual(p.call.call_count,2)
            self.assertEqual(diagnostics["provider_failure_reasons"],{})
        p=self.provider([[row],{"spec_type":urn,"properties":[flat]}])
        with patch("community_backend.public_spec_metadata",side_effect=OSError("PRIVATE")):
            result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["read_diagnostics"]["counts"],{"unverified_appliance_metadata":2})
        self.assertTrue(all(d["detail"]=="public_spec_unavailable" for d in result["read_diagnostics"]["field_diagnostics"].values()))
        self.assertNotIn("PRIVATE",json.dumps(result));self.assertEqual(p.call.call_count,2)

    def test_gateway_exact_mgl03_vendor_collision_never_read(self):
        urn="urn:miot-spec-v2:device:gateway:0000A019:lumi-mgl03:1"
        row=dict(LIGHT,spec_type=urn)
        vals=[{"value":0},{"value":1}]
        on={"name":"on","type":"uint","rw":"rw","method":{"siid":6,"piid":6},"value-list":vals}
        vendor={"name":"on-off","type":"uint","rw":"rw","method":{"siid":7,"piid":1}}
        pub={"service":"indicator-light","property":"on","siid":6,"piid":6,"format":"uint8","values":vals}
        p=self.provider([[row],{"spec_type":urn,"properties":[on,vendor]},{"on":1}])
        with patch("community_backend.public_spec_metadata",return_value=[pub]):
            result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["attributes"],{"gateway_indicator_code":1})
        p.call.assert_called_with("get_device_properties",{"did":row["did"],"prop_names":["on"]})
        for invalid in (dict(vendor,method={"siid":6,"piid":6}),dict(vendor,name="on-7"),
                        dict(vendor,name="duplicated-other",method={"siid":6,"piid":6})):
            p=self.provider([[row],{"spec_type":urn,"properties":[on,invalid]}])
            with patch("community_backend.public_spec_metadata",return_value=[pub]):
                self.assertEqual(p.read(candidate_rows([row],HOME)[0])["state"],"unknown")
            self.assertEqual(p.call.call_count,2)

    def test_switch_multichannel_ambiguity_not_guessed(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:switch:0000A001:test:1")
        prop=SPEC["properties"][0]
        p=self.provider([[row],{"spec_type":row["spec_type"],"properties":[prop,dict(prop,name="on_3_1")]}])
        result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(p.call.call_count,2)

    def test_multichannel_exact_public_switch_aliases_and_partial(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:switch:0000A003:yoohoo-bln33:1:0000C810")
        props=[{"name":f"on-{sid}","type":"bool","rw":"rw","method":{"siid":sid,"piid":1}} for sid in (2,3,4)]
        pub=[{"service":"switch","property":"on","siid":sid,"piid":1,"format":"bool"} for sid in (2,3,4)]
        flat={"spec_type":row["spec_type"],"properties":props}
        for reply,state,values in [
           ({"on-2":True,"on-3":False,"on-4":True},"measurement",{"2:1":True,"3:1":False,"4:1":True}),
           ({"on-2":True,"on-3":0},"unknown",{"2:1":True,"3:1":None,"4:1":None})]:
            p=self.provider([[row],flat,reply])
            with patch("community_backend.public_spec_metadata",return_value=pub):
                result=p.read(candidate_rows([row],HOME)[0])
            self.assertEqual(result["state"],state)
            self.assertEqual(result["attributes"],{"switch_channel_states":values})
            p.call.assert_called_with("get_device_properties",{"did":row["did"],"prop_names":["on-2","on-3","on-4"]})
        bad_reply={"on-2":"<读取失败: PRIVATE DEVICE DETAIL>","on-3":None}
        p=self.provider([[row],flat,bad_reply])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["state"],"unknown")
        self.assertEqual(result["attributes"]["switch_channel_states"],{"2:1":None,"3:1":None,"4:1":None})
        self.assertEqual(result["read_diagnostics"]["counts"]["provider_channel_read_error"],1)
        self.assertEqual(result["read_diagnostics"]["counts"]["null_channel_value"],1)
        self.assertEqual(result["read_diagnostics"]["counts"]["missing_channel_value"],1)
        self.assertEqual(result["read_diagnostics"]["field_diagnostics"],{
            "switch_channel:2:1":{"status":"provider_channel_read_error","provider_reason":"unclassified",
                                 "provider_reason_basis":"malformed_or_unsupported_envelope"},
            "switch_channel:3:1":{"status":"null_channel_value"},
            "switch_channel:4:1":{"status":"missing_channel_value"}})
        self.assertNotIn("PRIVATE DEVICE DETAIL",json.dumps(result))
        for invalid in [props[:2], [props[0],dict(props[1],name="on-2"),props[2]],
                        [props[0],dict(props[1],method={"siid":4,"piid":1}),props[2]],
                        [props[0],dict(props[1],rw="w"),props[2]]]:
            p=self.provider([[row],dict(flat,properties=invalid)])
            with patch("community_backend.public_spec_metadata",return_value=pub):
                self.assertEqual(p.read(candidate_rows([row],HOME)[0])["state"],"unknown")
            self.assertEqual(p.call.call_count,2)
        p=self.provider([[row],flat])
        with patch("community_backend.public_spec_metadata",return_value=[dict(pub[0],service="fan"),*pub[1:]]):
            self.assertEqual(p.read(candidate_rows([row],HOME)[0])["state"],"unknown")
        self.assertEqual(p.call.call_count,2)

    def compare_fixture(self,sids=(2,3,4)):
        row=dict(LIGHT,did="private_switch",name="PRIVATE ROOM",spec_type="urn:miot-spec-v2:device:switch:0000A003:yoohoo-test:1")
        props=[{"name":f"on-{sid}","type":"bool","rw":"r","method":{"siid":sid,"piid":1}} for sid in sids]
        pub=[{"service":"switch","property":"on","siid":sid,"piid":1,"format":"bool"} for sid in sids]
        return row,{"spec_type":row["spec_type"],"properties":props},pub,candidate_rows([row],HOME)[0]

    def test_explicit_switch_compare_distinguishes_timeout_offline_and_unknown(self):
        row,flat,pub,d=self.compare_fixture()
        grouped={"on-2":"<读取失败: code: -704053036, message: PRIVATE>",
                 "on-3":"<读取失败: code: -704042011, message: PRIVATE>",
                 "on-4":"<读取失败: code: -987654321, message: PRIVATE>",
                 "private-other-key":"PRIVATE"}
        replies=[[row],flat,grouped,[row],flat,{"on-2":True},
                 [row],flat,{"on-3":None},[row],flat,{}]
        p=self.provider(replies)
        with patch("community_backend.public_spec_metadata",return_value=pub):
            report=p.compare_switch_reads(d)
        self.assertTrue(report["comparison_complete"])
        self.assertFalse(report["root_cause_verified"])
        self.assertFalse(report["physical_verification"])
        self.assertEqual(report["control_commands_sent"],0)
        self.assertEqual(report["provider_property_requests"],{"grouped":1,"individual":3})
        self.assertEqual(report["arms"]["grouped"]["provider_failure_reasons"],
                         {"reported_timeout":1,"reported_device_offline":1,"unclassified":1})
        self.assertEqual(report["arms"]["grouped"]["provider_reason_basis_counts"],
                         {"generic_code":2,"generic_unclassified_code":1})
        self.assertEqual(report["arms"]["individual"]["channel_receipt_counts"],
                         {"valid_channel_value":1,"null_channel_value":1,"missing_channel_value":1})
        self.assertEqual(report["comparison"],{"valid_in_both":0,"grouped_only_valid":0,
                         "individual_only_valid":1,"neither_valid":2,"same_status_and_reason":0})
        args=[x.args[1]["prop_names"] for x in p.call.call_args_list if x.args[0]=="get_device_properties"]
        self.assertEqual(args,[["on-2","on-3","on-4"],["on-2"],["on-3"],["on-4"]])
        self.assertEqual(p.call.call_count,12)
        raw=json.dumps(report)
        for private in ("PRIVATE","private_switch","private-other-key",HOME,"attributes","switch_channel_states"):
            self.assertNotIn(private,raw)

    def test_switch_compare_stops_without_request_on_offline_unknown_unverified_or_too_many(self):
        row,flat,pub,d=self.compare_fixture()
        for online,reason in [(False,"directory_reported_offline"),(None,"directory_online_unknown")]:
            p=self.provider([[dict(row,isOnline=online)]])
            out=p.compare_switch_reads(d)
            self.assertEqual(out["reason"],reason)
            self.assertFalse(out["comparison_complete"])
            self.assertEqual(out["provider_property_requests"],{"grouped":0,"individual":0})
            self.assertEqual(p.call.call_count,1)
        for bad_pub,reason in [([],"no_verified_channel_contract"),(OSError("PRIVATE"),"public_spec_unavailable")]:
            p=self.provider([[row],flat])
            with patch("community_backend.public_spec_metadata",
                    side_effect=bad_pub if isinstance(bad_pub,Exception) else None,
                    return_value=bad_pub if isinstance(bad_pub,list) else None):
                out=p.compare_switch_reads(d)
            self.assertEqual(out["reason"],reason)
            self.assertEqual(p.call.call_count,2)
        row,flat,pub,d=self.compare_fixture((2,3,4,5))
        p=self.provider([[row],flat])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            out=p.compare_switch_reads(d)
        self.assertEqual(out["reason"],"channel_count_outside_diagnostic_limit")
        self.assertEqual(p.call.call_count,2)

    def test_switch_compare_stops_on_permission_service_or_transport_failure(self):
        row,flat,pub,d=self.compare_fixture((2,3))
        for code in (-10005,-10020,-10001):
            p=self.provider([[row],flat,{"on-2":f"<读取失败: code: {code}, message: PRIVATE>","on-3":True}])
            with patch("community_backend.public_spec_metadata",return_value=pub):
                out=p.compare_switch_reads(d)
            self.assertFalse(out["comparison_complete"])
            self.assertEqual(out["reason"],"provider_reported_permission_or_service_failure")
            self.assertEqual(p.call.call_count,3)
        p=self.provider([[row],flat,{"on-2":True,"on-3":False},
                         [row],flat,{"on-2":"<读取失败: code: -704010000, message: PRIVATE>"}])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            out=p.compare_switch_reads(d)
        self.assertFalse(out["comparison_complete"])
        self.assertEqual(out["provider_property_requests"],{"grouped":1,"individual":1})
        self.assertEqual(p.call.call_count,6)
        p=self.provider([[row],flat,TimeoutError("PRIVATE")])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            with self.assertRaises(BridgeError) as caught:p.compare_switch_reads(d)
        self.assertEqual(caught.exception.category,"provider_timeout")
        self.assertNotIn("PRIVATE",str(caught.exception))
        self.assertEqual(p.call.call_count,3)

    def test_switch_compare_stops_on_reported_certificate_or_request_restriction(self):
        row,flat,pub,d=self.compare_fixture((2,3))
        for code in (-10002,-10003,-10004,-10040,-10050,-704040999,-704220008,-704220043,-706012043):
            p=self.provider([[row],flat,{"on-2":f"<读取失败: code: {code}, message: PRIVATE>","on-3":True}])
            with patch("community_backend.public_spec_metadata",return_value=pub):
                out=p.compare_switch_reads(d)
            self.assertFalse(out["comparison_complete"])
            self.assertEqual(out["reason"],"provider_reported_request_or_service_restriction")
            self.assertEqual(p.call.call_count,3)
            self.assertEqual(out["provider_property_requests"],{"grouped":1,"individual":0})

    def test_switch_compare_distinguishes_basis_without_changing_status_reason_comparison(self):
        row,flat,pub,d=self.compare_fixture((2,3))
        group={"on-2":"<读取失败: code: -10006, message: PRIVATE>","on-3":False}
        individual={"on-2":f"<读取失败: 获取设备 '{row['name']}' 的属性 'on-2' 时失败, code: -10006, message: PRIVATE>"}
        p=self.provider([[row],flat,group,[row],flat,individual,[row],flat,{"on-3":True}])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            report=p.compare_switch_reads(d)
        self.assertTrue(report["comparison_complete"])
        self.assertFalse(report["root_cause_verified"])
        self.assertEqual(report["comparison"]["same_status_and_reason"],2)
        self.assertEqual(report["arms"]["grouped"]["provider_reason_basis_counts"],{"generic_code":1})
        self.assertEqual(report["arms"]["individual"]["provider_reason_basis_counts"],{"exact_named_code":1})
        self.assertEqual(p.call.call_count,9)
        self.assertNotIn("PRIVATE",json.dumps(report))

    def test_switch_compare_rechecks_exact_contract_before_each_individual(self):
        row,flat,pub,d=self.compare_fixture((2,3))
        group={"on-2":True,"on-3":False}
        changed=dict(flat,properties=[dict(flat["properties"][0],name="on-2-1"),flat["properties"][1]])
        p=self.provider([[row],flat,group,[row],flat,{"on-2":True},[row],changed])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            out=p.compare_switch_reads(d)
        self.assertFalse(out["comparison_complete"])
        self.assertEqual(out["reason"],"verified_channel_contract_changed")
        self.assertEqual(out["provider_property_requests"],{"grouped":1,"individual":1})
        self.assertNotIn("comparison",out)
        self.assertEqual(p.call.call_count,8)
        p=self.provider([[row],flat,group,[dict(row,model="private_changed")]])
        with patch("community_backend.public_spec_metadata",return_value=pub):
            with self.assertRaises(BridgeError) as caught:p.compare_switch_reads(d)
        self.assertEqual(caught.exception.category,"provider_read_failed")
        self.assertEqual(p.call.call_count,4)
        p=self.provider([])
        with self.assertRaises(BridgeError):p.compare_switch_reads(candidate_rows([LIGHT],HOME)[0])
        p.call.assert_not_called()

    def test_night_light_public_measurements_not_on_off(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:night-light:0000A0AB:yeelink-nl1:1")
        props=[{"name":"battery-level","type":"uint","rw":"r","method":{"siid":3,"piid":1},"range":[0,100,1]},
               {"name":"illumination","type":"float","rw":"r","method":{"siid":4,"piid":1},"range":[0,10000,1]}]
        pub=[{"service":"battery","property":"battery-level","siid":3,"piid":1,"format":"uint8","range":[0,100,1],"unit":"percentage"},
             {"service":"illumination-sensor","property":"illumination","siid":4,"piid":1,"format":"float","range":[0,10000,1],"unit":"lux"}]
        p=self.provider([[row],{"spec_type":row["spec_type"],"properties":props},{"battery-level":55,"illumination":7.0}])
        with patch("community_backend.public_spec_metadata",return_value=pub):out=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(out["state"],"measurement");self.assertEqual(out["attributes"],{"battery_level":55,"illumination_lux":7.0})
        # Even a provider-supplied unit is insufficient for these new fields
        # if the public tuple or range disagrees.
        bad=[dict(props[0],unit="percentage",method={"siid":8,"piid":1}),dict(props[1],unit="lux",range=[0,20000,1])]
        p=self.provider([[row],{"spec_type":row["spec_type"],"properties":bad}])
        with patch("community_backend.public_spec_metadata",return_value=pub):out=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(out["state"],"unknown");self.assertEqual(p.call.call_count,2)

    def test_speaker_enum_and_volume_are_measurements_not_power(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:speaker:0000A001:test:1")
        enum={"name":"playing-state","type":"uint","rw":"r","method":{"siid":2,"piid":2},"value-list":[{"value":0,"description":"Idle"},{"value":1,"description":"Playing"}]}
        volume={"name":"volume","type":"uint","rw":"r","method":{"siid":3,"piid":1},"range":[0,100,1],"unit":"percentage"}
        public={"service":"play-control","property":"playing-state","siid":2,"piid":2,"format":"uint8","values":[{"value":0,"description":"Idle"},{"value":1,"description":"Playing"}]}
        p=self.provider([[row],{"spec_type":row["spec_type"],"properties":[enum,volume]},{"playing-state":1,"volume":35}])
        with patch("community_backend.public_spec_metadata",return_value=[public]):
            result=p.read(candidate_rows([row],HOME)[0])
        self.assertEqual(result["state"],"measurement")
        self.assertEqual(result["attributes"],{"playing_state_code":1,"volume_percent":35})

    def test_sensor_enum_must_match_exact_public_values(self):
        row=dict(LIGHT,spec_type="urn:miot-spec-v2:device:magnet-sensor:0000A001:test:1")
        prop={"name":"contact-state","type":"uint","rw":"r","method":{"siid":2,"piid":1},"value-list":[{"value":0},{"value":1}]}
        base={"service":"magnet-sensor","property":"contact-state","siid":2,"piid":1,"format":"uint8","values":[{"value":0},{"value":1}]}
        spec={"spec_type":row["spec_type"],"properties":[prop]}
        for public,value,expected,calls in [(base,1,"measurement",3),(base,True,"unknown",3),(base,99,"unknown",3),(dict(base,piid=2),1,"unknown",2),(dict(base,values=[{"value":1}]),1,"unknown",2)]:
            with self.subTest(public=public,value=value):
                p=self.provider([[row],spec,{"contact-state":value}])
                with patch("community_backend.public_spec_metadata",return_value=[public]):result=p.read(candidate_rows([row],HOME)[0])
                self.assertEqual(result["state"],expected);self.assertEqual(p.call.call_count,calls)
                self.assertEqual(result["attributes"],{"contact_state_code":1} if expected=="measurement" else {})

    def test_provider_result_format(self):
        result=SimpleNamespace(isError=False,structuredContent={"result":'{"on": true}'},content=[])
        self.assertEqual(decode_json_result(result),{"on":True})
        result.structuredContent={"result":"not-json"}
        with self.assertRaises(BridgeError) as caught:decode_json_result(result)
        self.assertEqual(caught.exception.category,"provider_response_invalid")
        result.isError=True
        result.structuredContent={"result":"authorization expired PRIVATE TOKEN"}
        with self.assertRaises(BridgeError) as caught:decode_json_result(result)
        self.assertEqual(caught.exception.category,"provider_read_failed")
        self.assertNotIn("PRIVATE TOKEN",str(caught.exception))

    def test_ambiguous_power_stays_unknown(self):
        duplicate=dict(SPEC["properties"][0],name="on_2_1")
        p=self.provider([[LIGHT],dict(SPEC,properties=SPEC["properties"]+[duplicate])])
        self.assertEqual(p.read(candidate_rows([LIGHT],HOME)[0])["state"],"unknown")
        self.assertEqual(p.call.call_count,2)

    def test_numeric_property_unit_verified_from_exact_public_spec(self):
        row=dict(LIGHT, model="test.sensor.ht", spec_type="urn:miot-spec-v2:device:temperature-humidity-sensor:0000A00A:test-ht:1")
        prop={"name":"temperature","type":"float","rw":"r","method":{"siid":2,"piid":1},"range":[-40,85,0.1]}
        flat={"spec_type":row["spec_type"],"properties":[prop]}
        matching={"service":"environment","property":"temperature","siid":2,"piid":1,"format":"float","unit":"celsius","range":[-40,85,0.1]}
        with patch("community_backend.public_spec_metadata",return_value=[matching]):
            p=self.provider([[row],flat,{"temperature":22.5}])
            state=p.read(candidate_rows([row],HOME)[0])
            self.assertEqual(state["state"],"measurement")
            self.assertEqual(state["attributes"],{"temperature":22.5})
            self.assertEqual(state["read_diagnostics"]["reason"],"reported")
        for modified in (dict(matching,piid=2),dict(matching,unit="fahrenheit"),dict(matching,range=[0,100,1])):
            with patch("community_backend.public_spec_metadata",return_value=[modified]):
                p=self.provider([[row],flat])
                state=p.read(candidate_rows([row],HOME)[0])
                self.assertEqual(state["state"],"unknown")
                self.assertEqual(state["read_diagnostics"]["reason"],"no_verified_property")
                self.assertEqual(p.call.call_count,2)
        with patch("community_backend.public_spec_metadata",side_effect=OSError("unavailable")):
            p=self.provider([[row],flat])
            self.assertEqual(p.read(candidate_rows([row],HOME)[0])["state"],"unknown")

    def test_owner_homes_sanitizes_address(self):
        p=self.provider([[{"id":"my-home","name":"家","address":"private"}]])
        self.assertEqual(p.owner_homes(),[{"id":"my-home","name":"家"}])

    def test_discover_no_raw_online(self):
        p=self.provider([[LIGHT]])
        self.assertNotIn("_online",p.discover()[0])
        p.call.assert_called_once_with("list_devices",{"home_id":HOME})

@unittest.skipIf(os.name == "nt", "POSIX executable fixture; Windows unit tests exercise validation")
class ReadSessionSmoke(unittest.TestCase):
    def test_single_process_fresh_enrollment_each_read(self):
        import importlib.util
        if importlib.util.find_spec("mcp") is None:
            self.skipTest("optional MCP SDK unavailable")
        from private_files import private_directory, write_private_new
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp).resolve()
            state=directory/"state"
            private_directory(state)
            write_private_new(state/"auth.json","synthetic fixture; never read by fixture")
            exe=directory/"mijiaAPI"
            exe.write_text(r"""#!/usr/bin/env python3
import json,sys
from pathlib import Path
if "--version" in sys.argv:
 print("mijiaAPI 5.0.0")
 sys.exit(0)
log = Path("events.txt")
def record(value):
 with log.open("a") as f: f.write(value+"\n")
record("start")
device=DEVICE
spec=SPEC
tools={"list_devices":{"home_id":{}},"get_device_spec":{"spec_type":{}},"get_device_properties":{"did":{},"prop_names":{}},"set_device_property":{"did":{}}}
for line in sys.stdin:
 msg=json.loads(line)
 if "id" not in msg: continue
 method=msg["method"]
 if method=="initialize":
  result={"protocolVersion":msg["params"]["protocolVersion"],"capabilities":{"tools":{}},"serverInfo":{"name":"fixture","version":"5.0.0"}}
 elif method=="tools/list":
  result={"tools":[{"name":name,"inputSchema":{"type":"object","properties":{} if Path("contract-mismatch").exists() and name=="list_devices" else props}} for name,props in tools.items()]}
 elif method=="tools/call":
  name=msg["params"]["name"]; args=msg["params"]["arguments"];record(name)
  if name=="list_devices" and args=={"home_id":device["home_id"]}:
   data=[] if Path("removed").exists() else [device] if Path("removed-second").exists() else [device,dict(device,did="lamp_2")]
  elif name=="get_device_spec" and args=={"spec_type":device["spec_type"]}: data=spec
  elif name=="get_device_properties" and args.get("did") in {device["did"],"lamp_2"} and args.get("prop_names")==["on"]:
   data={"on":args["did"]==device["did"]}
   if Path("revoke-second").exists(): Path("removed-second").touch()
  else: raise RuntimeError("Unknown fixture tool or target")
  result={"content":[{"type":"text","text":"PRIVATE TOKEN" if Path("provider-error").exists() else json.dumps(data)}],"isError":Path("provider-error").exists()}
 else: result={}
 print(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":result}),flush=True)
""".replace("device=DEVICE","device="+repr(LIGHT)).replace("spec=SPEC","spec="+repr(SPEC)),encoding="utf-8")
            exe.chmod(0o700)
            provider=MijiaProvider({"allow_writes":False,"community_home_id":HOME,
                "community_executable":str(exe),"community_state_dir":str(state)},directory)
            d=candidate_rows([LIGHT],HOME)[0]
            # Compare the old three-subprocess read sequence against the new
            # transaction with the actual SDK/stdin transport, not mocks.
            import time
            baseline=time.monotonic()
            provider.call("list_devices",{"home_id":HOME})
            provider.call("get_device_spec",{"spec_type":d["spec_type"]})
            provider.call("get_device_properties",{"did":d["community_did"],"prop_names":["on"]})
            baseline=time.monotonic()-baseline
            self.assertEqual((state/"events.txt").read_text().splitlines(),
                ["start","list_devices","start","get_device_spec","start","get_device_properties"])
            (state/"events.txt").unlink()
            improved=time.monotonic()
            read=provider.read(d)
            self.assertEqual(read["state"],"on")
            timing=read["read_diagnostics"]["timing_ms"]
            self.assertEqual(set(timing),{"session_ms","directory_ms","spec_ms","property_ms","local_validation_ms","total_ms"})
            self.assertTrue(all(type(v) is int and v>=0 for v in timing.values()))
            improved=time.monotonic()-improved
            print(f"Fixture startup comparison: 3 -> 1 subprocess; {baseline:.3f}s -> {improved:.3f}s (synthetic timing only)")
            self.assertEqual((state/"events.txt").read_text().splitlines(),
                             ["start","list_devices","get_device_spec","get_device_properties"])
            # Revocation during a later logical read must re-check directory
            # and stop without even requesting the spec or any properties.
            (state/"removed").touch()
            with self.assertRaises(BridgeError) as caught:
                provider.read(d)
            self.assertEqual(caught.exception.category,"provider_read_failed")
            self.assertEqual((state/"events.txt").read_text().splitlines(),
                             ["start","list_devices","get_device_spec","get_device_properties","start","list_devices"])
            (state/"removed").unlink()
            (state/"events.txt").unlink()
            second=candidate_rows([dict(LIGHT,did="lamp_2")],HOME)[0]
            page=provider.read_many([d,second])
            self.assertEqual([x["state"] for x in page["batch_states"]],["on","off"])
            self.assertIn("session_ms",page["batch_timing_ms"])
            self.assertEqual((state/"events.txt").read_text().splitlines(),
                 ["start","list_devices","get_device_spec","get_device_properties","list_devices","get_device_spec","get_device_properties"])
            (state/"events.txt").unlink()
            (state/"revoke-second").touch()
            with self.assertRaises(BridgeError):provider.read_many([d,second])
            self.assertEqual((state/"events.txt").read_text().splitlines(),
                 ["start","list_devices","get_device_spec","get_device_properties","list_devices"])
            with self.assertRaises(BridgeError):provider.read_many([d,d])
            (state/"events.txt").unlink()
            (state/"contract-mismatch").touch()
            with self.assertRaises(BridgeError) as caught:
                provider.read(d)
            self.assertEqual(caught.exception.category,"provider_contract_mismatch")
            self.assertEqual((state/"events.txt").read_text().splitlines(),["start"])
            (state/"contract-mismatch").unlink()
            (state/"events.txt").unlink()
            (state/"provider-error").touch()
            with self.assertRaises(BridgeError) as caught:
                provider.read_many([d,second])
            self.assertEqual(caught.exception.category,"provider_read_failed")
            self.assertNotIn("PRIVATE TOKEN",str(caught.exception))
            self.assertEqual((state/"events.txt").read_text().splitlines(),["start","list_devices"])
            self.assertEqual((state/"auth.json").read_text(),"synthetic fixture; never read by fixture\n")

@unittest.skipUnless(os.environ.get("MHOME_SMOKE_PROVIDER"), "optional installed provider not specified")
class IndependentProviderSmoke(unittest.TestCase):
    def test_uncredentialed_tool_contract(self):
        """Opt-in test with a new empty private directory, never calls any tool."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import anyio
        executable = Path(os.environ["MHOME_SMOKE_PROVIDER"]).absolute()
        self.assertTrue(executable.is_file())
        env = {"MIJIA_LOG_LEVEL":"ERROR"}
        if os.environ.get("MHOME_SMOKE_PROVIDER_PYTHONPATH"):
            env["PYTHONPATH"] = os.environ["MHOME_SMOKE_PROVIDER_PYTHONPATH"]
        expected = {"list_homes":set(),"list_devices":{"home_id"},
                    "get_device_spec":{"spec_type"},"get_device_properties":{"dev_name","did","prop_names"}}
        async def smoke(directory):
            auth = Path(directory) / "auth.json"
            params = StdioServerParameters(command=str(executable), args=["mcp","-p",str(auth)],
                                          cwd=str(directory), env=env)
            with open(os.devnull,"w") as err, anyio.fail_after(30):
                async with stdio_client(params,errlog=err) as (read,write):
                    async with ClientSession(read,write) as s:
                        await s.initialize()
                        listed = await s.list_tools()
                        schemas = {t.name:set(t.inputSchema.get("properties",{})) for t in listed.tools}
            self.assertFalse(auth.exists())
            for name, args in expected.items():
                self.assertEqual(schemas.get(name),args)
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(smoke(directory))

if __name__ == "__main__":
    unittest.main()
