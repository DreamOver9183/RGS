import contextlib
import io
import json
import os
import subprocess
import threading
import time
import unittest

from helpers import FAKE_AGY, TempDir, write

import metrics
import rgs_common as rc


def _pid_exists(pid):
    if os.name == 'nt':
        res = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL)
        for line in res.stdout.splitlines():
            if any(part == str(pid) for part in line.strip().split()):
                return True
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _kill_pid(pid):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                       capture_output=True, stdin=subprocess.DEVNULL)
    else:
        import signal
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


class ParseSinceTest(unittest.TestCase):
    def test_valid_formats(self):
        self.assertEqual(metrics.parse_since('30d'), 30 * 86400)
        self.assertEqual(metrics.parse_since('12h'), 12 * 3600)
        self.assertEqual(metrics.parse_since('90m'), 90 * 60)

    def test_invalid_formats_raise_value_error(self):
        for bad in ('', '0d', '-5d', '30', '30s', 'abc', '1.5d', None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    metrics.parse_since(bad)
                self.assertIn('30d', str(ctx.exception))


class LoadSummarizeRenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo = os.path.join(self.tmp.path, 'repo')
        os.makedirs(self.repo, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_missing_file_returns_empty(self):
        self.assertEqual(metrics.load(self.repo), [])

    def test_load_skips_bad_lines_and_filters_by_time(self):
        now = time.time()
        recent_ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now - 60))
        old_ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now - 10 * 86400))
        path = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        write(path, '\n'.join([
            json.dumps({'time': recent_ts, 'event': 'agy', 'model': 'm1'}),
            '',
            '{not valid json',
            '123',
            '["not", "a", "dict"]',
            json.dumps({'time': old_ts, 'event': 'agy', 'model': 'm2'}),
            json.dumps({'time': 'bad-time', 'event': 'agy', 'model': 'm3'}),
        ]) + '\n')

        all_records = metrics.load(self.repo)
        self.assertEqual([r['model'] for r in all_records], ['m1', 'm2', 'm3'])

        filtered = metrics.load(self.repo, since_seconds=3600)
        self.assertEqual([r['model'] for r in filtered], ['m1'])

    def test_load_pre_1970_timestamp_does_not_raise(self):
        ts = metrics._parse_time('1960-01-01T00:00:00')
        self.assertTrue(ts is None or isinstance(ts, (int, float)))
        path = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        write(path, json.dumps({'time': '1960-01-01T00:00:00', 'event': 'agy', 'model': 'm0'}) + '\n')
        self.assertEqual(metrics.load(self.repo, since_seconds=86400), [])

    def test_summarize_empty_records(self):
        summary = metrics.summarize([])
        self.assertEqual(summary['period'], {'from': None, 'to': None, 'records': 0})
        self.assertEqual(summary['models'], {})
        self.assertEqual(summary['steps'], {
            'implement': 0, 'fix': 0, 'autofix-fix': 0, 'review': 0, 'batch': 0, 'digest': 0,
        })
        self.assertEqual(summary['autofix'], {
            'runs': 0, 'passed': 0, 'first_pass': 0, 'first_pass_rate': None, 'reasons': {},
        })
        self.assertEqual(summary['tasks'], {})
        self.assertEqual(metrics.render(summary), '沒有遙測紀錄')

    def test_summarize_and_render_full_records(self):
        records = [
            {'time': '2026-12-01T10:00:00', 'event': 'agy', 'step': 'implement', 'task': 'm12',
             'model': 'gemini-4-hydrogen-high', 'kind': 'ok', 'wall_s': 10.0,
             'usage': {'input_tokens': 100, 'output_tokens': 10}},
            {'time': '2026-12-01T10:05:00', 'event': 'agy', 'step': 'fix', 'task': 'm12',
             'model': 'gemini-4-hydrogen-high', 'kind': 'ok', 'wall_s': 20.0,
             'usage': {'input_tokens': 200, 'output_tokens': 20}},
            {'time': '2026-12-01T10:10:00', 'event': 'agy', 'step': 'fix', 'task': 'm12',
             'model': 'gemini-4-hydrogen-high', 'kind': 'timeout', 'wall_s': 30.0,
             'usage': {'input_tokens': 300, 'output_tokens': 30}},
            {'time': '2026-12-01T10:15:00', 'event': 'agy', 'step': 'autofix-fix', 'task': 'm12',
             'model': 'gemini-4-neon-high', 'kind': 'error', 'wall_s': None},
            {'time': '2026-12-01T10:20:00', 'event': 'agy', 'step': 'review', 'task': 'm12',
             'model': 'gemini-4-neon-high', 'kind': 'ok', 'wall_s': 5.0,
             'usage': {'input_tokens': 50, 'output_tokens': 5}},
            {'time': '2026-12-01T10:25:00', 'event': 'agy', 'step': 'batch', 'task': None,
             'model': 'gemini-4-hydrogen-low', 'kind': 'ok', 'wall_s': 2.0,
             'usage': {'input_tokens': 40, 'output_tokens': 4}},
            {'time': '2026-12-01T10:30:00', 'event': 'agy', 'step': 'digest', 'task': None,
             'model': 'gemini-4-hydrogen-high', 'kind': 'ok', 'wall_s': 40.0,
             'usage': {'input_tokens': 400, 'output_tokens': 40}},
            {'time': '2026-12-01T10:35:00', 'event': 'autofix', 'task': 'm12',
             'result': 'passed', 'reason': None, 'fix_rounds': 0, 'wall_s': 1.0},
            {'time': '2026-12-01T10:40:00', 'event': 'autofix', 'task': 'm12',
             'result': 'passed', 'reason': None, 'fix_rounds': 1, 'wall_s': 12.0},
            {'time': '2026-12-01T10:45:00', 'event': 'autofix', 'task': 'm13',
             'result': 'passed', 'reason': None, 'fix_rounds': 2, 'wall_s': 25.0},
            {'time': '2026-12-01T10:50:00', 'event': 'autofix', 'task': 'm14',
             'result': 'stopped', 'reason': 'same_failure', 'fix_rounds': 1, 'wall_s': 15.0},
        ]
        summary = metrics.summarize(records)
        self.assertEqual(summary['period'], {
            'from': '2026-12-01T10:00:00',
            'to': '2026-12-01T10:50:00',
            'records': 11,
        })
        h = summary['models']['gemini-4-hydrogen-high']
        self.assertEqual(h['calls'], 4)
        self.assertEqual(h['ok'], 3)
        self.assertEqual(h['ok_rate'], 0.75)
        self.assertEqual(h['kinds'], {'ok': 3, 'timeout': 1})
        self.assertEqual(h['median_wall_s'], 25.0)
        self.assertEqual(h['median_input_tokens'], 250.0)
        self.assertEqual(h['median_output_tokens'], 25.0)
        self.assertEqual(h['total_input_tokens'], 1000)
        self.assertEqual(h['total_output_tokens'], 100)

        n = summary['models']['gemini-4-neon-high']
        self.assertEqual(n['calls'], 2)
        self.assertEqual(n['ok'], 1)
        self.assertEqual(n['ok_rate'], 0.5)
        self.assertEqual(n['median_wall_s'], 5.0)
        self.assertEqual(n['median_input_tokens'], 50)

        self.assertEqual(summary['steps'], {
            'implement': 1, 'fix': 2, 'autofix-fix': 1, 'review': 1, 'batch': 1, 'digest': 1,
        })
        self.assertEqual(summary['autofix'], {
            'runs': 4, 'passed': 3, 'first_pass': 2, 'first_pass_rate': 0.5,
            'reasons': {'same_failure': 1},
        })
        self.assertEqual(summary['tasks']['m12'], {
            'manual_fix_rounds': 2,
            'autofix_fix_rounds': 1,
            'implement_model': 'gemini-4-hydrogen-high',
        })
        self.assertEqual(summary['tasks']['m14'], {
            'manual_fix_rounds': 0,
            'autofix_fix_rounds': 0,
            'implement_model': None,
        })

        text = metrics.render(summary)
        self.assertIn('gemini-4-hydrogen-high', text)
        self.assertIn('m12', text)
        self.assertIn('same_failure', text)
        self.assertIn('50%', text)

    def test_summarize_handles_unexpected_field_types(self):
        records = [
            {'time': '2026-12-01T10:00:00', 'event': 'agy', 'step': 'implement',
             'model': {}, 'kind': [], 'wall_s': True,
             'usage': {'input_tokens': True, 'output_tokens': 'bad'}},
            {'time': '2026-12-01T10:01:00', 'event': 'agy', 'step': 'implement',
             'model': 'unknown', 'kind': 'ok', 'wall_s': 12.0,
             'usage': {'input_tokens': 100, 'output_tokens': 10}},
            {'time': '2026-12-01T10:02:00', 'event': 'autofix', 'task': 'm12',
             'result': 'passed', 'reason': None, 'fix_rounds': None, 'wall_s': 5.0},
        ]
        summary = metrics.summarize(records)
        u = summary['models']['unknown']
        self.assertEqual(u['calls'], 2)
        self.assertEqual(u['kinds'], {'unknown': 1, 'ok': 1})
        self.assertEqual(u['median_wall_s'], 12.0)
        self.assertEqual(u['median_input_tokens'], 100)
        self.assertEqual(summary['autofix']['runs'], 1)
        self.assertEqual(summary['autofix']['passed'], 1)
        self.assertEqual(summary['autofix']['first_pass'], 0)
        self.assertEqual(summary['autofix']['first_pass_rate'], 0.0)

    def test_summarize_ignores_non_finite_numbers_and_negative_fix_rounds(self):
        records = [
            json.loads(
                '{"time": "2026-12-01T10:00:00", "event": "agy", "step": "implement", '
                '"model": "gemini-test", "kind": "ok", "wall_s": NaN, '
                '"usage": {"input_tokens": Infinity, "output_tokens": 10}}'
            ),
            json.loads(
                '{"time": "2026-12-01T10:05:00", "event": "autofix", "task": "m12", '
                '"result": "passed", "fix_rounds": -1}'
            ),
        ]
        summary = metrics.summarize(records)
        m = summary['models']['gemini-test']
        self.assertIsNone(m['median_wall_s'])
        self.assertEqual(m['total_input_tokens'], 0)
        self.assertEqual(summary['autofix']['first_pass'], 0)
        json.dumps(summary, allow_nan=False)

    def test_summarize_period_uses_parsed_time(self):
        records = [
            {'time': '2026-12-01T10:00:00', 'event': 'agy'},
            {'time': 'bad-time', 'event': 'agy'},
            {'time': '2026-12-02T10:00:00', 'event': 'agy'},
        ]
        summary = metrics.summarize(records)
        self.assertEqual(summary['period'], {
            'from': '2026-12-01T10:00:00',
            'to': '2026-12-02T10:00:00',
            'records': 3,
        })
        no_valid = metrics.summarize([{'time': 'bad-time', 'event': 'agy'}])
        self.assertEqual(no_valid['period'], {'from': None, 'to': None, 'records': 1})


class RecordMetricAndGitignoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo = os.path.join(self.tmp.path, 'repo')
        os.makedirs(self.repo, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_multithreaded_record_metric_writes_all_valid_json_lines(self):
        errors = []

        def worker(tid):
            try:
                for i in range(20):
                    rc.record_metric(self.repo, {'event': 'agy', 'worker': tid, 'seq': i})
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        path = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        with open(path, encoding='utf-8') as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 160)
        parsed = [json.loads(line) for line in lines]
        self.assertTrue(all('time' in item and item['event'] == 'agy' for item in parsed))

    def test_record_metric_write_failure_does_not_raise(self):
        metrics_dir = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        os.makedirs(metrics_dir, exist_ok=True)
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc.record_metric(self.repo, {'event': 'agy'})
        self.assertTrue(os.path.isdir(metrics_dir))
        self.assertIn('warning', err_buf.getvalue())

    def test_build_and_record_metric_handle_invalid_values_and_none(self):
        bad_res = rc.AgyResult('ok', 'gemini-4-hydrogen-high',
                               {'usage': {'input_tokens': 'abc', 'output_tokens': True}})
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            metric = rc.build_agy_metric('main', 'implement', bad_res, task='m12')
        self.assertEqual(metric['usage']['input_tokens'], 0)
        self.assertEqual(metric['usage']['output_tokens'], 0)
        self.assertEqual(err_buf.getvalue(), '')

        # None record does nothing
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc.record_metric(self.repo, None)
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.rgs', 'metrics.jsonl')))
        self.assertEqual(err_buf.getvalue(), '')

        # Unserializable record does not raise and does not write a partial line
        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc.record_metric(self.repo, {'x': object()})
        self.assertFalse(os.path.exists(os.path.join(self.repo, '.rgs', 'metrics.jsonl')))
        self.assertIn('warning', err_buf.getvalue())

    def test_ensure_rgs_gitignore_creates_and_appends_without_duplicates(self):
        gi = os.path.join(self.repo, '.rgs', '.gitignore')
        rc.ensure_rgs_gitignore(self.repo)
        with open(gi, encoding='utf-8') as f:
            lines = f.read().splitlines()
        for entry in ('state.json', 'runs/', 'metrics.jsonl'):
            self.assertEqual(lines.count(entry), 1)

        # Existing without metrics.jsonl and without trailing newline
        write(gi, 'state.json\nruns/')
        rc.ensure_rgs_gitignore(self.repo)
        with open(gi, encoding='utf-8') as f:
            content = f.read()
        self.assertTrue(content.endswith('\n'))
        lines = content.splitlines()
        self.assertEqual(lines, ['state.json', 'runs/', 'metrics.jsonl'])

        # Calling again does not duplicate
        rc.ensure_rgs_gitignore(self.repo)
        with open(gi, encoding='utf-8') as f:
            self.assertEqual(f.read().splitlines(), ['state.json', 'runs/', 'metrics.jsonl'])

    def test_build_agy_metric_conversation_change_and_negative_prev_usage(self):
        # Scenario A: conversation changed -> do not subtract prev_last usage
        res_a = rc.AgyResult('ok', 'gemini-x', {'conversation_id': 'new-conv', 'usage': {'input_tokens': 300}})
        prev_a = {'conversation_id': 'old-conv', 'usage': {'input_tokens': 100}}
        m_a = rc.build_agy_metric('main', 'fix', res_a, conversation='old-conv', prev_last=prev_a)
        self.assertEqual(m_a['usage']['input_tokens'], 300)
        self.assertTrue(m_a['continued'])

        # Scenario B: same conversation -> subtract prev_last usage
        res_b = rc.AgyResult('ok', 'gemini-x', {'conversation_id': 'old-conv', 'usage': {'input_tokens': 300}})
        m_b = rc.build_agy_metric('main', 'fix', res_b, conversation='old-conv', prev_last=prev_a)
        self.assertEqual(m_b['usage']['input_tokens'], 200)

        # Scenario C: negative prev_last usage is treated as 0
        prev_c = {'conversation_id': 'old-conv', 'usage': {'input_tokens': -50}}
        m_c = rc.build_agy_metric('main', 'fix', res_b, conversation='old-conv', prev_last=prev_c)
        self.assertEqual(m_c['usage']['input_tokens'], 300)


class CallAgyWallSecondsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.state = os.path.join(self.tmp.path, 'state')
        os.makedirs(self.state, exist_ok=True)
        os.environ['RGS_AGY'] = FAKE_AGY
        os.environ['FAKE_AGY_DIR'] = self.state
        self.pids = {}
        rc.install_guard(self.tmp.path, {
            'role': 'reviewer', 'roots': [self.tmp.path], 'write_allow': [],
            'deny_read': [], 'read_commands': True, 'allow_commands': [],
        })

    def tearDown(self):
        for key in ('RGS_AGY', 'FAKE_AGY_DIR', 'FAKE_AGY_SCENARIO'):
            os.environ.pop(key, None)
        for p in (self.pids.get('child'), self.pids.get('parent')):
            if p and _pid_exists(p):
                _kill_pid(p)
        self.tmp.cleanup()

    def test_wall_s_on_success(self):
        os.environ['FAKE_AGY_SCENARIO'] = 'ok'
        result = rc.call_agy(prompt='hi', cwd=self.tmp.path, model='gemini-test-1', timeout_s=30)
        self.assertEqual(result.kind, 'ok')
        self.assertIsInstance(result.wall_s, float)
        self.assertGreaterEqual(result.wall_s, 0.0)
        self.assertEqual(result.summary()['wall_s'], result.wall_s)

    def test_wall_s_on_selftest_failure(self):
        hooks_path = os.path.join(self.tmp.path, '.agents', 'hooks.json')
        os.remove(hooks_path)
        os.environ['FAKE_AGY_SCENARIO'] = 'ok'
        result = rc.call_agy(prompt='hi', cwd=self.tmp.path, model='gemini-test-1', timeout_s=30)
        self.assertEqual(result.kind, 'guard_failed')
        self.assertIsInstance(result.wall_s, float)
        self.assertGreaterEqual(result.wall_s, 0.0)
        self.assertEqual(result.summary()['wall_s'], result.wall_s)

    def test_wall_s_on_timeout(self):
        os.environ['FAKE_AGY_SCENARIO'] = 'sleep_child'
        result = rc.call_agy(prompt='hi', cwd=self.tmp.path, model='gemini-test-1', timeout_s=1, grace_s=1)
        self.assertEqual(result.kind, 'timeout')
        self.assertIsInstance(result.wall_s, float)
        self.assertGreaterEqual(result.wall_s, 1.0)
        self.assertEqual(result.summary()['wall_s'], result.wall_s)
        pids_file = os.path.join(self.state, 'pids.json')
        if os.path.exists(pids_file):
            with open(pids_file, encoding='utf-8') as f:
                self.pids = json.load(f)


if __name__ == '__main__':
    unittest.main()
