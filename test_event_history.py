"""Bounded, privacy-minimizing event history from actual watcher event schema."""
import contextlib
from http.server import HTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import event_history as h
import mhomebento as gateway
import status_watch as w
from private_files import PrivateFileError, private_directory, verify_private

STAMP = '2026-12-30T12:00:00+00:00'
DEVICE = 'private_family_device_123'
STATE = {'event': 'state_change', 'time': STAMP, 'device_id': DEVICE,
         'previous': 'on', 'state': 'unknown', 'simulated': False, 'physical_verification': False}


def stream(*rows):
    return io.BytesIO(b''.join((json.dumps(r)+'\n').encode() for r in rows))


class EventHistoryTests(unittest.TestCase):
    def test_real_watcher_events_redacted_and_no_off_inference(self):
        watcher = w.DebouncedWatch(2)
        report = dict(w.failure_report(), status='simulation', ready=True, transport='verified', simulated=True)
        with patch.object(w, 'stamp', return_value=STAMP):
            watcher.success(report, {DEVICE: 'on'}, ('demo', 'read'))
            watcher.success(report, {DEVICE: 'unknown'}, ('demo', 'read'))
            change, = watcher.success(report, {DEVICE: 'unknown'}, ('demo', 'read'))
            watcher.fail(w.failure_report())
            outage, = watcher.fail(w.failure_report())
            recovered, = watcher.success(report, {DEVICE: 'on'}, ('demo', 'read'))
        events = h.capture(stream(change, outage, recovered))
        self.assertEqual(len(events), 3)
        self.assertNotIn(DEVICE, json.dumps(events))
        report = h.summarize(events)
        self.assertEqual(report['groups']['simulation']['state_transitions'], {'on -> unknown': 1})
        self.assertEqual(report['groups']['non_simulated_report']['watch_health_transitions'], {'not_ready': 1})
        self.assertEqual(report['groups']['simulation']['watch_health_transitions'], {'ready': 1})
        self.assertFalse(report['physical_verification'])
        self.assertFalse(report['source_authenticity_verified'])
        self.assertFalse(report['coverage_inferred'])
        pretty = h.pretty_report(report)
        self.assertIn('📜 MHomeBento', pretty)
        self.assertIn('on -> unknown: 1', pretty)
        self.assertNotIn(DEVICE, pretty)

    def test_empty_stream_does_not_infer_health_or_device_count(self):
        report = h.summarize(h.capture(io.BytesIO()))
        self.assertEqual(report['total_events'], 0)
        self.assertIsNone(report['first_event_utc'])
        self.assertFalse(report['coverage_inferred'])

    def test_rejects_unexpected_or_forged_fields_and_unsafe_types(self):
        for row in (dict(STATE, token='secret'), dict(STATE, physical_verification=True),
                    dict(STATE, simulated=1), dict(STATE, time='not-time'),
                    dict(STATE, time='2026-02-30T00:00:00+00:00'),
                    dict(STATE, time='2026-12-30T12:00:00+08:00'),
                    dict(STATE, previous='unknown'),
                    dict(STATE, state='private_name'), dict(STATE, state=[]),
                    dict(STATE, device_id='../bad'), dict(STATE, event='command')):
            with self.subTest(row=row), self.assertRaises(h.HistoryError):
                h.capture(stream(row))

    def test_failed_selected_scope_may_have_transport_ready(self):
        # Existing readiness means transport/directory, not selected sampling.
        row = dict(w.failure_report(), event='watch_health', transition='not_ready',
                   status='no_verified_devices', transport='verified', ready=True)
        self.assertEqual(h.capture(stream(row))[0]['transition'], 'not_ready')

    def test_rejects_invalid_json_duplicates_and_blank_or_excess_input(self):
        for raw in (b'\n', b'{}\n', b'{"event":"health","event":"state_change"}\n',
                    b'{"event":NaN}\n', b'a'*(h.MAX_LINE+1), b'\xff'):
            with self.subTest(raw=raw[:100]), self.assertRaises(h.HistoryError):
                h.capture(io.BytesIO(raw))
        with patch.object(h, 'MAX_EVENTS', 1), self.assertRaises(h.HistoryError):
            h.capture(stream(STATE, STATE))

    def test_archive_roundtrip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = private_directory(Path(tmp).resolve()/'private')
            file = directory/'events.json'
            events = h.capture(stream(STATE))
            h.write_archive(file, events)
            verify_private(file)
            self.assertNotIn(DEVICE, file.read_text())
            self.assertEqual(h.read_archive(file), events)
            with self.assertRaises(h.HistoryError):
                h.write_archive(file, [])
            self.assertEqual(h.read_archive(file), events)

    def test_archive_revalidates_and_refuses_raw_identifiers(self):
        raw = {'schema': h.SCHEMA, 'source': 'owner_supplied_watcher_output', 'events': [STATE]}
        with self.assertRaises(h.HistoryError):
            h.review(json.dumps(raw).encode())
        raw['events'] = [dict(h.validate_event(STATE), physical_verification=True)]
        with self.assertRaises(h.HistoryError):
            h.review(json.dumps(raw).encode())

    @unittest.skipIf(os.name == 'nt', 'POSIX path mode/link regression')
    def test_private_paths_and_hardlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = private_directory(Path(tmp).resolve()/'private')
            p = directory/'history.json'
            h.write_archive(p, h.capture(stream(STATE)))
            p.chmod(0o644)
            with self.assertRaises(PrivateFileError):
                h.read_archive(p)
            p.chmod(0o600)
            alias = directory/'alias.json'
            alias.symlink_to(p)
            with self.assertRaises(PrivateFileError):
                h.read_archive(alias)
            alias.unlink()
            os.link(p, alias)
            with self.assertRaises(h.HistoryError):
                h.read_archive(p)

    def test_actual_demo_mcp_watch_to_capture_entrypoints(self):
        # Actual local HTTP MCP and watcher CLI, no external account or writes.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()/'private'
            with contextlib.redirect_stdout(io.StringIO()):
                gateway.init(directory)
            cfg = json.loads((directory/'config.json').read_text(encoding='utf-8'))
            server = HTTPServer(('127.0.0.1', 0), gateway.Handler)
            try:
                cfg['allowed_hosts'] = [f'127.0.0.1:{server.server_port}']
                server.gateway = gateway.Gateway(cfg, directory)
                server.gateway.backend.set = lambda *_: self.fail('Unexpected write')
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    r = subprocess.run([sys.executable, str(Path(w.__file__).resolve()),
                                        '--once', '--jsonl', '--url',
                                        f'http://127.0.0.1:{server.server_port}/mcp',
                                        '--token-file', str(directory/'read.token')],
                                       capture_output=True, timeout=90)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    archive = directory/'owner-session.json'
                    a = subprocess.run([sys.executable, str(Path(h.__file__).resolve()), 'capture',
                                        '--out', str(archive)], input=r.stdout,
                                       capture_output=True, timeout=90)
                    self.assertEqual(a.returncode, 0, a.stderr)
                    report = json.loads(a.stdout)
                    self.assertEqual(report['groups']['simulation']['health_reports'], {'simulation': 1})
                    self.assertFalse(report['coverage_inferred'])
                    self.assertNotIn((directory/'read.token').read_text().strip(), archive.read_text())
                finally:
                    server.shutdown()
            finally:
                server.server_close()

    def test_actual_cli_capture_review_and_invalid_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = private_directory(Path(tmp).resolve()/'private')
            path = directory/'session.json'
            cli = [sys.executable, str(Path(h.__file__).resolve())]
            raw = stream(STATE).getvalue()
            result = subprocess.run(cli+['capture', '--out', str(path)], input=raw,
                                    capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(DEVICE.encode(), result.stdout)
            expected = json.loads(result.stdout)
            result = subprocess.run(cli+['review', '--input', str(path)],
                                    capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected)
            rejected = directory/'invalid.json'
            result = subprocess.run(cli+['capture', '--out', str(rejected)],
                                    input=raw + b'{"token":"secret"}\n', capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(rejected.exists())
            self.assertNotIn(b'secret', result.stderr)


if __name__ == '__main__':
    unittest.main()
