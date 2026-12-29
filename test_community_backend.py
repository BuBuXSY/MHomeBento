import asyncio
import os
import tempfile
from pathlib import Path
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from community_backend import (
    BridgeError, MijiaProvider, candidate_rows, catalog_coverage, decode_json_result, check_identity,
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
        return p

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

    def test_provider_result_format(self):
        result=SimpleNamespace(isError=False,structuredContent={"result":'{"on": true}'},content=[])
        self.assertEqual(decode_json_result(result),{"on":True})
        result.structuredContent={"result":"not-json"}
        with self.assertRaises(BridgeError):decode_json_result(result)
        result.isError=True
        with self.assertRaises(BridgeError):decode_json_result(result)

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
