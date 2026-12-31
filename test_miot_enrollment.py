import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch, MagicMock

import miot_enrollment as e
from private_files import private_directory, write_private_new, verify_private
from mhomebento import Gateway
from test_miot_spec import SPEC, URN


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'private'; private_directory(self.root)
        write_private_new(self.root / 'read.token', 'x'*40)
        write_private_new(self.root / 'lamp.token', 'a'*32)
        write_private_new(self.root / 'other.token', 'b'*32)
        self.spec = self.base / 'spec.json'; self.spec.write_text(json.dumps(SPEC),encoding='utf-8')

    def entry(self, ident='lamp', ip='192.168.1.7', filename='lamp.token', spec=SPEC, model='example.lamp'):
        return e.make_entry(e.private_dir(self.root), ident, 'Lamp', 'Room', ip, model, filename, spec)

    def cli(self, command, *args):
        return subprocess.run([sys.executable, str(Path(e.__file__)), command, '--dir', str(self.root), '--id','lamp', '--name','Lamp','--room','Room','--ip','192.168.1.7','--model','example.lamp','--token-file','lamp.token','--urn',URN,'--spec-file',str(self.spec),*args],capture_output=True,text=True,encoding='utf-8')

    def test_cli_preview_and_apply(self):
        r=self.cli('preview'); self.assertEqual(r.returncode,0,r.stderr)
        self.assertFalse((self.root/'miot-preview.json').exists()); self.assertFalse(json.loads(r.stdout)['file_written'])
        r=self.cli('preview','--apply-preview'); self.assertEqual(r.returncode,0,r.stderr)
        path=self.root/'miot-preview.json'; verify_private(path)
        cfg=json.loads(path.read_text(encoding='utf-8'))
        self.assertFalse(cfg['allow_writes']); self.assertEqual(cfg['devices'][0]['allowed_ops'],[])
        self.assertEqual(cfg['devices'][0]['power_property'],[2,1]); self.assertEqual(cfg['devices'][0]['miot_properties']['brightness']['maximum'],100)
        self.assertNotIn('a'*32,path.read_text(encoding='utf-8'));self.assertNotIn('a'*32,r.stdout+r.stderr)
        old=path.read_bytes(); self.assertNotEqual(self.cli('preview','--apply-preview').returncode,0);self.assertEqual(path.read_bytes(),old)

    def test_append_and_duplicates(self):
        e.create_preview(self.root,self.entry(),'miot-one.json',apply=True)
        next_entry=self.entry('other','10.0.0.5','other.token')
        r=e.create_preview(self.root,next_entry,'miot-two.json',base='miot-one.json',apply=True)
        self.assertEqual(r['enrolled'],2)
        self.assertEqual(len(json.loads((self.root/'miot-one.json').read_bytes())['devices']),1)
        with self.assertRaises(e.EnrollmentError):e.create_preview(self.root,self.entry(),'miot-dup.json',base='miot-one.json',apply=True)

    def test_scope_and_identity_denied(self):
        for ip in ('8.8.8.8','127.0.0.1','fd00::1','192.168.1.0/24','example.org'):
            with self.subTest(ip=ip), self.assertRaises(e.EnrollmentError): self.entry(ip=ip)
        with self.assertRaises(e.EnrollmentError): self.entry(model='other.lamp')
        with self.assertRaises(e.EnrollmentError): self.entry(filename='../lamp.token')
        with self.assertRaises(e.EnrollmentError): self.entry(filename='read.token')

    def test_duplicate_or_ambiguous_mapping_denied(self):
        dup=copy.deepcopy(SPEC); dup['services'].append(dict(dup['services'][0],iid=3))
        with self.assertRaises(e.EnrollmentError): self.entry(spec=dup)
        dup=copy.deepcopy(SPEC); dup['services'][0]['properties'].append(dict(dup['services'][0]['properties'][1],iid=4))
        with self.assertRaises(e.EnrollmentError): self.entry(spec=dup)
        dup=copy.deepcopy(SPEC); dup['services'][0]['properties'][0]['access']=['read']
        with self.assertRaises(e.EnrollmentError): self.entry(spec=dup)

    def test_explicit_probe_mock_protocol_and_verified_model(self):
        fake=ModuleType('miio.miot_device'); obj=MagicMock(); fake.MiotDevice=MagicMock(return_value=obj)
        obj.info.return_value=SimpleNamespace(model='example.lamp')
        obj.get_property_by.side_effect=[[{'code':0,'value':True}],[{'code':0,'value':60}],[{'code':0,'value':3000}]]
        with patch.dict(sys.modules,{'miio.miot_device':fake}):
            with self.assertRaises(e.EnrollmentError):e.probe(self.root,self.entry())
            fake.MiotDevice.assert_not_called()
            r=e.probe(self.root,self.entry(),confirmed=True); self.assertEqual(r['power_state'],'on'); self.assertFalse(r['writes_sent'])
            fake.MiotDevice.assert_called_once_with(ip='192.168.1.7',token='a'*32,timeout=3)
            self.assertEqual(obj.retry_count,0);obj.info.assert_called_once_with(skip_cache=True);obj.set_property_by.assert_not_called()
            obj.info.return_value=SimpleNamespace(model='wrong.lamp')
            before=obj.get_property_by.call_count
            with self.assertRaises(e.Rejected):e.probe(self.root,self.entry(),confirmed=True)
            self.assertEqual(obj.get_property_by.call_count,before);obj.set_property_by.assert_not_called()
        r=self.cli('probe');self.assertNotEqual(r.returncode,0);self.assertIn('explicit owner confirmation',r.stderr)

    def test_generated_config_constructs_readonly_gateway(self):
        fake=ModuleType("miio.miot_device"); obj=MagicMock(); fake.MiotDevice=MagicMock(return_value=obj)
        e.create_preview(self.root,self.entry(),"miot-one.json",apply=True)
        cfg=json.loads((self.root/"miot-one.json").read_bytes())
        with patch.dict(sys.modules,{"miio.miot_device":fake}):
            gateway=Gateway(cfg,self.root)
            self.assertFalse(gateway.write_enabled);self.assertIsNone(gateway.control_token)
            catalog={t["name"] for t in gateway.tools("read")}
            self.assertNotIn("set_device",catalog);self.assertNotIn("run_scene",catalog)
            path=gateway.tool("get_gateway_info",{},"read")["authorization_path"]
            self.assertEqual(path["route"],"exact_local_device")
            self.assertEqual(path["status"],"gateway_writes_disabled")
            self.assertTrue(path["backend_has_real_control_route"])
            self.assertFalse(path["device_capability_verified"])
            self.assertFalse(path["upstream_authorization_verified"])
            self.assertEqual(path["visible_devices_with_operation_grants"],0)
            self.assertNotIn("192.168.1.7",json.dumps(path))
            obj.info.assert_not_called();obj.get_property_by.assert_not_called();obj.set_property_by.assert_not_called()

    def test_mismatch_spec_no_fetch_or_output(self):
        with patch.object(e,'fetch') as f:
            with self.assertRaises(e.EnrollmentError):e.get_spec(URN.replace('example-lamp','other-lamp'),str(self.spec))
            f.assert_not_called()
        self.assertFalse((self.root/'miot-preview.json').exists())

    def test_symlink_output_refused(self):
        if os.name=='nt':self.skipTest('Windows file ACL/reparse tests cover native primitives')
        bad=self.root/'miot-sym.json'; bad.symlink_to(self.base/'nonexistent')
        with self.assertRaises(e.EnrollmentError):e.create_preview(self.root,self.entry(),'miot-sym.json',apply=True)
        self.assertFalse((self.base/'nonexistent').exists())


def property_row(i,name,format_,unit=None,access=("read",)):
    r={"iid":i,"type":"urn:miot-spec-v2:property:"+name+":00000001:fixture:1","format":format_,"access":list(access)}
    if unit is not None:r["unit"]=unit
    return r

def service(i,name,*properties):
    return {"iid":i,"type":"urn:miot-spec-v2:service:"+name+":00000001:fixture:1","properties":list(properties)}

SENSOR_URN="urn:miot-spec-v2:device:temperature-humidity-sensor:0000A001:test-sensor1:1"
SENSOR_SPEC={"type":SENSOR_URN,"services":[
    service(2,"environment",property_row(1001,"temperature","float","celsius"),property_row(1002,"relative-humidity","uint8","percentage"),
            property_row(3,"unknown-string","string"),property_row(4,"pm2.5-density","uint16","unknown")),
    service(3,"battery",property_row(1,"battery-level","uint8","percentage")),
    service(4,"camera",property_row(1,"camera-video-info","string"))]}
PURIFIER_SPEC={"type":"urn:miot-spec-v2:device:air-purifier:0000A001:test-purifier1:1","services":[
    service(2,"air-purifier",property_row(1,"on","bool")),
    service(3,"environment",property_row(1,"pm2.5-density","uint16","μg/m3")),
    service(4,"filter",property_row(1,"filter-life-level","uint8","percentage"))]}
HUMIDIFIER_SPEC={"type":"urn:miot-spec-v2:device:humidifier:0000A001:test-hum1:1","services":[
    service(2,"humidifier",property_row(1,"on","bool")),
    service(3,"environment",property_row(1,"relative-humidity","uint8","percentage"))]}

class ExtendedTests(unittest.TestCase):
    setUp=EnrollmentTests.setUp
    entry=EnrollmentTests.entry
    def ext(self,spec,model):
        return self.entry(spec=spec,model=model)
    def test_extended_preview_append_gateway_and_probe(self):
        from miot_lan_extended import MiotLanExtended
        entry=self.ext(SENSOR_SPEC,"test.sensor.sensor1")
        self.assertEqual(entry["kind"],"sensor")
        self.assertIsNone(entry["power_property"])
        self.assertEqual(set(entry["miot_read_properties"]),{"temperature","humidity","battery_level"})
        e.create_preview(self.root,entry,"miot-sensor.json",apply=True)
        purifier=self.entry("purifier","10.0.0.2","other.token",PURIFIER_SPEC,"test.airpurifier.purifier1")
        e.create_preview(self.root,purifier,"miot-two-ext.json",base="miot-sensor.json",apply=True)
        self.assertEqual(len(json.loads((self.root/"miot-two-ext.json").read_bytes())["devices"]),2)
        fake=ModuleType("miio.miot_device")
        obj=MagicMock();fake.MiotDevice=MagicMock(return_value=obj)
        obj.info.return_value=SimpleNamespace(model="test.sensor.sensor1")
        obj.get_property_by.side_effect=[[{"code":0,"value":21.5}],[{"code":0,"value":60}],[{"code":0,"value":98}]]
        with patch.dict(sys.modules,{"miio.miot_device":fake}):
            cfg=json.loads((self.root/"miot-sensor.json").read_bytes())
            gateway=Gateway(cfg,self.root)
            self.assertFalse(gateway.write_enabled)
            self.assertNotIn("set_device",{t["name"] for t in gateway.tools("read")})
            d=gateway.devices["lamp"]
            r=gateway.read_device(d)
            self.assertEqual(r["state"],"21.5")
            self.assertEqual(r["attributes"],{"temperature":21.5,"humidity":60,"battery_level":98,"unit_of_measurement":"°C"})
            self.assertEqual(r["verified_miot_ranges"],{})
            with self.assertRaises(e.Rejected):gateway.backend.set(d,"power",True)
            obj.set_property_by.assert_not_called()

    def test_extended_appliance_power_and_unknown_are_distinct(self):
        from miot_lan_extended import MiotLanExtended
        for spec,model,kind,metric,v in [(PURIFIER_SPEC,"test.airpurifier.purifier1","air_purifier","pm25",18),
                                         (HUMIDIFIER_SPEC,"test.humidifier.hum1","humidifier","humidity",44)]:
            with self.subTest(kind=kind):
                d=dict(self.ext(spec,model),device_token_file=str(self.root/"lamp.token"))
                self.assertEqual(d["kind"],kind)
                self.assertEqual(d["allowed_ops"],[])
                fake=ModuleType("miio.miot_device");obj=MagicMock();fake.MiotDevice=MagicMock(return_value=obj)
                obj.info.return_value=SimpleNamespace(model=model)
                obj.get_property_by.side_effect=[[{"code":0,"value":False}],[{"code":0,"value":v}],RuntimeError()]
                with patch.dict(sys.modules,{"miio.miot_device":fake}):
                    adapter=MiotLanExtended([d]);r=adapter.read(d)
                    self.assertEqual(r["state"],"off");self.assertEqual(r["attributes"][metric],v)
                    obj.get_property_by.side_effect=[[{"code":0,"value":None}]]
                    with self.assertRaises(e.Rejected):adapter.read(d)
                    obj.set_property_by.assert_not_called()

    def test_extended_spec_ambiguity_permissions_and_bad_metrics(self):
        from miot_lan_extended import validate_extended
        dup=copy.deepcopy(SENSOR_SPEC)
        dup["services"][0]["properties"].append(property_row(9,"temperature","float","celsius"))
        with self.assertRaises(e.Rejected):self.ext(dup,"test.sensor.sensor1")
        bad=copy.deepcopy(SENSOR_SPEC)
        bad["type"]=bad["type"].replace("temperature-humidity-sensor","camera")
        with self.assertRaises(e.EnrollmentError):self.ext(bad,"test.sensor.sensor1")
        d=self.ext(SENSOR_SPEC,"test.sensor.sensor1");d["allowed_ops"]=["power"]
        with self.assertRaises(e.Rejected):validate_extended(d)
        d=self.ext(SENSOR_SPEC,"test.sensor.sensor1")
        d["miot_read_properties"]["temperature"]["service"]="camera"
        with self.assertRaises(e.Rejected):validate_extended(d)

    def test_sensor_nonfinite_mismatch_missing_never_off(self):
        from miot_lan_extended import MiotLanExtended
        d=dict(self.ext(SENSOR_SPEC,"test.sensor.sensor1"),device_token_file=str(self.root/"lamp.token"))
        fake=ModuleType("miio.miot_device");obj=MagicMock();fake.MiotDevice=MagicMock(return_value=obj)
        obj.info.return_value=SimpleNamespace(model=d["model"])
        obj.get_property_by.side_effect=[[{"code":0,"value":float("nan")}],[{"code":0,"value":True}],[{"code":0,"value":101}]]
        with patch.dict(sys.modules,{"miio.miot_device":fake}):
            adapter=MiotLanExtended([d])
            with self.assertRaises(e.Rejected):adapter.read(d)
            obj.info.return_value=SimpleNamespace(model="unknown")
            before=obj.get_property_by.call_count
            with self.assertRaises(e.Rejected):adapter.read(d)
            self.assertEqual(obj.get_property_by.call_count,before)
            obj.set_property_by.assert_not_called()

if __name__=='__main__':unittest.main()
