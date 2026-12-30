#!/usr/bin/env python3
"""Owner-local fixed scene edit proposal; never initialize a backend or act."""
import argparse
from copy import deepcopy
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

from mhomebento import Gateway, ID_RE, OPS, Rejected, integer, new_preview_file
from private_files import PrivateFileError, verify_private

MAX_CONFIG = 1024 * 1024
MAX_SCENE = 16 * 1024
MAX_SCENES = 256
SUPPORTED = {'demo', 'ha', 'miot_lan'}


def unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Rejected('Duplicate JSON key')
        out[key] = value
    return out


def no_constant(_):
    raise Rejected('Nonfinite JSON value')


def private_json(path, max_bytes):
    p = Path(path)
    if (not p.is_absolute() or '..' in p.parts or p.resolve(strict=True) != p):
        raise Rejected('Use a physical absolute private file path')
    verify_private(p.parent, directory=True)
    verify_private(p)
    meta = p.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > max_bytes:
        raise Rejected('Invalid or oversized private input')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(p, flags), 'rb') as f:
        opened = os.fstat(f.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size > max_bytes:
            raise Rejected('Invalid or oversized private input')
        raw = f.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise Rejected('Input exceeds size limit')
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_pairs, parse_constant=no_constant)
    if not isinstance(data, dict):
        raise Rejected('Expected JSON object')
    return p, data


def id_valid(value):
    return isinstance(value, str) and ID_RE.fullmatch(value) is not None


def label_valid(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 120
            and not any(unicodedata.category(c) in {'Cc', 'Cf', 'Cs'} for c in value))


def validate_devices(cfg):
    mode = cfg.get('backend')
    if (not isinstance(mode, str) or mode not in SUPPORTED or
            (mode == 'miot_lan' and cfg.get('experimental_mi_home') is not True)):
        raise Rejected('Fixed scene proposals require explicit Demo, official HA or native LAN')
    if type(cfg.get('allow_writes', False)) is not bool:
        raise Rejected('Invalid owner write mode')
    rows = cfg.get('devices')
    if not isinstance(rows, list) or len(rows) > 500:
        raise Rejected('Invalid device enrollment')
    devices, targets = {}, set()
    for d in rows:
        if not isinstance(d, dict):
            raise Rejected('Invalid device enrollment')
        did, kind = d.get('id'), d.get('kind')
        if (not id_valid(did) or did in devices or not isinstance(kind, str) or kind not in OPS
                or not isinstance(d.get('name'), str) or not isinstance(d.get('room'), str)):
            raise Rejected('Invalid device enrollment')
        allowed = d.get('allowed_ops', [])
        if (not isinstance(allowed, list) or any(not isinstance(op, str) for op in allowed)
                or len(set(allowed)) != len(allowed) or set(allowed) - OPS[kind]):
            raise Rejected('Invalid device permissions')
        target = d.get('entity_id') if mode == 'ha' else d.get('ip') if mode == 'miot_lan' else did
        if not isinstance(target, str) or target in targets:
            raise Rejected('Duplicate or invalid backend device target')
        if mode == 'ha' and not re.fullmatch(kind + r'\.[a-z0-9_]+', target):
            raise Rejected('Invalid HA entity domain')
        devices[did] = d
        targets.add(target)
    return devices


def validate_new_target(mode, device, op, value):
    # Static evidence only: never initialize Gateway, read tokens, issue a
    # preview ticket, query HA or import an actual device driver.
    if mode == 'ha':
        binding = device.get('ha_device_id')
        if not isinstance(binding, str) or not re.fullmatch('[a-fA-F0-9]{32}', binding):
            raise Rejected('HA scene target needs an existing registry binding')
        return binding.lower()
    if mode == 'miot_lan':
        if 'miot_read_properties' in device:
            raise Rejected('Read-only native device cannot be a scene target')
        addr = ipaddress.IPv4Address(device['ip'])
        if not any(addr in ipaddress.ip_network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
            raise Rejected('Native scene target must be RFC1918 LAN')
        model = device.get('model')
        pair = device.get('power_property')
        if (not isinstance(model, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', model)
                or not isinstance(pair, list) or len(pair) != 2 or not all(integer(x, 1, 255) for x in pair)):
            raise Rejected('Native scene target requires exact model and power mapping')
        props = device.get('miot_properties', {})
        if (not isinstance(props, dict) or set(props) - (OPS[device['kind']] - {'power'})):
            raise Rejected('Invalid native property mapping')
        seen = {tuple(pair)}
        for key, prop in props.items():
            if not isinstance(prop, dict) or set(prop) != {'siid', 'piid', 'minimum', 'maximum', 'step'}:
                raise Rejected('Invalid native property mapping')
            si, pi, lo, hi, step = (prop[k] for k in ('siid', 'piid', 'minimum', 'maximum', 'step'))
            lower, upper = (1800, 7000) if key == 'color_temperature' else (1, 100)
            if (not integer(si, 1, 255) or not integer(pi, 1, 255) or (si, pi) in seen or
                    not integer(lo, lower, upper) or not integer(hi, lo, upper)
                    or not integer(step, 1, hi-lo+1)):
                raise Rejected('Invalid or aliased native property mapping')
            seen.add((si, pi))
        if set(device.get('allowed_ops', [])) - ({'power'} | set(props)):
            raise Rejected('Native permission lacks configured property mapping')
        if op != 'power':
            prop = props[op]
            if not integer(value, prop['minimum'], prop['maximum']) or (value-prop['minimum']) % prop['step']:
                raise Rejected('Outside configured native range or step')
        return str(addr)
    return device['id']


def validate_scene(scene, devices, mode, *, is_new=False):
    if (not isinstance(scene, dict) or set(scene) != {'id', 'name', 'actions'}
            or not id_valid(scene['id']) or not label_valid(scene['name'])
            or not isinstance(scene['actions'], list) or not 1 <= len(scene['actions']) <= 5):
        raise Rejected('Expected one exact fixed scene with 1–5 actions')
    seen, physical_targets = set(), set()
    actions = []
    for a in scene['actions']:
        if (not isinstance(a, dict) or set(a) != {'device_id', 'operation', 'value'}
                or not id_valid(a['device_id']) or a['device_id'] in seen):
            raise Rejected('Scene requires distinct exact device IDs')
        d = devices.get(a['device_id'])
        if not d or d['kind'] not in {'light', 'fan'}:
            raise Rejected('Scene supports ordinary enrolled light and fan only')
        op, value = a['operation'], a['value']
        # Reuse existing pure Gateway range/enrollment validator directly.
        # It has no instance dependencies; no Gateway object, tokens or driver
        # initialization. Runtime preflight still revalidates actual capability.
        Gateway.check_value(None, d, op, value)
        if is_new:
            target = validate_new_target(mode, d, op, value)
            if target in physical_targets:
                raise Rejected('Do not target the same backend device twice')
            physical_targets.add(target)
        seen.add(a['device_id'])
        actions.append({'device_id': a['device_id'], 'operation': op, 'value': value})
    return {'id': scene['id'], 'name': scene['name'], 'actions': actions}


def plan(cfg, command, *, scene=None, scene_id=None):
    devices = validate_devices(cfg)
    mode = cfg['backend']
    old = cfg.get('scenes', [])
    if not isinstance(old, list) or len(old) > MAX_SCENES:
        raise Rejected('Invalid or oversized scene catalog')
    scenes = []
    seen = set()
    for current in old:
        checked = validate_scene(current, devices, mode)
        if checked['id'] in seen:
            raise Rejected('Duplicate existing scene ID')
        seen.add(checked['id'])
        scenes.append(checked)
    if command in ('add', 'replace'):
        if cfg.get('allow_writes') is not True:
            raise Rejected('Existing owner writes required; this tool never grants permissions')
        if scene_id is not None:
            raise Rejected('Use one exact scene file')
        proposed = validate_scene(scene, devices, mode, is_new=True)
        exists = proposed['id'] in seen
        if command == 'add':
            if exists or len(scenes) >= MAX_SCENES:
                raise Rejected('Scene exists or catalog is full')
            scenes.append(proposed)
        elif not exists:
            raise Rejected('Replace requires an existing exact scene ID')
        else:
            scenes = [proposed if row['id'] == proposed['id'] else row for row in scenes]
        count = len(proposed['actions'])
    elif command == 'remove':
        if scene is not None or not id_valid(scene_id) or scene_id not in seen:
            raise Rejected('Remove requires an existing exact scene ID')
        count = len(next(row for row in scenes if row['id'] == scene_id)['actions'])
        scenes = [row for row in scenes if row['id'] != scene_id]
    else:
        raise Rejected('Invalid scene edit')
    result = deepcopy(cfg)
    result['scenes'] = scenes
    report = {'operation': command, 'scene_count_before': len(old),
              'scene_count_after': len(scenes), 'affected_actions': count,
              'simulated': mode == 'demo', 'static_config_validation_only': True,
              'physical_verification': False, 'device_control_sent': False,
              'execution_ticket_created': False, 'permission_changed': False,
              'active_config_modified': False, 'preview_written': False,
              'owner_review_and_restart_required': True}
    return result, report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', required=True, type=Path, help='Existing owner-private absolute config path')
    p.add_argument('--output', type=Path, help='Explicitly write a new owner-private sibling config proposal')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ('add', 'replace'):
        sub.add_parser(name).add_argument('--scene-file', required=True, type=Path)
    sub.add_parser('remove').add_argument('--scene-id', required=True)
    a = p.parse_args(argv)
    try:
        path, cfg = private_json(a.config, MAX_CONFIG)
        scene = None
        if a.command in ('add', 'replace'):
            _, scene = private_json(a.scene_file, MAX_SCENE)
        result, report = plan(cfg, a.command, scene=scene,
                              scene_id=getattr(a, 'scene_id', None))
        if a.output is not None:
            out = a.output
            if (not out.is_absolute() or '..' in out.parts or out.parent != path.parent
                    or out.parent.resolve(strict=True) != out.parent or out.exists() or out.is_symlink()):
                raise Rejected('Use a new private sibling output path')
            # Never overwrite active config or grant a new token. Do not emit
            # config contents/names/IDs in the terminal receipt.
            data = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
            if len(data.encode('utf-8')) + 1 > MAX_CONFIG:
                raise Rejected('Output config exceeds size limit')
            new_preview_file(path, out, result)
            verify_private(out)
            report['preview_written'] = True
        print(json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False))
        return 0
    except (Rejected, PrivateFileError, OSError, RuntimeError, TypeError, ValueError,
            KeyError, AttributeError, RecursionError, OverflowError):
        print('Scene proposal refused. Verify exact existing grants, private input and new sibling output. No action sent.',
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
