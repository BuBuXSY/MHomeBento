"""Owner-local scene editing proposals. No real backend, tokens read or device actions."""
from copy import deepcopy
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import mhomebento as h
import scene_preview as s
from private_files import PrivateFileError, private_directory, write_private_new

LAMP = {'id': 'private_lamp', 'name': 'private lamp', 'room': 'private room',
        'kind': 'light', 'allowed_ops': ['power', 'brightness']}
FAN = {'id': 'private_fan', 'name': 'private fan', 'room': 'private room',
       'kind': 'fan', 'allowed_ops': ['power', 'percentage']}
SENSOR = {'id': 'sensor', 'name': 'sensor', 'room': 'room', 'kind': 'sensor', 'allowed_ops': []}
SCENE = {'id': 'private_scene', 'name': 'private scene',
         'actions': [{'device_id': LAMP['id'], 'operation': 'power', 'value': True},
                     {'device_id': FAN['id'], 'operation': 'percentage', 'value': 30}]}


def cfg(mode='demo'):
    return {'backend': mode, 'allow_writes': True,
            'devices': deepcopy([LAMP, FAN, SENSOR]), 'scenes': [],
            'history_enabled': False, 'clients': []}


class ScenePreviewTests(unittest.TestCase):
    def test_add_replace_remove_only_scene_modified_no_backend(self):
        source = cfg()
        untouched = deepcopy(source)
        with patch.object(h.Gateway, '__init__', side_effect=AssertionError('Backend initialized')), \
             patch.object(h.Gateway, 'preflight', side_effect=AssertionError('Runtime preflight called')), \
             patch.object(h.Gateway, 'group_preview', side_effect=AssertionError('Ticket created')), \
             patch.object(h.Gateway, 'execute', side_effect=AssertionError('Device command called')), \
             patch.object(h, 'secret_file', side_effect=AssertionError('Credential read')):
            added, report = s.plan(source, 'add', scene=SCENE)
            self.assertEqual(source, untouched)
            self.assertEqual(added, dict(source, scenes=[SCENE]))
            self.assertEqual(report['affected_actions'], 2)
            self.assertFalse(report['device_control_sent'])
            self.assertFalse(report['execution_ticket_created'])
            self.assertFalse(report['permission_changed'])
            self.assertNotIn('private_', json.dumps(report))
            changed = deepcopy(SCENE)
            changed['actions'][1]['value'] = 40
            replaced, _ = s.plan(added, 'replace', scene=changed)
            self.assertEqual(replaced, dict(source, scenes=[changed]))
            removed, _ = s.plan(replaced, 'remove', scene_id=SCENE['id'])
            self.assertEqual(removed, source)

    def test_exact_scene_id_operations_and_read_only_mode(self):
        source = cfg()
        for op in ('replace', 'remove'):
            with self.assertRaises(h.Rejected):
                s.plan(source, op, **({'scene': SCENE} if op == 'replace' else {'scene_id': SCENE['id']}))
        source['allow_writes'] = False
        with self.assertRaises(h.Rejected):
            s.plan(source, 'add', scene=SCENE)
        source['scenes'] = [SCENE]
        removed, report = s.plan(source, 'remove', scene_id=SCENE['id'])
        self.assertFalse(removed['allow_writes'])
        self.assertEqual(removed['scenes'], [])
        self.assertFalse(report['permission_changed'])
        source['allow_writes'] = True
        with self.assertRaises(h.Rejected):
            s.plan(source, 'add', scene=SCENE)

    def test_cloud_and_pending_backends_reject(self):
        for mode in ('community_cloud', 'mijia_cloud', 'standalone', 'unknown'):
            with self.subTest(mode=mode), self.assertRaises(h.Rejected):
                s.plan(cfg(mode), 'add', scene=SCENE)

    def test_malformed_duplicate_or_ungranted_scene_refused(self):
        a = SCENE['actions'][0]
        variants = [dict(SCENE, secret='not allowed'), dict(SCENE, name='a\x1b[2J'),
                    dict(SCENE, actions=[]), dict(SCENE, actions=[a]*6),
                    dict(SCENE, actions=[a,a]), dict(SCENE, actions=[dict(a, other='value')]),
                    dict(SCENE, actions=[dict(a, device_id='sensor')]),
                    dict(SCENE, actions=[dict(a, value=1)]),
                    dict(SCENE, actions=[dict(a, operation='color_temperature', value=3000)]),
                    dict(SCENE, actions=[dict(a, operation='brightness', value=0)]),
                    dict(SCENE, actions=[dict(a, operation='brightness', value=True)]),
                    dict(SCENE, actions=[dict(a, operation='brightness', value=101)])]
        for row in variants:
            with self.subTest(row=row), self.assertRaises(h.Rejected):
                s.plan(cfg(), 'add', scene=row)

    def test_ha_requires_existing_registry_binding_and_distinct_physical_targets(self):
        c = cfg('ha')
        for row in c['devices']:
            row['entity_id'] = row['kind'] + '.' + row['id']
        with self.assertRaises(h.Rejected):
            s.plan(c, 'add', scene=SCENE)
        for row in c['devices']:
            row['ha_device_id'] = 'a'*32
        with self.assertRaises(h.Rejected):
            s.plan(c, 'add', scene=SCENE)
        c['devices'][1]['ha_device_id'] = 'b'*32
        proposed, _ = s.plan(c, 'add', scene=SCENE)
        self.assertEqual(proposed['scenes'], [SCENE])

    def test_lan_static_mapping_exact_range_step_without_driver(self):
        c = cfg('miot_lan')
        c['experimental_mi_home'] = True
        c['devices'] = c['devices'][:2]
        for idx, row in enumerate(c['devices']):
            row['ip'] = '192.168.9.' + str(idx+2)
            row['model'] = 'fixture.' + row['kind'] + '.demo'
            row['power_property'] = [2,1]
            row['miot_properties'] = {('brightness' if row['kind']=='light' else 'percentage'):
                                        {'siid': 2, 'piid': 2, 'minimum': 10, 'maximum': 90, 'step': 10}}
        self.assertEqual(s.plan(c, 'add', scene=SCENE)[0]['scenes'], [SCENE])
        bad = deepcopy(SCENE)
        bad['actions'][1]['value'] = 31
        with self.assertRaises(h.Rejected):
            s.plan(c, 'add', scene=bad)
        c['devices'][1]['miot_properties']['percentage']['piid'] = 1
        with self.assertRaises(h.Rejected):
            s.plan(c, 'add', scene=SCENE)
        c['devices'][1]['miot_properties']['percentage']['piid'] = 2
        c['devices'][0]['miot_read_properties'] = {}
        with self.assertRaises(h.Rejected):
            s.plan(c, 'add', scene=SCENE)

    def test_actual_cli_preview_private_sibling_and_no_secret_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()/'private'
            with contextlib.redirect_stdout(io.StringIO()):
                h.init(directory)
            c = json.loads((directory/'config.json').read_text(encoding='utf-8'))
            c['allow_writes'] = True
            c['devices'] = deepcopy([LAMP,FAN,SENSOR])
            original = directory/'owner.json'
            write_private_new(original, json.dumps(c))
            scene = directory/'scene.json'
            write_private_new(scene, json.dumps(SCENE))
            output = directory/'preview.json'
            original_bytes = original.read_bytes()
            cli = [sys.executable, str(Path(s.__file__).resolve()), '--config', str(original)]
            r = subprocess.run(cli+['--output', str(output), 'add', '--scene-file', str(scene)],
                               capture_output=True, timeout=90)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(json.loads(r.stdout)['preview_written'])
            self.assertNotIn(b'private_', r.stdout)
            self.assertNotIn((directory/'control.token').read_text().strip().encode(), r.stdout+r.stderr)
            self.assertEqual(original.read_bytes(), original_bytes)
            proposed = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(proposed, dict(c, scenes=[SCENE]))
            # Check actual demo Gateway can load this proposal; no execution.
            gateway = h.Gateway(proposed, directory)
            self.assertEqual(len(gateway.scenes), 1)
            self.assertFalse(gateway.previews)
            r = subprocess.run(cli+['remove','--scene-id',SCENE['id']], capture_output=True, timeout=90)
            self.assertEqual(r.returncode, 2)  # original config remains without this scene
            self.assertNotIn(b'private_', r.stdout+r.stderr)
            r = subprocess.run(cli+['--output', str(output),'add','--scene-file',str(scene)],
                               capture_output=True, timeout=90)
            self.assertEqual(r.returncode, 2)  # exclusive no-overwrite
            self.assertEqual(json.loads(output.read_text(encoding='utf-8')), proposed)
            self.assertEqual(original.read_bytes(), original_bytes)

    @unittest.skipIf(os.name == 'nt', 'POSIX private path/link regression')
    def test_private_path_size_duplicate_json_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = private_directory(Path(tmp).resolve()/'private')
            path = directory/'input.json'
            write_private_new(path, '{"x":1,"x":2}')
            with self.assertRaises(h.Rejected):
                s.private_json(path, s.MAX_SCENE)
            with self.assertRaises(h.Rejected):
                s.private_json(path, 2)
            path.chmod(0o644)
            with self.assertRaises(PrivateFileError):
                s.private_json(path, s.MAX_SCENE)
            path.chmod(0o600)
            link = directory/'alias.json'
            link.symlink_to(path)
            with self.assertRaises(h.Rejected):
                s.private_json(link, s.MAX_SCENE)
            link.unlink()
            os.link(path, link)
            with self.assertRaises(h.Rejected):
                s.private_json(path, s.MAX_SCENE)


if __name__ == '__main__':
    unittest.main()
