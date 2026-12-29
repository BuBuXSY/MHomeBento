#!/usr/bin/env python3
"""Local foreground read-only readiness probe and debounced state observer.

The observer is not a daemon, does not send notifications beyond stdout, never
changes configuration or appliances, and records no data outside process memory.
"""
import argparse
from datetime import datetime, timezone
import json
import re
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from mcp_client import LinkError, ReadLink
from mhomebento import ID_RE

MAX_SELECTED = 20
MAX_VISIBLE = 500  # gateway enrollment bound; never retain this entire list
VALID_STATES = frozenset({
    'on', 'off', 'idle', 'cool', 'heat', 'auto', 'heat_cool', 'fan_only', 'dry',
    'cleaning', 'paused', 'returning', 'docked', 'open', 'closed', 'opening',
    'closing', 'playing', 'buffering', 'standby', 'unknown', 'unavailable', 'offline',
})


class WatchError(Exception):
    """Known local refusal with a safe fixed diagnostic."""


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def validate_url(url):
    # A local monitor must never forward a household token to an arbitrary host.
    # No hostname/DNS resolution; the shared ReadLink also forbids redirects,
    # proxies, embedded credentials, queries, fragments and untrusted TLS.
    try:
        if not isinstance(url, str) or not re.fullmatch(r'https?://(?:127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?/mcp', url):
            raise ValueError()
        u = urlsplit(url)
        if (u.scheme not in {'http', 'https'} or u.hostname not in {'127.0.0.1', '::1'}
                or u.username is not None or u.password is not None or u.path != '/mcp'
                or u.query or u.fragment or (u.port is not None and not 1 <= u.port <= 65535)):
            raise ValueError()
    except (TypeError, ValueError):
        raise WatchError('Use a numeric local loopback MCP URL (127.0.0.1 or ::1).') from None


def safe_state(value):
    # Never write an arbitrary sensor value, attribute, timestamp or payload.
    # Only documented fixed categories are emitted, with unknown distinct from off.
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        return 'unknown'
    if value in VALID_STATES:
        return value
    if any(ord(ch) < 32 or 127 <= ord(ch) <= 159 for ch in value):
        return 'unknown'
    return 'reported'  # a noncategorical value (e.g. sensor reading) exists


def read_tool(link, name, args=None):
    if name not in {'get_connection_status', 'list_devices', 'get_device_state'} or name not in link.available:
        raise WatchError('Required read-only tool is not available.')
    return link.decode_tool(link.remote_tool(name, args or {}))


def health(link, *, require_real=False):
    """Verify current authenticated read role and distinguish transport/directory.

    Returned record deliberately excludes raw returned metadata, private IDs and
    server-provided arbitrary strings. A demo/standalone status is never real.
    """
    report = link.check(expected_role='read_only')
    info = report['gateway']
    backend = info.get('backend')
    scope = info.get('scope')
    status = read_tool(link, 'get_connection_status')
    if status.get('backend') != backend or status.get('mcp_authenticated') is not True:
        raise LinkError('Invalid readiness response')
    real = False
    if backend == 'standalone' and scope == 'awaiting_official_authorization':
        if (status.get('directory_status') != 'not_connected' or
                status.get('xiaomi_account_status') != 'awaiting_official_authorization' or
                status.get('home_access_verified') is not False):
            raise LinkError('Inconsistent independent readiness response')
        state = 'authorization_pending'
    elif backend == 'demo' and scope == 'simulation' and info.get('simulated') is True:
        if status.get('directory_status') != 'simulation':
            raise LinkError('Inconsistent simulation readiness response')
        state = 'simulation'
    elif backend == 'ha' and scope == 'xiaomi_home_only' and info.get('simulated') is False:
        count = status.get('enrolled_verified')
        total = status.get('enrolled_total')
        if status.get('directory_status') == 'accessible':
            if (type(count) is not int or type(total) is not int or count < 0 or
                    total < count or total != info.get('devices')):
                raise LinkError('Invalid official directory counts')
            real = count > 0
            state = 'official_directory_ready' if real else 'no_verified_devices'
        elif status.get('directory_status') == 'unavailable':
            state = 'directory_unavailable'
        else:
            raise LinkError('Invalid official directory status')
    elif backend == 'miot_lan' and scope == 'experimental_mi_home':
        if type(info.get('devices')) is not int or info['devices'] < 0 or status.get('directory_status') != 'experimental_not_checked':
            raise LinkError('Invalid local enrollment status')
        state = 'local_enrollment_ready' if info['devices'] else 'no_local_enrollment'
    elif backend == 'community_cloud' and scope == 'experimental_mi_home':
        if status.get('directory_status') == 'community_accessible':
            count, total = status.get('enrolled_verified'), status.get('enrolled_total')
            if type(count) is not int or type(total) is not int or not 0 <= count <= total or total != info.get('devices'):
                raise LinkError('Invalid community directory counts')
            state = 'community_directory_ready' if count else 'no_verified_community_devices'
        elif status.get('directory_status') == 'unavailable':state='directory_unavailable'
        else:raise LinkError('Invalid community directory status')
    elif backend == 'mijia_cloud' and scope == 'experimental_mi_home':
        state = 'experimental_not_monitored'
    else:
        raise LinkError('Unknown gateway scope')
    healthy = real if require_real else state != 'directory_unavailable'
    # Even real directory access proves neither the current Xiaomi OAuth token
    # nor physical state. The caller chooses an exit code using `ready` only.
    return {'event': 'health', 'time': stamp(), 'transport': 'verified',
            'status': state, 'ready': healthy, 'real_directory_verified': real,
            'physical_verification': False, 'simulated': state == 'simulation'}


def visible_ids(link):
    rows = read_tool(link, 'list_devices').get('devices')
    if not isinstance(rows, list) or len(rows) > MAX_VISIBLE:
        raise LinkError('Invalid or oversized device directory')
    ids = set()
    for row in rows:
        did = row.get('id') if isinstance(row, dict) else None
        if not isinstance(did, str) or not ID_RE.fullmatch(did) or did in ids:
            raise LinkError('Invalid or duplicate device identity')
        ids.add(did)
    return ids


def sample(link, selected, all_visible, *, require_real=False):
    """Read only the selected, currently visible device IDs. No raw metadata retained."""
    report = health(link, require_real=require_real)
    if report['status'] == 'authorization_pending':
        raise WatchError('Standalone authorization pending; no device access.')
    if report['status'] in {'experimental_not_monitored', 'community_directory_ready', 'no_verified_community_devices'}:
        raise WatchError('Cloud polling is not enabled; use bounded manual reads.')
    if not report['ready'] or report['status'] not in {'simulation', 'official_directory_ready', 'local_enrollment_ready'}:
        return report, None, None
    ids = visible_ids(link)
    watch_ids = ids if all_visible else ids.intersection(selected)
    if len(watch_ids) > MAX_SELECTED:
        raise WatchError('Too many visible devices; select at most 20 exact device IDs.')
    if not watch_ids or (not all_visible and watch_ids != set(selected)):
        # A previously visible ID may have been revoked. Do not expose its
        # old state or identifier as a device event; discard previous baseline.
        return dict(report, status='selected_scope_incomplete', ready=False), None, None
    states = {}
    for did in sorted(watch_ids):
        data = read_tool(link, 'get_device_state', {'device_id': did})
        row = data.get('device')
        if not isinstance(row, dict) or row.get('id') != did:
            raise LinkError('Device identity mismatch')
        states[did] = safe_state(data.get('state'))
    # The gateway enforces scope on each tool call. Recheck the current list
    # before releasing a state event; never include IDs that were revoked or
    # removed between the initial list and a state read.
    current = visible_ids(link)
    states = {did: value for did, value in states.items() if did in current}
    if not states or (not all_visible and set(states) != set(selected)):
        return dict(report, status='selected_scope_incomplete', ready=False), None, None
    info = link.info
    identity = (info.get('backend'), info.get('client_id'))
    return report, states, identity


class DebouncedWatch:
    """At most MAX_SELECTED device baselines and pending candidates in memory."""
    def __init__(self, stable_polls=2):
        if type(stable_polls) is not int or not 2 <= stable_polls <= 5:
            raise WatchError('Stable polls must be 2–5.')
        self.stable_polls = stable_polls
        self.base = {}
        self.pending = {}
        self.identity = None
        self.failed = 0
        self.outage_announced = False

    def clear(self):
        self.base.clear()
        self.pending.clear()
        self.identity = None

    def fail(self, report):
        self.clear()  # never infer a transition during missed samples
        self.failed = min(self.failed + 1, 5)
        if self.failed >= self.stable_polls and not self.outage_announced:
            self.outage_announced = True
            return [dict(report, event='watch_health', transition='not_ready')]
        return []

    def success(self, report, states, identity):
        if len(states) > MAX_SELECTED:
            raise WatchError('Too many devices in one watch sample.')
        events = []
        if self.outage_announced:
            events.append(dict(report, event='watch_health', transition='ready'))
        self.failed = 0
        self.outage_announced = False
        if self.identity != identity:
            self.clear()
        self.identity = identity
        # Missing/removed device -> silently forget, never report off or old
        # metadata to a credential after it no longer sees the device.
        for did in set(self.base) - set(states):
            self.base.pop(did, None)
            self.pending.pop(did, None)
        for did, state in sorted(states.items()):
            if did not in self.base:
                self.base[did] = state  # initial/re-added baseline silent
                continue
            previous = self.base[did]
            if state == previous:
                self.pending.pop(did, None)
                continue
            candidate, count = self.pending.get(did, (None, 0))
            count = count + 1 if candidate == state else 1
            if count < self.stable_polls:
                self.pending[did] = (state, count)
                continue
            self.pending.pop(did, None)
            self.base[did] = state
            events.append({'event': 'state_change', 'time': stamp(), 'device_id': did,
                           'previous': previous, 'state': state,
                           'simulated': report['simulated'], 'physical_verification': False})
        return events


def failure_report():
    return {'event': 'health', 'time': stamp(), 'transport': 'not_verified',
            'status': 'connection_or_read_failed', 'ready': False,
            'real_directory_verified': False, 'physical_verification': False,
            'simulated': False}


def make_link(url, token_file):
    validate_url(url)
    if token_file.name == 'control.token':
        raise WatchError('Refusing a control credential. Use a read-only credential.')
    # Existing secret_file validates private ownership/ACL. Bound local token input
    # before reading; do not echo paths, values or HTTP error responses.
    if token_file.lstat().st_size > 8192:
        raise WatchError('Read token file exceeds size limit.')
    return ReadLink(url, token_file)


def poll(args):
    # Reconnect with the current local credential each poll (token rotation,
    # revocation or restart). ReadLink rejects control credentials at check().
    try:
        link = make_link(args.url, args.token_file)
        if args.once:
            return health(link, require_real=args.require_real_directory), None, None
        return sample(link, set(args.device), args.all_visible, require_real=args.require_real_directory)
    except LinkError as exc:
        if str(exc) == 'Refusing a control token. Use the separate read token.':
            raise WatchError('Refusing a control credential. Use a read-only credential.') from None
        return failure_report(), None, None
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return failure_report(), None, None


def emit(record, jsonl):
    if jsonl:
        print(json.dumps(record, ensure_ascii=True, allow_nan=False, separators=(',', ':')), flush=True)
    elif record['event'] == 'state_change':
        scope = 'simulation' if record['simulated'] else 'reported, not physical verification'
        print(f"{record['time']} {record['device_id']}: {record['previous']} -> {record['state']} ({scope})", flush=True)
    else:
        # All statuses are locally generated enums; never print arbitrary remote text.
        print(f"{record['time']} {record.get('transition', 'readiness')}: {record['status']} "
              f"(transport={record['transport']}, real_directory={str(record['real_directory_verified']).lower()})", flush=True)


def backoff(interval, failures):
    return min(300, interval * (2 ** min(max(failures, 0), 5)))


def main(argv=None):
    p = argparse.ArgumentParser(description='MHomeBento local read-only readiness and foreground state watch')
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--once', action='store_true', help='Print a readiness report; no device reads')
    mode.add_argument('--watch', action='store_true', help='Explicit foreground watch; initial states are silent')
    p.add_argument('--url', default='http://127.0.0.1:9271/mcp')
    p.add_argument('--token-file', type=Path, default=Path('config/read.token'))
    p.add_argument('--require-real-directory', action='store_true', help='Require accessible official HA directory with at least one verified enrollment')
    p.add_argument('--wait-ready', type=int, help='--once only: retry for up to this many seconds (1–300, plus any in-flight request)')
    p.add_argument('--device', action='append', default=[], help='--watch: exact enrolled ID, repeat for up to 20')
    p.add_argument('--all-visible', action='store_true', help='--watch: explicitly monitor all currently visible devices (max 20)')
    p.add_argument('--interval', type=int, default=60, help='Polling interval 15–300 seconds, after each complete read')
    p.add_argument('--stable-polls', type=int, default=2, help='Consecutive identical new samples, 2–5')
    p.add_argument('--max-polls', type=int, help='Optional bounded foreground iterations (1–10000)')
    p.add_argument('--jsonl', action='store_true', help='JSON Lines stdout for owner-controlled local tooling')
    a = p.parse_args(argv)
    try:
        validate_url(a.url)
        if not 15 <= a.interval <= 300 or not 2 <= a.stable_polls <= 5:
            raise WatchError('Interval must be 15–300 seconds and stable polls 2–5.')
        if a.wait_ready is not None and (not a.once or not 1 <= a.wait_ready <= 300):
            raise WatchError('Wait-ready requires --once and 1–300 seconds.')
        if a.max_polls is not None and (not a.watch or not 1 <= a.max_polls <= 10000):
            raise WatchError('Max-polls requires --watch and 1–10000 iterations.')
        if a.once and (a.device or a.all_visible):
            raise WatchError('Device selection requires --watch.')
        if a.watch:
            if bool(a.device) == a.all_visible or len(a.device) > MAX_SELECTED or len(set(a.device)) != len(a.device) or any(not ID_RE.fullmatch(x) for x in a.device):
                raise WatchError('Use unique exact --device IDs (max 20) or explicit --all-visible.')
        if a.once:
            deadline = time.monotonic() + (a.wait_ready or 0)
            delay = 2
            while True:
                report, _, _ = poll(a)
                remaining = deadline - time.monotonic()
                if report['ready'] or remaining <= 0:
                    emit(report, a.jsonl)
                    return 0 if report['ready'] else 1
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, 30)
        watcher = DebouncedWatch(a.stable_polls)
        iterations = 0
        while True:
            report, states, identity = poll(a)
            if states is None:
                events = watcher.fail(report)
            else:
                events = watcher.success(report, states, identity)
            for event in events:
                emit(event, a.jsonl)
            iterations += 1
            if a.max_polls is not None and iterations >= a.max_polls:
                return 0 if report['ready'] else 1
            time.sleep(backoff(a.interval, watcher.failed))
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:
        return 1  # the receiving program closed; never continue unseen polling
    except WatchError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
