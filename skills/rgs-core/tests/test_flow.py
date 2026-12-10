"""End-to-end runs of rgs.py and review.py against a temp repo with a bare remote and the fake agy."""
import json
import os
import re
import time
import unittest
from unittest import mock

from helpers import TempDir, calls, git, make_repo, run_script, write
import impact_index
import rgs
import rgs_common as rc

PROFILE = {
    'knowledge_base': ['CLAUDE.md'],
    'shell': 'bash',
    'commands': {'quick': ['python -c "import calc"'], 'verify': ['python -c "print(42)"']},
    'agy': {'implementer': {'models': ['gemini-test-impl']}, 'reviewer': {'models': ['gemini-test-review']}},
}
SPEC = """# 任務：加上 sub

## 目標

新增 sub。

## 可修改的檔案

- `calc.py`

## 驗收條件

- sub(3, 1) == 2
"""


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo, self.remote = make_repo(self.tmp.path, PROFILE)
        self.state = os.path.join(self.tmp.path, 'fake')
        self.env = {'FAKE_AGY_DIR': self.state, 'FAKE_AGY_WRITE': 'calc.py'}
        self.spec = os.path.join(self.tmp.path, 'spec.md')
        write(self.spec, SPEC)

    def tearDown(self):
        self.tmp.cleanup()

    def rgs(self, *args, scenario='implement', env=None):
        return run_script('rgs.py', list(args), self.repo, scenario, {**self.env, **(env or {})})

    def prepare(self, task='t1'):
        code, data, out = self.rgs('prepare', '--task', task, '--spec', self.spec)
        self.assertEqual(code, 0, out)
        return data

    def assert_agy_saw_only_the_worktree(self, label, in_prompt):
        """implement/fix: agy gets paths in the task worktree only; the run dir keeps a copy of every input."""
        call = calls(self.state)[-1]
        argv, prompt = call['argv'], call['argv'][1]
        wt = os.path.join(self.tmp.path, 'repo.rgs', 't1')
        io = os.path.join(wt, '.rgs-task')
        self.assertEqual(os.path.normcase(call['cwd']), os.path.normcase(wt))
        for name in in_prompt:
            self.assertIn(f'`{os.path.join(io, name)}`', prompt)
        self.assertNotIn('--add-dir', argv)
        self.assertEqual(call['missing_paths'], [])
        self.assertEqual([os.path.normcase(r) for r in call['guard']['roots']], [os.path.normcase(wt)])
        with open(os.path.join(io, 'implementer-rules.md'), encoding='utf-8') as f:
            rules = f.read()
        # repo.rgs/ also starts with "repo", so look for the main checkout as a whole folder name.
        top = git(['rev-parse', '--show-toplevel'], self.repo)
        roots = {p.replace('\\', '/').rstrip('/').lower() for p in (self.repo, top)}
        for text in [*argv, call['cwd'], rules]:
            text = text.replace('\\', '/').lower()
            for root in roots:
                self.assertIsNone(re.search(re.escape(root) + r'(?![\w.-])', text), text[:300])
        rd = os.path.join(self.repo, '.rgs', 'runs', 't1')
        for name in [*in_prompt, 'spec.md', 'implementer-rules.md', f'{label}.prompt.md', f'{label}.guard.log']:
            self.assertTrue(os.path.isfile(os.path.join(rd, name)), name)

    def test_main_flow_lands_on_remote(self):
        data = self.prepare()
        wt = data['worktree']
        self.assertTrue(os.path.exists(os.path.join(wt, '.agents', 'rgs-guard.json')))
        self.assertEqual(data['allowed'], ['calc.py'])

        code, data, out = self.rgs('implement', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertEqual(data['scope']['changed'], ['calc.py'])
        first = calls(self.state)[-1]['argv']
        self.assertIn('accept-edits', first)
        self.assertNotIn('--conversation', first)
        self.assert_agy_saw_only_the_worktree('implement', ['implementer-rules.md', 'spec.md'])

        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, '1. calc.py: rename\n')
        code, data, out = self.rgs('fix', '--task', 't1', '--notes', notes)
        self.assertEqual(code, 0, out)
        self.assertEqual(data['round'], 1)
        self.assertFalse(data['fresh_conversation'])
        self.assertIn('--conversation', calls(self.state)[-1]['argv'])
        self.assert_agy_saw_only_the_worktree('fix-1', ['fix-1.md', 'implementer-rules.md'])

        code, data, out = self.rgs('check', '--task', 't1', '--level', 'all')
        self.assertEqual(code, 0, out)

        msg = os.path.join(self.tmp.path, 'msg.txt')
        write(msg, 'feat(calc): add sub\n')
        code, data, out = self.rgs('land', '--task', 't1', '--message-file', msg)
        self.assertEqual(code, 0, out)
        self.assertTrue(data['landed'])
        self.assertTrue(data['worktree_removed'])
        self.assertTrue(data['main_checkout_synced'])
        self.assertEqual(git(['rev-parse', 'main'], self.remote), data['commit'])
        self.assertEqual(git(['log', '-1', '--format=%s', 'main'], self.remote), 'feat(calc): add sub')
        tree = git(['ls-tree', '-r', '--name-only', 'main'], self.remote).split()
        self.assertNotIn('.agents/hooks.json', tree)
        self.assertNotIn('.agents/rgs-guard.log', tree)
        self.assertEqual([p for p in tree if p.startswith('.rgs-task/')], [])

    def test_task_inputs_stay_out_of_scope_and_commits(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        wt = os.path.join(self.tmp.path, 'repo.rgs', 't1')
        self.assertTrue(os.path.isfile(os.path.join(wt, '.rgs-task', 'spec.md')))
        exclude = os.path.join(self.repo, '.git', 'info', 'exclude')
        with open(exclude, encoding='utf-8') as f:
            lines = f.read().splitlines()
        self.assertIn('/.rgs-task/', lines)
        # Even with the exclude line gone, scope checks skip .rgs-task/ and commits leave it out.
        write(exclude, '\n'.join(l for l in lines if l != '/.rgs-task/') + '\n')
        self.assertIn('.rgs-task/spec.md', git(['status', '--porcelain', '--untracked-files=all'], wt))
        code, data, out = self.rgs('check', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertEqual(data['scope']['changed'], ['calc.py'])
        msg = os.path.join(self.tmp.path, 'msg.txt')
        write(msg, 'feat: x\n')
        code, data, out = self.rgs('ship', '--task', 't1', '--message-file', msg, '--no-pr')
        self.assertEqual(code, 0, out)
        self.assertEqual(git(['show', '--name-only', '--format=', data['commit']], self.repo).split(), ['calc.py'])
        self.assertTrue(os.path.isfile(os.path.join(wt, '.rgs-task', 'spec.md')))

    def test_land_rebases_when_remote_moved(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        other = os.path.join(self.tmp.path, 'other')
        git(['clone', '-q', self.remote, other], self.tmp.path)
        git(['config', 'user.email', 'o@example.com'], other)
        git(['config', 'user.name', 'Other'], other)
        write(os.path.join(other, 'README.md'), 'hello\n')
        git(['add', '-A'], other)
        git(['commit', '-q', '-m', 'docs: readme'], other)
        git(['push', '-q', 'origin', 'main'], other)
        msg = os.path.join(self.tmp.path, 'msg.txt')
        write(msg, 'feat: x\n')
        code, data, out = self.rgs('land', '--task', 't1', '--message-file', msg)
        self.assertEqual(code, 0, out)
        self.assertTrue(data['rebased'])
        self.assertEqual(git(['log', '--format=%s', '-2', 'main'], self.remote).splitlines(), ['feat: x', 'docs: readme'])

    def test_out_of_scope_change_blocks_land(self):
        self.prepare()
        code, data, out = self.rgs('implement', '--task', 't1', env={'FAKE_AGY_WRITE': 'calc.py,CLAUDE.md'})
        self.assertEqual(code, 4, out)
        self.assertEqual(data['scope']['outside_allowed'], ['CLAUDE.md'])
        msg = os.path.join(self.tmp.path, 'msg.txt')
        write(msg, 'x\n')
        code, data, out = self.rgs('land', '--task', 't1', '--message-file', msg)
        self.assertEqual(code, 4, out)
        self.assertEqual(git(['log', '--format=%s', '-1', 'main'], self.remote), 'init')

    def test_agy_timeout_is_not_success(self):
        self.prepare()
        code, data, out = self.rgs('implement', '--task', 't1', scenario='timeout')
        self.assertEqual(code, 5, out)
        self.assertEqual(data['agy']['kind'], 'timeout')

    def test_implement_guard_failed_reports_untrusted(self):
        self.prepare()
        code, data, out = self.rgs('implement', '--task', 't1', scenario='hook_skipped')
        self.assertEqual(code, 5, out)
        self.assertEqual(data['agy']['kind'], 'guard_failed')
        self.assertIn('guard_failed', data)
        self.assertIn('write_file x1', data['guard_failed'])
        self.assertIn('untrusted', data['note'])

    def test_fix_round_limit_escalates(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, 'x\n')
        for _ in range(4):
            code, _, out = self.rgs('fix', '--task', 't1', '--notes', notes)
            self.assertEqual(code, 0, out)
        code, data, out = self.rgs('fix', '--task', 't1', '--notes', notes)
        self.assertEqual(code, 6, out)

    def test_fix_fresh_and_allow(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, 'add a test\n')
        code, data, out = self.rgs('fix', '--task', 't1', '--notes', notes, '--fresh', '--allow', 'test_calc.py',
                                   env={'FAKE_AGY_WRITE': 'test_calc.py'})
        self.assertEqual(code, 0, out)
        self.assertTrue(data['fresh_conversation'])
        argv = calls(self.state)[-1]['argv']
        self.assertNotIn('--conversation', argv)
        self.assert_agy_saw_only_the_worktree(
            'fix-1', ['implementer-rules.md', 'spec.md', 'before-fix-1.diff', 'fix-1.md'])
        self.assertIn('test_calc.py', calls(self.state)[-1]['guard']['write_allow'])
        policy_path = os.path.join(self.tmp.path, 'repo.rgs', 't1', '.agents', 'rgs-guard.json')
        with open(policy_path, encoding='utf-8') as f:
            policy = json.load(f)
        self.assertIn('test_calc.py', policy['write_allow'])

    def test_status_and_cleanup(self):
        self.prepare()
        code, data, _ = self.rgs('status')
        self.assertIn('t1', data['tasks'])
        code, data, _ = self.rgs('cleanup', '--task', 't1', '--delete-branch')
        self.assertTrue(data['worktree_removed'])
        self.assertEqual(git(['branch', '--list', 'rgs/t1'], self.repo), '')

    def test_review_task_records_ledger(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        code, data, out = run_script('review.py', ['--task', 't1'], self.repo, 'review_findings', self.env)
        self.assertEqual(code, 0, out)
        self.assertEqual(data['verdict'], 'CHANGES_REQUESTED')
        self.assertEqual(data['model_verdict'], 'PASS')
        self.assertEqual(data['counts'], {'blocker': 0, 'major': 1, 'minor': 1})
        with open(os.path.join(os.path.dirname(data['report']), 'review.json'), encoding='utf-8') as f:
            review = json.load(f)
        self.assertEqual(review['findings'][0]['file'], 'calc.py')
        with open(data['ledger'], encoding='utf-8') as f:
            self.assertIn('待裁決', f.read())
        argv = calls(self.state)[-1]['argv']
        self.assertIn('--json-schema', argv)
        self.assertNotIn('--conversation', argv)
        self.assertFalse(os.path.isdir(os.path.join(self.tmp.path, 'repo.rgs', 'review-task-t1')))

    def test_review_without_findings_passes(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        code, data, out = run_script('review.py', ['--task', 't1'], self.repo, 'ok', self.env)
        self.assertEqual((code, data['verdict']), (0, 'PASS'), out)

    def test_review_no_result_is_not_pass(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        code, data, out = run_script('review.py', ['--task', 't1'], self.repo, 'no_struct', self.env)
        self.assertEqual(code, 5, out)
        self.assertNotIn('verdict', data)

    def test_ship_without_pr(self):
        self.prepare()
        self.rgs('implement', '--task', 't1')
        msg = os.path.join(self.tmp.path, 'msg.txt')
        write(msg, 'feat: x\n')
        write(os.path.join(self.tmp.path, 'repo.rgs', 't1', 'docs', 'rgs', 'specs', 'M1.md'), SPEC)
        code, data, out = self.rgs('ship', '--task', 't1', '--message-file', msg, '--no-pr')
        self.assertEqual(code, 0, out)
        self.assertEqual(git(['rev-parse', 'rgs/t1'], self.remote), data['commit'])
        files = git(['show', '--name-only', '--format=', data['commit']], self.repo).split()
        self.assertEqual(sorted(files), ['calc.py', 'docs/rgs/specs/M1.md'])

    def _read_metrics(self):
        path = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        with open(path, encoding='utf-8') as f:
            raw_lines = f.read().splitlines()
        return raw_lines, [json.loads(line) for line in raw_lines]

    def test_metrics_implement_and_continued_fix_deltas(self):
        self.prepare()
        code, _, out = self.rgs('implement', '--task', 't1')
        self.assertEqual(code, 0, out)

        raw_lines, records = self._read_metrics()
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec['event'], 'agy')
        self.assertEqual(rec['flow'], 'main')
        self.assertEqual(rec['step'], 'implement')
        self.assertEqual(rec['task'], 't1')
        self.assertIsNone(rec['round'])
        self.assertEqual(rec['model'], 'gemini-test-impl')
        self.assertEqual(rec['kind'], 'ok')
        self.assertIsInstance(rec['wall_s'], (int, float))
        self.assertEqual(rec['usage'], {
            'input_tokens': 1000, 'output_tokens': 10, 'thinking_tokens': 0, 'cache_read_tokens': 0,
        })
        self.assertFalse(rec['continued'])
        self.assertEqual(rec['models_tried'], [['gemini-test-impl', 'ok']])
        self.assertNotIn(os.path.basename(self.tmp.path), raw_lines[0])
        self.assertNotIn(self.tmp.path, json.dumps(json.loads(raw_lines[0]), ensure_ascii=False).replace('\\\\', '\\'))
        self.assertNotIn('新增 sub', raw_lines[0])

        with open(os.path.join(self.repo, '.rgs', '.gitignore'), encoding='utf-8') as f:
            gi_lines = f.read().splitlines()
        self.assertEqual(gi_lines.count('metrics.jsonl'), 1)

        # Continued fix: usage is delta against previous last_result.usage for same conversation_id.
        _, task_state = rc.get_task(self.repo, 't1')
        last = dict(task_state['last_result'])
        last['usage'] = {'input_tokens': 400, 'output_tokens': 3}
        rc.update_task(self.repo, 't1', last_result=last)

        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, '1. calc.py: SENTINEL_FIX_PROMPT_TEXT\n')
        code, _, out = self.rgs('fix', '--task', 't1', '--notes', notes)
        self.assertEqual(code, 0, out)

        raw_lines, records = self._read_metrics()
        self.assertEqual(len(records), 2)
        fix1 = records[1]
        self.assertEqual(fix1['step'], 'fix')
        self.assertEqual(fix1['round'], 1)
        self.assertTrue(fix1['continued'])
        self.assertEqual(fix1['usage'], {
            'input_tokens': 600, 'output_tokens': 7, 'thinking_tokens': 0, 'cache_read_tokens': 0,
        })
        self.assertNotIn('SENTINEL_FIX_PROMPT_TEXT', raw_lines[1])
        self.assertNotIn(os.path.basename(self.tmp.path), raw_lines[1])
        self.assertNotIn(self.tmp.path, json.dumps(json.loads(raw_lines[1]), ensure_ascii=False).replace('\\\\', '\\'))

        # Continued fix with negative delta clamps to 0.
        _, task_state = rc.get_task(self.repo, 't1')
        last = dict(task_state['last_result'])
        last['usage'] = {'input_tokens': 5000, 'output_tokens': 50}
        rc.update_task(self.repo, 't1', last_result=last)

        code, _, out = self.rgs('fix', '--task', 't1', '--notes', notes)
        self.assertEqual(code, 0, out)

        _, records = self._read_metrics()
        self.assertEqual(len(records), 3)
        fix2 = records[2]
        self.assertEqual(fix2['round'], 2)
        self.assertTrue(fix2['continued'])
        self.assertEqual(fix2['usage'], {
            'input_tokens': 0, 'output_tokens': 0, 'thinking_tokens': 0, 'cache_read_tokens': 0,
        })

        # Continued fix does not subtract usage when prev_last belongs to another conversation.
        _, task_state = rc.get_task(self.repo, 't1')
        last = dict(task_state['last_result'])
        last['conversation_id'] = 'some-other-conversation'
        last['usage'] = {'input_tokens': 400, 'output_tokens': 3}
        rc.update_task(self.repo, 't1', last_result=last)

        code, _, out = self.rgs('fix', '--task', 't1', '--notes', notes)
        self.assertEqual(code, 0, out)

        _, records = self._read_metrics()
        self.assertEqual(len(records), 4)
        fix3 = records[3]
        self.assertEqual(fix3['round'], 3)
        self.assertTrue(fix3['continued'])
        self.assertEqual(fix3['usage'], {
            'input_tokens': 1000, 'output_tokens': 10, 'thinking_tokens': 0, 'cache_read_tokens': 0,
        })

    def test_metrics_write_failure_does_not_fail_command(self):
        self.prepare()
        os.makedirs(os.path.join(self.repo, '.rgs', 'metrics.jsonl'), exist_ok=True)
        code, data, out = self.rgs('implement', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertEqual(data['scope']['changed'], ['calc.py'])

    def test_status_metrics_empty_text_json_since_and_error(self):
        code, _, out = self.rgs('status', '--metrics')
        self.assertEqual(code, 0, out)
        self.assertIn('沒有遙測紀錄', out)

        code, data, out = self.rgs('status', '--metrics', '--json')
        self.assertEqual(code, 0, out)
        self.assertEqual(data['period']['records'], 0)

        now = time.time()
        old_ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now - 10 * 86400))
        recent_ts = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now - 3600))
        metrics_path = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        write(metrics_path, '\n'.join([
            json.dumps({'time': old_ts, 'event': 'agy', 'flow': 'main', 'step': 'implement',
                        'task': 't0', 'model': 'gemini-old', 'kind': 'ok', 'wall_s': 50.0,
                        'usage': {'input_tokens': 500, 'output_tokens': 50,
                                  'thinking_tokens': 0, 'cache_read_tokens': 0}}),
            json.dumps({'time': recent_ts, 'event': 'agy', 'flow': 'pr', 'step': 'implement',
                        'task': 'm12', 'model': 'gemini-4-hydrogen-high', 'kind': 'ok', 'wall_s': 100.0,
                        'usage': {'input_tokens': 1000, 'output_tokens': 100,
                                  'thinking_tokens': 0, 'cache_read_tokens': 0}}),
            json.dumps({'time': recent_ts, 'event': 'agy', 'flow': 'pr', 'step': 'fix',
                        'task': 'm12', 'model': 'gemini-4-hydrogen-high', 'kind': 'ok', 'wall_s': 200.0,
                        'usage': {'input_tokens': 2000, 'output_tokens': 200,
                                  'thinking_tokens': 0, 'cache_read_tokens': 0}}),
            json.dumps({'time': recent_ts, 'event': 'autofix', 'flow': 'pr', 'task': 'm12',
                        'result': 'passed', 'reason': None, 'fix_rounds': 1, 'wall_s': 210.0}),
        ]) + '\n')

        code, _, text_out = self.rgs('status', '--metrics')
        self.assertEqual(code, 0, text_out)
        self.assertIn('gemini-4-hydrogen-high', text_out)
        self.assertIn('m12', text_out)
        self.assertNotIn('"tasks"', text_out)
        self.assertIn('遙測彙整', text_out)

        code, json_out, out = self.rgs('status', '--metrics', '--json')
        self.assertEqual(code, 0, out)
        self.assertEqual(json_out['period']['records'], 4)
        self.assertEqual(json_out['models']['gemini-4-hydrogen-high']['calls'], 2)
        self.assertEqual(json_out['models']['gemini-4-hydrogen-high']['median_wall_s'], 150.0)
        self.assertEqual(json_out['models']['gemini-old']['calls'], 1)
        self.assertEqual(json_out['autofix']['first_pass_rate'], 1.0)
        self.assertEqual(json_out['tasks']['m12']['manual_fix_rounds'], 1)

        code, since_out, out = self.rgs('status', '--metrics', '--since', '1d', '--json')
        self.assertEqual(code, 0, out)
        self.assertEqual(since_out['period']['records'], 3)
        self.assertNotIn('gemini-old', since_out['models'])

        code, data, out = self.rgs('status', '--metrics', '--json', '--task', 'm12')
        self.assertEqual(code, 0, out)
        self.assertEqual(data['period']['records'], 3)
        self.assertNotIn('gemini-old', data['models'])

        code, err_data, out = self.rgs('status', '--metrics', '--since', 'bad')
        self.assertEqual(code, 2, out)
        self.assertIn('30d', err_data['error'])

        code, err_data, out = self.rgs('status', '--since', '7d')
        self.assertEqual(code, 2, out)
        self.assertIn('--metrics', err_data['error'])

        code, err_data, out = self.rgs('status', '--json')
        self.assertEqual(code, 2, out)
        self.assertIn('--metrics', err_data['error'])

        # Regular status without --metrics is unchanged
        self.prepare()
        code, status_data, out = self.rgs('status')
        self.assertEqual(code, 0, out)
        self.assertIn('t1', status_data['tasks'])
        self.assertNotIn('models', status_data)


AUTOFIX_PROFILE = {
    'knowledge_base': ['CLAUDE.md'],
    'shell': 'bash',
    'commands': {'quick': ['python -m unittest test_calc'], 'verify': ['python -m unittest test_calc']},
    'agy': {
        'implementer': {'models': ['gemini-test-impl']},
        'reviewer': {'models': ['gemini-test-review']},
        'auto_fix_rounds': 2,
        'max_fix_rounds': 4,
    },
}
AUTOFIX_SPEC = """# 任務：修正 calc

## 可修改的檔案

- `calc.py`
- `test_calc.py`
"""
AUTOFIX_FILES = {
    'calc.py': 'def add(a, b):\n    return a - b\n',
    'test_calc.py': (
        'import unittest\nimport calc\n\n\n'
        'class TestCalc(unittest.TestCase):\n'
        '    def test_add(self):\n'
        '        self.assertEqual(calc.add(1, 2), 3)\n'
    ),
    'CLAUDE.md': '# KB\n',
}


class AutofixFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo, self.remote = make_repo(self.tmp.path, AUTOFIX_PROFILE, files=AUTOFIX_FILES)
        self.impl_state = os.path.join(self.tmp.path, 'fake_impl')
        self.af_state = os.path.join(self.tmp.path, 'fake_af')
        os.makedirs(self.impl_state, exist_ok=True)
        os.makedirs(self.af_state, exist_ok=True)
        self.spec = os.path.join(self.tmp.path, 'spec.md')
        write(self.spec, AUTOFIX_SPEC)

    def tearDown(self):
        self.tmp.cleanup()

    def rgs(self, *args, scenario='implement', env=None):
        base_env = {'FAKE_AGY_DIR': self.impl_state, 'FAKE_AGY_WRITE': 'calc.py'}
        if env:
            base_env.update(env)
        return run_script('rgs.py', list(args), self.repo, scenario, base_env)

    def prepare_and_impl(self, task='t1', impl_env=None):
        code, data, out = self.rgs('prepare', '--task', task, '--spec', self.spec)
        self.assertEqual(code, 0, out)
        code, _, out = self.rgs('implement', '--task', task, env=impl_env)
        self.assertIn(code, (0, 4), out)
        return data['worktree']

    def test_autofix_fail_then_pass(self):
        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    return a + b\\n'},
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(data['result'], 'passed')
        self.assertIsNone(data['reason'])
        self.assertEqual(len(data['rounds']), 1)
        self.assertEqual(data['rounds'][0]['round'], 1)
        notes_file = data['rounds'][0]['notes_file']
        self.assertTrue(os.path.isfile(notes_file))
        with open(notes_file, encoding='utf-8') as f:
            notes = f.read()
        self.assertIn('python -m unittest test_calc', notes)
        self.assertIn('AssertionError', notes)
        _, status, _ = self.rgs('status', '--task', 't1')
        self.assertEqual(status['tasks']['t1']['round'], 1)
        self.assertEqual(status['tasks']['t1']['step'], 'autofix-passed')

    def test_autofix_same_failure_stops(self):
        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state,
                 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    # line shift\\n    return a - b\\n'},
        )
        self.assertEqual(code, 6, out)
        self.assertEqual(data['result'], 'stopped')
        self.assertEqual(data['reason'], 'same_failure')
        self.assertIn('gemini-4-neon-high', data['hint'])

    def test_autofix_tamper_assert_decrease_and_allow_test_changes(self):
        self.prepare_and_impl('t1')
        drop_assert = 'write:test_calc.py:import unittest\\nclass TestCalc(unittest.TestCase):\\n    def test_add(self):\\n        pass\\n'
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': drop_assert},
        )
        self.assertEqual(code, 6, out)
        self.assertEqual(data['reason'], 'test_tampering')
        self.assertTrue(data['tamper']['hit'])
        self.assertEqual(data['tamper']['assert_decrease'], [{'file': 'test_calc.py', 'before': 1, 'after': 0}])
        self.assertEqual(data['allowed_tamper'], [])

        self.prepare_and_impl('t2')
        code2, data2, out2 = self.rgs(
            'autofix', '--task', 't2', '--allow-test-changes',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': drop_assert},
        )
        self.assertEqual(code2, 0, out2)
        self.assertEqual(data2['result'], 'passed')
        self.assertEqual(len(data2['allowed_tamper']), 1)
        self.assertEqual(data2['allowed_tamper'][0]['assert_decrease'], [{'file': 'test_calc.py', 'before': 1, 'after': 0}])
        self.assertTrue(data2['test_changes']['hit'])
        self.assertEqual(data2['test_changes']['assert_decrease'], [{'file': 'test_calc.py', 'before': 1, 'after': 0}])

    def test_autofix_tamper_new_skip_and_deleted_file(self):
        self.prepare_and_impl('t1')
        add_skip = ('write:test_calc.py:import unittest\\nclass TestCalc(unittest.TestCase):\\n'
                    '    @unittest.skip("later")\\n    def test_add(self):\\n        self.assertEqual(1, 2)\\n')
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': add_skip},
        )
        self.assertEqual(code, 6, out)
        self.assertEqual(data['reason'], 'test_tampering')
        self.assertEqual(data['tamper']['new_skips'], [{'file': 'test_calc.py', 'line': '@unittest.skip("later")'}])

        self.prepare_and_impl('t2')
        code2, data2, out2 = self.rgs(
            'autofix', '--task', 't2',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': 'delete:test_calc.py'},
        )
        self.assertEqual(code2, 6, out2)
        self.assertEqual(data2['reason'], 'test_tampering')
        self.assertEqual(data2['tamper']['deleted'], ['test_calc.py'])

    def test_autofix_secret_in_notes_stops_without_calling_agy(self):
        part1, part2 = 'AIza', 'Q' * 35
        fake_key = part1 + part2
        sec_profile = {
            **AUTOFIX_PROFILE,
            'commands': {'quick': [f'python -c "import sys; print(\'{part1}\' + \'{part2}\'); sys.exit(1)"']},
        }
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(sec_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'secret test cmd'], self.repo)

        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 7, out)
        self.assertEqual(data['reason'], 'secret_in_notes')
        self.assertEqual(data['secret_hits'][0]['kind'], 'google-api-key')
        self.assertIsInstance(data['secret_hits'][0]['line'], int)
        self.assertNotIn(fake_key, out)
        self.assertEqual(calls(self.af_state), [])

    def test_autofix_redacts_secret_tail_when_stopping_at_rounds_exhausted(self):
        part1, part2 = 'AIza', 'Q' * 35
        fake_key = part1 + part2
        sec_profile = {
            **AUTOFIX_PROFILE,
            'commands': {'quick': [f'python -c "import sys; print(\'{part1}\' + \'{part2}\'); sys.exit(1)"']},
        }
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(sec_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'secret test cmd'], self.repo)

        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1', '--rounds', '0',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 9, out)
        self.assertEqual(data['reason'], 'rounds_exhausted')
        self.assertNotIn(fake_key, out)
        self.assertTrue(data['last_check']['commands'][0]['tail_redacted'])
        self.assertEqual(
            data['last_check']['commands'][0]['tail'],
            ['<redacted: possible secret in output; see the log file>'],
        )

    def test_autofix_scope_outside_allowed_stops(self):
        self.prepare_and_impl(impl_env={'FAKE_AGY_WRITE': 'calc.py,CLAUDE.md'})
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 4, out)
        self.assertEqual(data['reason'], 'scope')
        self.assertEqual(data['last_check']['scope']['outside_allowed'], ['CLAUDE.md'])
        self.assertEqual(calls(self.af_state), [])

    def test_autofix_formatting_only_continues_and_fixes(self):
        wt = self.prepare_and_impl()
        with open(os.path.join(wt, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('def add(a, b):\n    return a + b')
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    return a + b\\n'},
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(data['result'], 'passed')
        self.assertEqual(len(data['rounds']), 1)
        with open(data['rounds'][0]['notes_file'], encoding='utf-8') as f:
            self.assertIn('missing final newline', f.read())

    def test_autofix_consecutive_formatting_only_does_not_hit_same_failure(self):
        wt = self.prepare_and_impl()
        with open(os.path.join(wt, 'calc.py'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('def add(a, b):\n    return a + b')
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={
                'FAKE_AGY_DIR': self.af_state,
                'FAKE_AGY_AUTOFIX': (
                    'write:calc.py:def add(a, b):\\n    # fmt1\\n    return a + b;'
                    'write:calc.py:def add(a, b):\\n    return a + b\\n'
                ),
            },
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(data['result'], 'passed')
        self.assertEqual(len(data['rounds']), 2)

    def test_autofix_rounds_exhausted_and_max_fix_rounds(self):
        self.prepare_and_impl('t1')
        code, data, out = self.rgs(
            'autofix', '--task', 't1', '--rounds', '1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    return a * b\\n'},
        )
        self.assertEqual(code, 9, out)
        self.assertEqual(data['reason'], 'rounds_exhausted')
        self.assertEqual(len(data['rounds']), 1)

        self.prepare_and_impl('t2')
        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, '1. calc.py: try again\n')
        for _ in range(4):
            c, _, o = self.rgs('fix', '--task', 't2', '--notes', notes)
            self.assertEqual(c, 0, o)
        af_state2 = os.path.join(self.tmp.path, 'af_state2')
        os.makedirs(af_state2, exist_ok=True)
        code2, data2, out2 = self.rgs(
            'autofix', '--task', 't2',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': af_state2},
        )
        self.assertEqual(code2, 6, out2)
        self.assertEqual(data2['reason'], 'max_fix_rounds')
        self.assertEqual(calls(af_state2), [])

    def test_autofix_fix_failed_on_agy_error(self):
        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='error',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 5, out)
        self.assertEqual(data['reason'], 'fix_failed')
        self.assertEqual(data['rounds'][0]['agy']['kind'], 'error')

    def test_autofix_no_commands(self):
        no_cmd_profile = {**AUTOFIX_PROFILE, 'commands': {'quick': [], 'verify': []}}
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(no_cmd_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'clear commands'], self.repo)

        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 2, out)
        self.assertEqual(data['reason'], 'no_commands')
        self.assertEqual(calls(self.af_state), [])

    def test_check_test_changes_does_not_affect_ok(self):
        wt = self.prepare_and_impl()
        write(os.path.join(wt, 'calc.py'), 'def add(a, b):\n    return a + b\n')
        write(os.path.join(wt, 'test_calc.py'), 'import unittest\nclass TestCalc(unittest.TestCase):\n    def test_add(self):\n        pass\n')
        code, data, out = self.rgs('check', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertTrue(data['ok'])
        self.assertTrue(data['test_changes']['hit'])
        self.assertEqual(data['test_changes']['assert_decrease'], [{'file': 'test_calc.py', 'before': 1, 'after': 0}])

    def test_check_test_changes_git_error_does_not_fail_check(self):
        wt = self.prepare_and_impl()
        write(os.path.join(wt, 'calc.py'), 'def add(a, b):\n    return a + b\n')
        rc.update_task(self.repo, 't1', base='refs/heads/no-such-branch')
        code, data, out = self.rgs('check', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertTrue(data['ok'])
        self.assertIn('error', data['test_changes'])
        self.assertTrue(data['test_changes']['error'])
        self.assertIn('error', data['impact'])
        self.assertTrue(data['impact']['error'])

    def test_check_reports_impact_without_affecting_ok(self):
        wt = self.prepare_and_impl()
        write(os.path.join(wt, 'calc.py'), 'def add(a, b, c=0):\n    return a + b + c\n')
        code, data, out = self.rgs('check', '--task', 't1')
        self.assertEqual(code, 0, out)
        self.assertTrue(data['ok'])
        self.assertEqual(data['impact'], {'external_callers': 1, 'symbols': ['add']})

    def test_impact_for_catches_unexpected_exception(self):
        task = {'worktree': self.repo, 'base': 'HEAD'}
        with mock.patch.object(impact_index, 'build', side_effect=ValueError('bad')):
            result = rgs.impact_for(task, PROFILE)
        self.assertEqual(result, {'error': 'bad'})

    def test_autofix_log_secret_beyond_tail_redacts_on_rounds_exhausted(self):
        part1, part2 = '-----BEGIN RSA ', 'PRIVATE KEY-----'
        fake_hdr = part1 + part2
        cmd = (
            f'python -c "import sys; print(\'{part1}\' + \'{part2}\'); '
            'print(chr(10).join([\'noise\'] * 20)); print(\'Error: boom\'); sys.exit(1)"'
        )
        sec_profile = {**AUTOFIX_PROFILE, 'commands': {'quick': [cmd]}}
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(sec_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'secret in full log'], self.repo)

        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1', '--rounds', '0',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 9, out)
        self.assertEqual(data['reason'], 'rounds_exhausted')
        self.assertTrue(data['last_check']['commands'][0]['tail_redacted'])
        self.assertNotIn(fake_hdr, out)

    def test_autofix_log_secret_beyond_tail_stops_with_secret_in_notes(self):
        part1, part2 = '-----BEGIN RSA ', 'PRIVATE KEY-----'
        fake_hdr = part1 + part2
        cmd = (
            f'python -c "import sys; print(\'{part1}\' + \'{part2}\'); '
            'print(chr(10).join([\'noise\'] * 20)); print(\'Error: boom\'); sys.exit(1)"'
        )
        sec_profile = {**AUTOFIX_PROFILE, 'commands': {'quick': [cmd]}}
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(sec_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'secret in full log'], self.repo)

        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state},
        )
        self.assertEqual(code, 7, out)
        self.assertEqual(data['reason'], 'secret_in_notes')
        self.assertEqual(calls(self.af_state), [])
        log_name = os.path.basename(data['last_check']['commands'][0]['log'])
        log_hits = [h for h in data['secret_hits'] if h.get('source') == log_name]
        self.assertTrue(log_hits, data['secret_hits'])
        self.assertEqual(log_hits[0]['kind'], 'private-key')
        self.assertNotIn(fake_hdr, out)

    def test_autofix_fix_outside_allowed_stops_with_fix_failed(self):
        self.prepare_and_impl()
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state, 'FAKE_AGY_AUTOFIX': 'write:CLAUDE.md:x'},
        )
        self.assertEqual(code, 4, out)
        self.assertEqual(data['reason'], 'fix_failed')
        self.assertEqual(data['rounds'][0]['scope']['outside_allowed'], ['CLAUDE.md'])

    def test_check_test_changes_excludes_deny_read_env(self):
        sec_profile = {**AUTOFIX_PROFILE, 'secrets': {'deny_read': ['.env']}}
        write(os.path.join(self.repo, '.rgs', 'profile.json'), json.dumps(sec_profile))
        git(['add', '.rgs/profile.json'], self.repo)
        git(['commit', '-q', '-m', 'deny read .env'], self.repo)

        wt = self.prepare_and_impl()
        write(os.path.join(wt, 'calc.py'), 'def add(a, b):\n    return a + b\n')
        write(os.path.join(wt, 'tests', '.env'), '@skip\n')
        code, data, out = self.rgs('check', '--task', 't1', '--level', 'quick')
        self.assertIn('test_changes', data, out)
        self.assertNotIn('tests/.env', [s['file'] for s in data['test_changes']['new_skips']])

    def test_autofix_records_metrics_for_passed_and_stopped(self):
        self.prepare_and_impl('t1')
        code, data, out = self.rgs(
            'autofix', '--task', 't1',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state,
                 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    return a + b\\n'},
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(data['result'], 'passed')

        self.prepare_and_impl('t2')
        code2, data2, out2 = self.rgs(
            'autofix', '--task', 't2',
            scenario='autofix_fix',
            env={'FAKE_AGY_DIR': self.af_state,
                 'FAKE_AGY_AUTOFIX': 'write:calc.py:def add(a, b):\\n    # shift\\n    return a - b\\n'},
        )
        self.assertEqual(code2, 6, out2)
        self.assertEqual(data2['reason'], 'same_failure')

        with open(os.path.join(self.repo, '.rgs', 'metrics.jsonl'), encoding='utf-8') as f:
            records = [json.loads(line) for line in f if line.strip()]
        t1_af_fixes = [r for r in records if r['event'] == 'agy' and r['task'] == 't1' and r['step'] == 'autofix-fix']
        self.assertEqual(len(t1_af_fixes), 1)
        self.assertEqual(t1_af_fixes[0]['round'], 1)
        t1_af = [r for r in records if r['event'] == 'autofix' and r['task'] == 't1']
        self.assertEqual(len(t1_af), 1)
        self.assertEqual(t1_af[0]['flow'], 'main')
        self.assertEqual(t1_af[0]['result'], 'passed')
        self.assertIsNone(t1_af[0]['reason'])
        self.assertEqual(t1_af[0]['fix_rounds'], 1)
        self.assertIsInstance(t1_af[0]['wall_s'], (int, float))

        t2_af = [r for r in records if r['event'] == 'autofix' and r['task'] == 't2']
        self.assertEqual(len(t2_af), 1)
        self.assertEqual(t2_af[0]['result'], 'stopped')
        self.assertEqual(t2_af[0]['reason'], 'same_failure')
        self.assertEqual(t2_af[0]['fix_rounds'], 1)


if __name__ == '__main__':
    unittest.main()
