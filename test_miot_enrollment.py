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

if __name__=='__main__':unittest.main()
