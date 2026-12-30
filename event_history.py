#!/usr/bin/env python3
"""Offline, owner-invoked review of bounded local status_watch JSON Lines.

No gateway/network access, subscriptions, actions, credentials or background
polling. A capture strips device IDs; an optional private archive is created
only after the finite input has been validated. Logs are reports, not proof.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import re
import stat
import sys

from mhomebento import ID_RE
from private_files import PrivateFileError, verify_private, write_private_new
from status_watch import VALID_STATES

SCHEMA = 'mhomebento-local-event-history-v1'
MAX_EVENTS = 2000
MAX_LINE = 4096
MAX_BYTES = 4 * 1024 * 1024
STATES = VALID_STATES | {'reported'}
STATUSES = frozenset({
    'authorization_pending', 'simulation', 'official_directory_ready',
    'no_verified_devices', 'directory_unavailable', 'local_enrollment_ready',
    'no_local_enrollment', 'community_directory_ready', 'no_verified_community_devices',
    'experimental_not_monitored', 'selected_scope_incomplete',
    'connection_or_read_failed',
})
STATE_FIELDS = {'event', 'time', 'device_id', 'previous', 'state',
                'simulated', 'physical_verification'}
HEALTH_FIELDS = {'event', 'time', 'transport', 'status', 'ready',
                 'real_directory_verified', 'physical_verification', 'simulated'}


class HistoryError(Exception):
    """Fixed local diagnostic; never include a raw event or path."""


def pairs(items):
    ret = {}
    for key, value in items:
        if key in ret:
            raise HistoryError('Duplicate JSON field.')
        ret[key] = value
    return ret


def bad_number(_):
    raise HistoryError('Nonfinite JSON number.')


def load_json(raw):
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=bad_number)
    except (UnicodeError, ValueError, TypeError, RecursionError):
        raise HistoryError('Invalid event JSON.') from None


def timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\+00:00|Z)', value):
        raise HistoryError('Expected watcher UTC timestamp.')
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise HistoryError('Expected watcher UTC timestamp.') from None
    return d.astimezone(timezone.utc).isoformat(timespec='seconds')


def validate_event(value, *, archived=False):
    """Accept only existing watcher schemas; reconstruct allowlisted records."""
    if not isinstance(value, dict):
        raise HistoryError('Invalid event object.')
    kind = value.get('event')
    if kind == 'state_change':
        fields = STATE_FIELDS - ({'device_id'} if archived else set())
    elif kind in ('health', 'watch_health'):
        fields = HEALTH_FIELDS | ({'transition'} if kind == 'watch_health' else set())
    else:
        raise HistoryError('Unsupported watcher event type.')
    if set(value) != fields:
        raise HistoryError('Unexpected or missing event fields.')
    if type(value['simulated']) is not bool or value['physical_verification'] is not False:
        raise HistoryError('Invalid observation evidence flags.')
    event = {'event': kind, 'time': timestamp(value['time']),
             'simulated': value['simulated'], 'physical_verification': False}
    if kind == 'state_change':
        if not archived and (not isinstance(value['device_id'], str) or
                             not ID_RE.fullmatch(value['device_id'])):
            raise HistoryError('Invalid watcher device identity.')
        previous, state = value['previous'], value['state']
        if (not isinstance(previous, str) or not isinstance(state, str) or
                previous not in STATES or state not in STATES or previous == state):
            raise HistoryError('Invalid categorical state transition.')
        event.update(previous=previous, state=state)
    else:
        if (not isinstance(value['transport'], str) or value['transport'] not in
                ('verified', 'not_verified') or not isinstance(value['status'], str) or
                value['status'] not in STATUSES or type(value['ready']) is not bool or
                type(value['real_directory_verified']) is not bool):
            raise HistoryError('Invalid watcher health evidence.')
        if (value['transport'] == 'not_verified' and value['ready'] or
                value['simulated'] and value['real_directory_verified']):
            raise HistoryError('Inconsistent watcher health evidence.')
        event.update(transport=value['transport'], status=value['status'], ready=value['ready'],
                     real_directory_verified=value['real_directory_verified'])
        if kind == 'watch_health':
            transition = value['transition']
            if transition not in ('ready', 'not_ready') or (transition == 'ready' and not value['ready']):
                raise HistoryError('Invalid watcher health transition.')
            event['transition'] = transition
    return event


def capture(stream):
    events = []
    total = 0
    while True:
        raw = stream.readline(MAX_LINE + 1)
        if not raw:
            return events
        total += len(raw)
        if len(raw) > MAX_LINE or total > MAX_BYTES or len(events) >= MAX_EVENTS:
            raise HistoryError('Capture limit exceeded; use a shorter finite watch.')
        if not raw.strip():
            raise HistoryError('Invalid blank watcher record.')
        events.append(validate_event(load_json(raw)))


def review(data):
    root = load_json(data)
    if (not isinstance(root, dict) or set(root) != {'schema', 'source', 'events'}
            or root['schema'] != SCHEMA or root['source'] != 'owner_supplied_watcher_output'
            or not isinstance(root['events'], list) or len(root['events']) > MAX_EVENTS):
        raise HistoryError('Invalid local history archive.')
    return [validate_event(e, archived=True) for e in root['events']]


def summarize(events):
    # Keep simulations and non-simulation reports separate. No reconstructed
    # device count, transition duration, causal attribution, or online claim.
    groups = {}
    for mode in ('simulation', 'non_simulated_report'):
        items = [row for row in events if row['simulated'] == (mode == 'simulation')]
        transitions = Counter(row['previous'] + ' -> ' + row['state']
                              for row in items if row['event'] == 'state_change')
        statuses = Counter(row['status'] for row in items if row['event'] != 'state_change')
        health = Counter(row['transition'] for row in items if row['event'] == 'watch_health')
        days = Counter(row['time'][:10] for row in items)
        groups[mode] = {'event_count': len(items), 'state_transitions': dict(sorted(transitions.items())),
                        'health_reports': dict(sorted(statuses.items())),
                        'watch_health_transitions': dict(sorted(health.items())),
                        'events_by_utc_day': dict(sorted(days.items()))}
    return {'schema': SCHEMA, 'source': 'owner_supplied_watcher_output',
            'physical_verification': False, 'source_authenticity_verified': False,
            'total_events': len(events), 'first_event_utc': min((e['time'] for e in events), default=None),
            'last_event_utc': max((e['time'] for e in events), default=None),
            'groups': groups, 'coverage_inferred': False}


def pretty_report(report):
    lines = ["📜 MHomeBento · 本地状态历史 / Local event history",
             f"📊 收到 / Received: {report['total_events']} events",
             f"🕐 UTC: {report['first_event_utc'] or '—'} → {report['last_event_utc'] or '—'}"]
    for mode, label in (('simulation', '🧪 模拟 / Simulation'),
                        ('non_simulated_report', '📡 非模拟报告 / Non-simulated reports')):
        group = report['groups'][mode]
        lines.append(f"\n{label}: {group['event_count']}")
        for key, heading in (('state_transitions', '状态变化 / State'),
                             ('health_reports', '就绪记录 / Health'),
                             ('watch_health_transitions', '健康变化 / Watch health'),
                             ('events_by_utc_day', '每日记录 / UTC days')):
            if group[key]:
                lines.append('  ' + heading)
                lines.extend(f"    {value}: {count}" for value, count in group[key].items())
    lines.append("\n⚠️ 仅事件报告，不能证明观察完整、设备在线或物理执行。")
    return "\n".join(lines)


def private_path(path, *, new=False):
    # Dedicated private local directory, not a symlink/reparse or ambiguous path.
    if (not path.is_absolute() or '..' in path.parts or
            path.parent.resolve(strict=True) != path.parent):
        raise HistoryError('Use an absolute path in a physical private directory.')
    verify_private(path.parent, directory=True)
    if new:
        if path.exists() or path.is_symlink():
            raise HistoryError('Choose a new history file; never overwrite or append.')
    else:
        verify_private(path)
        meta = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(meta.st_mode) or
                meta.st_nlink != 1 or meta.st_size > MAX_BYTES):
            raise HistoryError('Invalid or excessive private history file.')
    return path


def write_archive(path, events):
    path = private_path(path, new=True)
    payload = json.dumps({'schema': SCHEMA, 'source': 'owner_supplied_watcher_output',
                          'events': events}, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    if len(payload.encode('utf-8')) + 1 > MAX_BYTES:
        raise HistoryError('History archive exceeds size limit.')
    write_private_new(path, payload)
    verify_private(path)


def read_archive(path):
    path = private_path(path)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags), 'rb') as f:
        meta = os.fstat(f.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > MAX_BYTES:
            raise HistoryError('Invalid or excessive private history file.')
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HistoryError('History archive exceeds size limit.')
    return review(data)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    c = sub.add_parser('capture', help='Read a finite status_watch JSONL stream from stdin')
    c.add_argument('--out', type=Path, help='Optional new absolute history file in private directory')
    r = sub.add_parser('review', help='Offline review of an existing private archive')
    r.add_argument('--input', type=Path, required=True)
    for command in (c, r):
        command.add_argument('--pretty', action='store_true', help='Human-readable bilingual summary instead of JSON')
    a = p.parse_args(argv)
    try:
        if a.command == 'capture':
            if a.out is not None:
                private_path(a.out, new=True)
            if sys.stdin.isatty():
                raise HistoryError('Pipe a finite status_watch --jsonl stream into stdin.')
            events = capture(sys.stdin.buffer)
            if a.out is not None:
                write_archive(a.out, events)
        else:
            events = read_archive(a.input)
        summary = summarize(events)
        print(pretty_report(summary) if a.pretty else json.dumps(summary, ensure_ascii=True, indent=2, allow_nan=False))
        return 0
    except (OSError, RuntimeError, PrivateFileError, HistoryError, TypeError, ValueError, RecursionError):
        # Do not print raw filesystem paths, input data or remote text.
        print('History refused: check a finite valid watcher stream, private physical path, and limits.',
              file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
