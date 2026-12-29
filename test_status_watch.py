"""Read-only status watcher regression; no real devices, accounts or remote services."""
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import mhomebento as h
from mcp_client import ReadLink, LinkError
import status_watch as w

LAMP = 'living_room_light'
SENSOR = 'room_temperature'


class WatchUnitTests(unittest.TestCase):
    def setUp(self):
        self.watch = w.DebouncedWatch()
        self.report = {'simulated': False, 'ready': True, 'status': 'official_directory_ready',
                       'transport': 'verified', 'real_directory_verified': True, 'physical_verification': False}
        self.identity = ('ha', 'owner')

    def observe(self, values):
        return self.watch.success(self.report, values, self.identity)

    def test_loopback_only_even_https_no_unsafe_url(self):
        for u in ('http://127.0.0.1:9271/mcp', 'https://[::1]:9271/mcp', 'http://127.0.0.1/mcp'):
            w.validate_url(u)
        for u in ('https://example.com/mcp', 'http://192.168.1.4/mcp', 'http://localhost/mcp',
                  'http://127.0.0.1:0/mcp', 'http://127.0.0.1:65536/mcp', 'http://user@127.0.0.1/mcp',
                  'http://127.0.0.1/mcp?x=1', 'http://127.0.0.1/mcp#x', 'http://127.0.0.1\n/mcp',
                  'http://127.0.0.1:/mcp', 'http://127.0.0.1/other', 'file:///etc/passwd'):
            with self.subTest(url=u), self.assertRaises(w.WatchError):
                w.validate_url(u)

    def test_initial_baseline_silent_and_repeated_change_once(self):
        self.assertEqual(self.observe({LAMP: 'off'}), [])
        self.assertEqual(self.observe({LAMP: 'on'}), [])
        event, = self.observe({LAMP: 'on'})
        self.assertEqual((event['previous'], event['state'], event['device_id']), ('off', 'on', LAMP))
        self.assertFalse(event['physical_verification'])
        self.assertEqual(self.observe({LAMP: 'on'}), [])

    def test_flapping_not_reported(self):
        self.observe({LAMP: 'off'})
        for x in ('on', 'off', 'on', 'off', 'unavailable', 'unknown', 'off'):
            self.assertEqual(self.observe({LAMP: x}), [])

    def test_unknown_and_unavailable_never_infer_off(self):
        self.observe({LAMP: 'on'})
        self.assertEqual(self.observe({LAMP: 'unavailable'}), [])
        event, = self.observe({LAMP: 'unavailable'})
        self.assertEqual((event['previous'], event['state']), ('on', 'unavailable'))
        self.observe({LAMP: 'unknown'})
        event, = self.observe({LAMP: 'unknown'})
        self.assertEqual((event['previous'], event['state']), ('unavailable', 'unknown'))
        self.assertEqual(w.safe_state(None), 'unknown')
        self.assertEqual(w.safe_state('offline'), 'offline')

    def test_numeric_private_and_untrusted_state_not_emitted(self):
        for state in ('24.1', '-5.5', 'abc-secret', 'New custom state'):
            self.assertEqual(w.safe_state(state), 'reported')
        for state in ('\x1b[2J', '', ' ', {}, 0, 'x'*121):
            self.assertEqual(w.safe_state(state), 'unknown')
        self.observe({SENSOR: w.safe_state('24.1')})
        self.assertEqual(self.observe({SENSOR: w.safe_state('24.2')}), [])

    def test_missing_and_readded_identity_rebaselines_silently(self):
        self.observe({LAMP: 'off', SENSOR: 'reported'})
        self.observe({LAMP: 'on', SENSOR: 'reported'})
        self.assertEqual(self.observe({SENSOR: 'reported'}), [])
        self.assertNotIn(LAMP, self.watch.base)
        self.assertNotIn(LAMP, self.watch.pending)
        self.assertEqual(self.observe({LAMP: 'on', SENSOR: 'reported'}), [])
        self.assertEqual(self.observe({LAMP: 'on'}), [])

    def test_auth_identity_change_discard_baseline(self):
        self.observe({LAMP: 'off'})
        self.observe({LAMP: 'on'})
        self.identity = ('ha', 'another-role')
        self.assertEqual(self.observe({LAMP: 'on'}), [])
        self.assertEqual(self.observe({LAMP: 'on'}), [])

    def test_outage_and_recovery_dedup_rebaseline(self):
        self.observe({LAMP: 'off'})
        self.observe({LAMP: 'on'})
        self.assertEqual(self.watch.fail(w.failure_report()), [])
        event, = self.watch.fail(w.failure_report())
        self.assertEqual(event['transition'], 'not_ready')
        for _ in range(10):
            self.assertEqual(self.watch.fail(w.failure_report()), [])
        self.assertEqual(self.watch.failed, 5)
        event, = self.observe({LAMP: 'on'})
        self.assertEqual((event['event'], event['transition']), ('watch_health', 'ready'))
        self.assertEqual(self.observe({LAMP: 'on'}), [])
        self.assertEqual(self.observe({LAMP: 'off'}), [])
        event, = self.observe({LAMP: 'off'})
        self.assertEqual(event['state'], 'off')

    def test_backoff_and_state_bounded(self):
        self.assertEqual([w.backoff(60, n) for n in (0,1,2,3,99)], [60,120,240,300,300])
        with self.assertRaises(w.WatchError):
            self.observe({f'd{i}': 'off' for i in range(21)})

    def test_invalid_flags_fail_before_link(self):
        for args in (('--once', '--device', LAMP), ('--watch',), ('--watch', '--device', '*'),
                     ('--watch', '--device', LAMP, '--all-visible'), ('--watch', '--device', LAMP, '--device', LAMP),
                     ('--once', '--interval', '1'), ('--once', '--wait-ready', '301'), ('--watch', '--device', LAMP, '--wait-ready', '1')):
            with self.subTest(args=args), patch.object(w, 'make_link', side_effect=AssertionError('must not connect')), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(w.main(list(args)), 1)

    def test_official_directory_readiness_counts_are_not_physical_verification(self):
        class Fake:
            def check(self, expected_role):
                self.info = {'backend':'ha', 'scope':'xiaomi_home_only', 'simulated':False, 'devices':2}
                return {'gateway':self.info}
        link = Fake()
        base = {'backend':'ha', 'mcp_authenticated':True, 'directory_status':'accessible', 'enrolled_total':2}
        for count, expected in ((0, 'no_verified_devices'), (1, 'official_directory_ready')):
            with patch.object(w, 'read_tool', return_value=dict(base, enrolled_verified=count)):
                report = w.health(link, require_real=True)
                self.assertEqual(report['status'], expected)
                self.assertEqual(report['ready'], count == 1)
                self.assertEqual(report['real_directory_verified'], count == 1)
                self.assertFalse(report['physical_verification'])
        with patch.object(w, 'read_tool', return_value=dict(base, directory_status='unavailable')):
            self.assertFalse(w.health(link)['ready'])
        for count in (True, -1, 3, '1'):
            with patch.object(w, 'read_tool', return_value=dict(base, enrolled_verified=count)), self.assertRaises(LinkError):
                w.health(link, require_real=True)

    def test_readiness_wait_retries_then_returns_success_no_intermediate_output(self):
        reports = [(w.failure_report(), None, None), (self.report, None, None)]
        with patch.object(w, 'poll', side_effect=reports) as poll, patch.object(w.time, 'sleep') as sleep, contextlib.redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(w.main(['--once', '--wait-ready', '10', '--jsonl']), 0)
        self.assertEqual(poll.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(len(stdout.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(stdout.getvalue())['status'], 'official_directory_ready')


class WatchHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'private'
        with contextlib.redirect_stdout(io.StringIO()):
            h.init(self.root)
        self.cfg = json.loads((self.root/'config.json').read_text(encoding='utf-8'))
        self.cfg['allow_writes'] = True
        h.write_new(self.root/'client-viewer.token', 'x'*48)
        self.cfg['clients'] = [{'id':'viewer', 'token_file':'client-viewer.token',
                                'expires_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),
                                'devices':{LAMP:[]}}]
        self.s = HTTPServer(('127.0.0.1', 0), h.Handler)
        self.cfg['allowed_hosts'] = [f'127.0.0.1:{self.s.server_port}']
        self.s.gateway = h.Gateway(self.cfg, self.root)
        self.s.gateway.backend.set = lambda *_: self.fail('No appliance or demo control allowed by watcher')
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.url = f'http://127.0.0.1:{self.s.server_port}/mcp'
        self.token = self.root/'read.token'

    def link(self, token=None):
        return ReadLink(self.url, token or self.token)

    def cli(self, *args, token=None):
        return subprocess.run([sys.executable, str(Path(w.__file__).resolve()), '--url', self.url,
                               '--token-file', str(token or self.token), *args], capture_output=True, text=True, encoding='utf-8', timeout=30)

    def test_demo_once_actual_mcp_and_no_secret_or_device_state(self):
        p = self.cli('--once', '--jsonl')
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report['status'], 'simulation')
        self.assertTrue(report['simulated'])
        self.assertFalse(report['real_directory_verified'])
        for private in (LAMP, SENSOR, '24.1', self.token.read_text().strip()):
            self.assertNotIn(private, p.stdout+p.stderr)
        p = self.cli('--once', '--require-real-directory', '--jsonl')
        self.assertEqual(p.returncode, 1)
        self.assertFalse(json.loads(p.stdout)['ready'])

    def test_watch_cli_baseline_silent_and_real_demo_samples(self):
        p = self.cli('--watch', '--device', LAMP, '--max-polls', '1', '--jsonl')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, '')
        watcher = w.DebouncedWatch()
        def sample():
            report, states, ident = w.sample(self.link(), {LAMP}, False)
            self.assertEqual(set(states), {LAMP})
            return watcher.success(report, states, ident)
        self.assertEqual(sample(), [])
        # Only mutate synthetic fixture state, never invoke an MCP write.
        self.s.gateway.backend.states[LAMP]['state'] = 'on'
        self.assertEqual(sample(), [])
        event, = sample()
        self.assertEqual((event['previous'], event['state'], event['simulated']), ('off','on',True))
        self.assertFalse(event['physical_verification'])
        self.assertEqual(sample(), [])

    def test_scoped_credential_and_missing_never_leak_hidden_state(self):
        tok = self.root/'client-viewer.token'
        report, states, ident = w.sample(self.link(tok), set(), True)
        self.assertEqual(states, {LAMP:'off'})
        self.assertEqual(ident, ('demo', 'viewer'))
        report, states, ident = w.sample(self.link(tok), {LAMP, SENSOR}, False)
        self.assertIsNone(states)
        self.assertEqual(report['status'], 'selected_scope_incomplete')
        self.assertFalse(report['ready'])
        p = self.cli('--watch', '--device', SENSOR, '--max-polls', '1', '--jsonl', token=tok)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout, '')
        self.assertNotIn(SENSOR, p.stderr)

    def test_control_credential_and_wrong_secret_refused(self):
        p = self.cli('--once', '--jsonl', token=self.root/'control.token')
        self.assertEqual(p.returncode, 1)
        self.assertIn('Refusing a control credential', p.stderr)
        self.assertNotIn((self.root/'control.token').read_text().strip(), p.stdout+p.stderr)
        h.write_new(self.root/'alias.token', (self.root/'control.token').read_text().strip())
        p = self.cli('--once', '--jsonl', token=self.root/'alias.token')
        self.assertEqual(p.returncode, 1)
        self.assertIn('Refusing a control credential', p.stderr)
        h.write_new(self.root/'invalid.token', 'a'*48)
        p = self.cli('--once', '--jsonl', token=self.root/'invalid.token')
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)['transport'], 'not_verified')
        self.assertNotIn('a'*48, p.stdout+p.stderr)

    def test_standalone_pending_is_transport_only(self):
        standalone = Path(self.tmp.name)/'independent'
        with contextlib.redirect_stdout(io.StringIO()):
            h.init(standalone, 'standalone')
        cfg = json.loads((standalone/'config.json').read_text(encoding='utf-8'))
        cfg['allowed_hosts'] = self.cfg['allowed_hosts']
        self.s.gateway = h.Gateway(cfg, standalone)
        token = standalone/'read.token'
        p = self.cli('--once', '--jsonl', token=token)
        self.assertEqual(p.returncode, 0, p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report['status'], 'authorization_pending')
        self.assertEqual(report['transport'], 'verified')
        self.assertFalse(report['real_directory_verified'])
        p = self.cli('--once', '--require-real-directory', '--jsonl', token=token)
        self.assertEqual(p.returncode, 1)
        p = self.cli('--watch', '--device', LAMP, '--max-polls', '1', '--jsonl', token=token)
        self.assertEqual(p.returncode, 1)
        self.assertIn('no device access', p.stderr)

    def test_malformed_identity_fails_closed_and_revocation_discards_sample(self):
        link = self.link()
        orig = w.read_tool
        def wrong(l, name, args=None):
            if name == 'get_device_state':
                return {'device': {'id': SENSOR}, 'state': 'on'}
            return orig(l, name, args)
        with patch.object(w, 'read_tool', side_effect=wrong), self.assertRaises(LinkError):
            w.sample(link, {LAMP}, False)
        with patch.object(w, 'visible_ids', side_effect=[{LAMP}, set()]):
            report, states, ident = w.sample(self.link(), {LAMP}, False)
        self.assertIsNone(states)
        self.assertEqual(report['status'], 'selected_scope_incomplete')

    def test_host_allowlist_is_not_relaxed_for_nondefault_published_port(self):
        self.s.gateway.hosts = {'127.0.0.1:9271'}
        p = self.cli('--once', '--jsonl')
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)['transport'], 'not_verified')
        self.s.gateway.hosts = {f'127.0.0.1:{self.s.server_port}'}
        p = self.cli('--once', '--jsonl')
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_over_capacity_refuses_all_visible(self):
        with patch.object(w, 'visible_ids', return_value={f'd{i}' for i in range(21)}), self.assertRaisesRegex(w.WatchError, 'Too many'):
            w.sample(self.link(), set(), True)


if __name__ == '__main__':
    unittest.main()
