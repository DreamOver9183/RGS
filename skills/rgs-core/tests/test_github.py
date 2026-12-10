"""The /rgs-pr GitHub steps (ship, review --pr --post, stacking) against fake_gh.py and a bare remote."""
import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from helpers import FAKE_AGY, FAKE_GH, TempDir, calls, git, make_repo, run_script, write
import impact_index
import review
import rgs_common as rc

PROFILE = {
    'knowledge_base': ['CLAUDE.md'],
    'shell': 'bash',
    'commands': {'quick': ['python -c "import calc"'], 'verify': ['python -c "print(42)"']},
    'agy': {'implementer': {'models': ['gemini-test-impl']}, 'reviewer': {'models': ['gemini-test-review']}},
}
SPEC = """# M{n}

## 可修改的檔案

- `{file}`

## 驗收條件

- 有改到
"""


class GitHubFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo, self.remote = make_repo(self.tmp.path, PROFILE, files={
            'calc.py': 'def add(a, b):\n    return a + b\n', 'more.py': 'X = 1\n', 'CLAUDE.md': '# KB\n'})
        self.agy_dir = os.path.join(self.tmp.path, 'agy')
        self.gh_dir = os.path.join(self.tmp.path, 'gh')
        self.env = {'FAKE_AGY_DIR': self.agy_dir, 'FAKE_GH_DIR': self.gh_dir}
        self.msg = os.path.join(self.tmp.path, 'msg.txt')
        write(self.msg, 'feat: change\n')
        self.body = os.path.join(self.tmp.path, 'body.md')
        write(self.body, '## 變更摘要\n\n- 測試用 PR\n')

    def tearDown(self):
        self.tmp.cleanup()

    def rgs(self, *args, scenario='implement', env=None):
        return run_script('rgs.py', list(args), self.repo, scenario, {**self.env, **(env or {})})

    def gh_calls(self):
        return [c['argv'] for c in calls(self.gh_dir)]

    def pr(self, number):
        with open(os.path.join(self.gh_dir, 'prs', f'{number}.json'), encoding='utf-8') as f:
            return json.load(f)

    def task_state(self, task):
        with open(os.path.join(self.repo, '.rgs', 'state.json'), encoding='utf-8') as f:
            return json.load(f)['tasks'][task]

    def ship(self, task, env=None):
        return self.rgs('ship', '--task', task, '--message-file', self.msg, '--title', f'feat: {task}',
                        '--body-file', self.body, env=env)

    def prepare_and_implement(self, task, branch, file, stack_on=None):
        spec = os.path.join(self.tmp.path, f'{task}.md')
        write(spec, SPEC.format(n=task, file=file))
        args = ['prepare', '--task', task, '--spec', spec, '--flow', 'pr', '--branch', branch]
        code, data, out = self.rgs(*args, *(['--stack-on', stack_on] if stack_on else []))
        self.assertEqual(code, 0, out)
        code, data, out = self.rgs('implement', '--task', task, env={'FAKE_AGY_WRITE': file})
        self.assertEqual(code, 0, out)

    def shipped(self, task, branch, file='calc.py', stack_on=None):
        self.prepare_and_implement(task, branch, file, stack_on)
        code, data, out = self.ship(task)
        self.assertEqual(code, 0, out)
        return data

    def test_ship_opens_pr_and_records_number(self):
        data = self.shipped('m1', 'feat/m1-sub')
        self.assertTrue(data['shipped'])
        self.assertEqual(data['pr'], 1)
        self.assertEqual(data['base'], 'main')
        self.assertTrue(data['url'].endswith('/pull/1'))
        state = self.task_state('m1')
        self.assertEqual((state['pr'], state['pr_url'], state['step']), (1, data['url'], 'pr-open'))
        pr = self.pr(1)
        self.assertEqual((pr['base'], pr['head'], pr['title']), ('main', 'feat/m1-sub', 'feat: m1'))
        self.assertIn('測試用 PR', pr['body'])
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m1-sub'], self.remote), data['commit'])

    def test_ship_again_pushes_to_the_existing_pr(self):
        first = self.shipped('m1', 'feat/m1-sub')
        notes = os.path.join(self.tmp.path, 'fix.md')
        write(notes, '# 修正\n\n1. 再改一次\n')
        code, data, out = self.rgs('fix', '--task', 'm1', '--notes', notes, env={'FAKE_AGY_WRITE': 'calc.py'})
        self.assertEqual(code, 0, out)
        # The PR exists, so no title or body is needed.
        code, data, out = self.rgs('ship', '--task', 'm1', '--message-file', self.msg)
        self.assertEqual(code, 0, out)
        self.assertEqual(data['pr'], 1)
        self.assertIn('existing PR', data['note'])
        self.assertEqual([a[:2] for a in self.gh_calls()].count(['pr', 'create']), 1)
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m1-sub'], self.remote), data['commit'])
        self.assertEqual(git(['rev-parse', data['commit'] + '^'], self.remote), first['commit'])

    def test_stacked_pr_targets_the_parent_branch(self):
        self.shipped('m1', 'feat/m1-sub')
        data = self.shipped('m2', 'feat/m2-more', file='more.py', stack_on='m1')
        self.assertEqual((data['pr'], data['base']), (2, 'feat/m1-sub'))
        self.assertEqual(self.pr(2)['base'], 'feat/m1-sub')
        diff = run_script('review.py', ['--pr', '2', '--task', 'm2'], self.repo, 'ok', self.env)[1]
        self.assertEqual(diff['verdict'], 'PASS')
        with open(os.path.join(os.path.dirname(diff['report']), 'pr.diff'), encoding='utf-8') as f:
            reviewed = f.read()
        self.assertIn('more.py', reviewed)
        self.assertNotIn('calc.py', reviewed)

    def merge_pr1(self, squash=False):
        """What the user does on GitHub: merge PR #1 into main."""
        git(['fetch', '-q', 'origin'], self.repo)
        if squash:
            git(['merge', '-q', '--squash', 'origin/feat/m1-sub'], self.repo)
            git(['commit', '-q', '-m', 'feat: m1 (#1)'], self.repo)
        else:
            git(['merge', '-q', '--no-ff', '-m', 'Merge pull request #1', 'origin/feat/m1-sub'], self.repo)
        git(['push', '-q', 'origin', 'main'], self.repo)
        pr = self.pr(1)
        pr['state'] = 'MERGED'
        write(os.path.join(self.gh_dir, 'prs', '1.json'), json.dumps(pr))

    def remote_diff(self, rev_range):
        return git(['diff', '--name-only', rev_range], self.remote).split()

    def test_retarget_after_a_merge_commit(self):
        self.shipped('m1', 'feat/m1-sub')
        m2 = self.shipped('m2', 'feat/m2-more', file='more.py', stack_on='m1')
        self.merge_pr1()
        code, data, out = self.rgs('retarget', '--task', 'm2')
        self.assertEqual(code, 0, out)
        self.assertFalse(data['rebased'])
        self.assertEqual((data['pr'], data['pr_base']), (2, 'main'))
        self.assertEqual(self.pr(2)['base'], 'main')
        state = self.task_state('m2')
        self.assertEqual((state['base'], state.get('stack_on'), state['step']), ('origin/main', None, 'retargeted'))
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m2-more'], self.remote), m2['commit'])
        self.assertEqual(self.remote_diff('main...feat/m2-more'), ['more.py'])
        # m1 can now be cleaned up (as in "merged") without breaking m2's diff.
        code, _, out = self.rgs('cleanup', '--task', 'm1', '--delete-branch')
        self.assertEqual(code, 0, out)
        code, data, out = self.rgs('diff', '--task', 'm2')
        self.assertEqual(code, 0, out)
        self.assertEqual([line.split('|')[0].strip() for line in data['stat'][:-1]], ['more.py'])

    def test_retarget_after_a_squash_merge_rebases_onto_main(self):
        self.shipped('m1', 'feat/m1-sub')
        self.shipped('m2', 'feat/m2-more', file='more.py', stack_on='m1')
        self.merge_pr1(squash=True)
        code, data, out = self.rgs('retarget', '--task', 'm2')
        self.assertEqual(code, 0, out)
        self.assertTrue(data['rebased'])
        self.assertTrue(data['pushed'])
        main = git(['rev-parse', 'refs/heads/main'], self.remote)
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m2-more^'], self.remote), main)
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m2-more'], self.remote), data['commit'])
        self.assertEqual(self.task_state('m2')['commit'], data['commit'])
        self.assertEqual(self.remote_diff('main...feat/m2-more'), ['more.py'])
        self.assertIn(['pr', 'edit', '2', '--base', 'main'], self.gh_calls())

    def test_retarget_leaves_a_closed_pr_alone(self):
        self.shipped('m1', 'feat/m1-sub')
        m2 = self.shipped('m2', 'feat/m2-more', file='more.py', stack_on='m1')
        self.merge_pr1(squash=True)
        pr = self.pr(2)
        pr['state'] = 'CLOSED'
        write(os.path.join(self.gh_dir, 'prs', '2.json'), json.dumps(pr))
        code, data, out = self.rgs('retarget', '--task', 'm2')
        self.assertEqual(code, 10, out)
        self.assertEqual(data['pr_state'], 'CLOSED')
        self.assertFalse(data['rebased'])
        wt = os.path.join(self.tmp.path, 'repo.rgs', 'm2')
        self.assertEqual(git(['rev-parse', 'HEAD'], wt), m2['commit'])
        self.assertEqual(self.task_state('m2')['stack_on'], 'm1')

    def test_retarget_waits_for_the_parent_merge(self):
        self.shipped('m1', 'feat/m1-sub')
        m2 = self.shipped('m2', 'feat/m2-more', file='more.py', stack_on='m1')
        code, data, out = self.rgs('retarget', '--task', 'm2')
        self.assertEqual(code, 1, out)
        self.assertIn('not merged', data['error'])
        self.assertEqual(self.pr(2)['base'], 'feat/m1-sub')
        self.assertEqual(self.task_state('m2')['stack_on'], 'm1')
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m2-more'], self.remote), m2['commit'])

    def test_new_pr_needs_title_and_body_before_committing(self):
        self.prepare_and_implement('m1', 'feat/m1-sub', 'calc.py')
        code, data, out = self.rgs('ship', '--task', 'm1', '--message-file', self.msg)
        self.assertEqual(code, 2, out)
        self.assertIn('--title', data['error'])
        self.assertEqual(git(['rev-list', '--count', 'feat/m1-sub'], self.repo), '1')
        self.assertEqual(self.gh_calls(), [])

    def test_failed_pr_create_is_reported(self):
        self.prepare_and_implement('m1', 'feat/m1-sub', 'calc.py')
        code, data, out = self.ship('m1', env={'FAKE_GH_FAIL': 'pr create'})
        self.assertEqual(code, 10, out)
        self.assertFalse(data['shipped'])
        self.assertIn('pr create failed', data['stderr'])
        self.assertIsNone(self.task_state('m1').get('pr'))
        self.assertEqual(git(['rev-parse', 'refs/heads/feat/m1-sub'], self.remote), data['commit'])

    def assert_review_saw_only_the_worktree(self, data, inputs):
        """agy gets paths in the review worktree only; inputs and outputs stay in the run dir."""
        call = calls(self.agy_dir)[-1]
        argv, prompt = call['argv'], call['argv'][1]
        review_wt = os.path.join(self.tmp.path, 'repo.rgs', 'review-pr-1')
        io = os.path.join(review_wt, '.rgs-review')
        self.assertIn(f'`{os.path.join(review_wt, "CLAUDE.md")}`', prompt)
        for name in inputs:
            if name != 'schema.json':
                self.assertIn(f'`{os.path.join(io, name)}`', prompt)
        self.assertEqual(argv[argv.index('--json-schema') + 1], os.path.join(io, 'schema.json'))
        self.assertNotIn('--add-dir', argv)
        self.assertEqual(call['missing_paths'], [])
        self.assertIsNotNone(call['guard'])
        self.assertEqual([os.path.normcase(r) for r in call['guard']['roots']], [os.path.normcase(review_wt)])
        # repo.rgs/ also starts with "repo", so look for the main checkout as a folder.
        top = git(['rev-parse', '--show-toplevel'], self.repo)
        roots = {p.replace('\\', '/').rstrip('/').lower() for p in (self.repo, top)}
        for text in [*argv, call['cwd']]:
            text = text.replace('\\', '/').lower()
            for root in roots:
                self.assertNotEqual(text.rstrip('/'), root)
                self.assertNotIn(root + '/', text)
        rd = os.path.dirname(data['report'])
        for name in inputs + ['agy.prompt.md', 'agy.json', 'agy.err', 'guard.log', 'review.json', 'review.md']:
            self.assertTrue(os.path.isfile(os.path.join(rd, name)), name)
        self.assertFalse(os.path.exists(review_wt))
        with open(os.path.join(self.repo, '.git', 'info', 'exclude'), encoding='utf-8') as f:
            self.assertIn('/.rgs-review/', f.read().splitlines())

    def test_review_pr_posts_the_report_and_appends_the_ledger(self):
        self.shipped('m1', 'feat/m1-sub')
        ledger = os.path.join(self.repo, 'docs', 'rgs', 'reviews', 'PR-1.md')
        args = ['--pr', '1', '--task', 'm1', '--ledger', ledger, '--post']
        code, data, out = run_script('review.py', args, self.repo, 'review_findings', self.env)
        self.assertEqual(code, 0, out)
        self.assertEqual((data['verdict'], data['posted'], data['round']), ('CHANGES_REQUESTED', True, 1))
        with open(data['report'], encoding='utf-8') as f:
            report = f.read()
        self.assertIn('PR #1「feat: m1」', report)
        self.assertEqual(self.pr(1)['comments'], [report])
        with open(ledger, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('第 1 輪審查', text)
        self.assertIn('PR 留言：https://github.com/owner/repo/pull/1#issuecomment-1', text)
        self.assertIn('報告：`.rgs/runs/m1/review-1/review.md`', text)
        self.assertEqual(text.count('待裁決'), 2)
        self.assert_review_saw_only_the_worktree(data, ['pr.diff', 'impact.md', 'reviewer-rules.md', 'schema.json'])

        note = os.path.join(self.tmp.path, 'note.md')
        write(note, '# 審查備註\n\n上一輪：採納 1、不採納 2\n')
        code, data, out = run_script('review.py', args + ['--note', note], self.repo, 'ok', self.env)
        self.assertEqual(code, 0, out)
        self.assertEqual((data['verdict'], data['round']), ('PASS', 2))
        self.assert_review_saw_only_the_worktree(data, ['pr.diff', 'impact.md', 'note.md', 'reviewer-rules.md', 'schema.json'])
        self.assertEqual(len(self.pr(1)['comments']), 2)
        with open(ledger, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('第 2 輪審查', text)
        self.assertTrue(text.startswith('# 審查裁決紀錄：PR #1'))

    def test_failed_post_keeps_the_verdict_and_the_ledger(self):
        self.shipped('m1', 'feat/m1-sub')
        ledger = os.path.join(self.repo, 'docs', 'rgs', 'reviews', 'PR-1.md')
        code, data, out = run_script('review.py', ['--pr', '1', '--task', 'm1', '--ledger', ledger, '--post'],
                                     self.repo, 'review_findings', {**self.env, 'FAKE_GH_FAIL': 'pr comment'})
        self.assertEqual(code, 0, out)
        self.assertEqual((data['verdict'], data['posted']), ('CHANGES_REQUESTED', False))
        self.assertIn('pr comment failed', data['post_error'])
        with open(ledger, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('判定 CHANGES_REQUESTED', text)
        self.assertNotIn('PR 留言', text)

    def test_review_without_post_leaves_the_pr_alone(self):
        self.shipped('m1', 'feat/m1-sub')
        code, data, out = run_script('review.py', ['--pr', '1', '--task', 'm1'], self.repo, 'ok', self.env)
        self.assertEqual(code, 0, out)
        self.assertFalse(data['posted'])
        self.assertEqual(self.pr(1)['comments'], [])
        self.assertNotIn(['pr', 'comment'], [a[:2] for a in self.gh_calls()])

    def test_review_pr_includes_impact_index_and_fetches_missing_base(self):
        write(os.path.join(self.repo, 'more.py'), 'from calc import add\nRES = add(1, 2)\n')
        git(['add', 'more.py'], self.repo)
        git(['commit', '-q', '-m', 'use add'], self.repo)
        git(['push', '-q', 'origin', 'main'], self.repo)

        spec = os.path.join(self.tmp.path, 'm1.md')
        write(spec, SPEC.format(n='m1', file='calc.py'))
        code, _, out = self.rgs('prepare', '--task', 'm1', '--spec', spec, '--flow', 'pr', '--branch', 'feat/m1-sub')
        self.assertEqual(code, 0, out)
        wt = os.path.join(self.tmp.path, 'repo.rgs', 'm1')
        write(os.path.join(wt, 'calc.py'), 'def add(a, b, c=0):\n    return a + b + c\n')
        code, _, out = self.ship('m1')
        self.assertEqual(code, 0, out)

        git(['update-ref', '-d', 'refs/remotes/origin/main'], self.repo)
        code, data, out = run_script('review.py', ['--pr', '1', '--task', 'm1'], self.repo, 'ok', self.env)
        self.assertEqual(code, 0, out)
        self.assertNotIn('impact_error', data)
        rd = os.path.dirname(data['report'])
        with open(os.path.join(rd, 'impact.md'), encoding='utf-8') as f:
            impact_md = f.read()
        self.assertIn('### add（簽名變更；定義在 `calc.py`）', impact_md)
        self.assertIn('[外部] `more.py:2: RES = add(1, 2)`', impact_md)
        prompt = calls(self.agy_dir)[-1]['argv'][1]
        self.assertIn('impact.md', prompt)
        self.assertIn('correctness 與 architecture', prompt)

    def test_review_task_has_impact_and_failure_reports_impact_error(self):
        write(os.path.join(self.repo, 'more.py'), 'from calc import add\nRES = add(1, 2)\n')
        git(['add', 'more.py'], self.repo)
        git(['commit', '-q', '-m', 'use add'], self.repo)
        git(['push', '-q', 'origin', 'main'], self.repo)

        spec = os.path.join(self.tmp.path, 'm1.md')
        write(spec, SPEC.format(n='m1', file='calc.py'))
        code, _, out = self.rgs('prepare', '--task', 'm1', '--spec', spec)
        self.assertEqual(code, 0, out)
        wt = os.path.join(self.tmp.path, 'repo.rgs', 'm1')
        write(os.path.join(wt, 'calc.py'), 'def add(a, b, c=0):\n    return a + b + c\n')

        code, data, out = run_script('review.py', ['--task', 'm1'], self.repo, 'ok', self.env)
        self.assertEqual(code, 0, out)
        self.assertNotIn('impact_error', data)
        rd = os.path.dirname(data['report'])
        with open(os.path.join(rd, 'impact.md'), encoding='utf-8') as f:
            impact_md = f.read()
        self.assertIn('### add（簽名變更；定義在 `calc.py`）', impact_md)
        self.assertIn('[外部] `more.py:2: RES = add(1, 2)`', impact_md)
        self.assertIn('impact.md', calls(self.agy_dir)[-1]['argv'][1])

        buf = io.StringIO()
        old_cwd = os.getcwd()
        env = {'RGS_AGY': FAKE_AGY, 'RGS_GH': FAKE_GH, 'FAKE_AGY_SCENARIO': 'ok', **self.env}
        args = argparse.Namespace(pr=None, task='m1', diff_base=None, head='HEAD', spec=None,
                                  note=None, ledger=None, model=None, timeout=None, post=False)
        try:
            os.chdir(self.repo)
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(impact_index, 'build', side_effect=RuntimeError('boom impact')), \
                    contextlib.redirect_stdout(buf):
                rc_code = review.review(args)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(rc_code, 0, buf.getvalue())
        err_data = json.loads(buf.getvalue())
        self.assertEqual(err_data['verdict'], 'PASS')
        self.assertEqual(err_data['impact_error'], 'boom impact')
        err_rd = os.path.dirname(err_data['report'])
        with open(os.path.join(err_rd, 'impact.md'), encoding='utf-8') as f:
            self.assertIn('索引產生失敗：boom impact', f.read())

    def test_review_impact_error_sanitizes_repo_and_worktree_paths(self):
        spec = os.path.join(self.tmp.path, 'm1.md')
        write(spec, SPEC.format(n='m1', file='calc.py'))
        code, _, out = self.rgs('prepare', '--task', 'm1', '--spec', spec)
        self.assertEqual(code, 0, out)
        wt = os.path.join(self.tmp.path, 'repo.rgs', 'm1')
        write(os.path.join(wt, 'calc.py'), 'def add(a, b, c=0):\n    return a + b + c\n')

        buf = io.StringIO()
        old_cwd = os.getcwd()
        env = {'RGS_AGY': FAKE_AGY, 'RGS_GH': FAKE_GH, 'FAKE_AGY_SCENARIO': 'ok', **self.env}
        args = argparse.Namespace(pr=None, task='m1', diff_base=None, head='HEAD', spec=None,
                                  note=None, ledger=None, model=None, timeout=None, post=False)
        msg = f'failed at {self.repo} and {self.repo.replace(chr(92), "/")} and {wt}'
        try:
            os.chdir(self.repo)
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(impact_index, 'build', side_effect=RuntimeError(msg)), \
                    contextlib.redirect_stdout(buf):
                rc_code = review.review(args)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(rc_code, 0, buf.getvalue())
        err_data = json.loads(buf.getvalue())
        self.assertNotIn(self.repo, err_data['impact_error'])
        self.assertNotIn(self.repo.replace('\\', '/'), err_data['impact_error'])
        self.assertNotIn(wt, err_data['impact_error'])
        self.assertIn('<repo>', err_data['impact_error'])
        self.assertIn('<worktree>', err_data['impact_error'])
        err_rd = os.path.dirname(err_data['report'])
        with open(os.path.join(err_rd, 'impact.md'), encoding='utf-8') as f:
            impact_md = f.read()
        self.assertNotIn(self.repo, impact_md)
        self.assertNotIn(self.repo.replace('\\', '/'), impact_md)
        self.assertNotIn(wt, impact_md)
        self.assertIn('<repo>', impact_md)
        self.assertIn('<worktree>', impact_md)

    def _assert_bad_base_ref_rejected(self, bad_ref):
        self.shipped('m1', 'feat/m1-sub')
        gh_stub = os.path.join(self.tmp.path, 'gh_stub.py')
        write(
            gh_stub,
            (
                'import json, subprocess, sys\n'
                f'proc = subprocess.run([sys.executable, {FAKE_GH!r}, *sys.argv[1:]], capture_output=True, encoding="utf-8")\n'
                'if proc.returncode != 0:\n'
                '    sys.stderr.write(proc.stderr)\n'
                '    sys.exit(proc.returncode)\n'
                'if sys.argv[1:3] == ["pr", "view"]:\n'
                '    d = json.loads(proc.stdout)\n'
                f'    d["baseRefName"] = {bad_ref!r}\n'
                '    print(json.dumps(d))\n'
                'else:\n'
                '    sys.stdout.write(proc.stdout)\n'
            ),
        )
        buf = io.StringIO()
        old_cwd = os.getcwd()
        env = {'RGS_AGY': FAKE_AGY, 'RGS_GH': gh_stub, 'FAKE_AGY_SCENARIO': 'ok', **self.env}
        args = argparse.Namespace(pr=1, task='m1', diff_base=None, head='HEAD', spec=None,
                                  note=None, ledger=None, model=None, timeout=None, post=False)
        try:
            os.chdir(self.repo)
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(rc, 'git', wraps=rc.git) as git_mock, \
                    contextlib.redirect_stdout(buf):
                rc_code = review.review(args)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(rc_code, 0, buf.getvalue())
        err_data = json.loads(buf.getvalue())
        self.assertEqual(err_data['verdict'], 'PASS')
        self.assertIn('invalid PR baseRefName', err_data['impact_error'])
        fetch_calls = [c.args[0] for c in git_mock.call_args_list if c.args and c.args[0][0] == 'fetch']
        self.assertFalse(any(bad_ref in ' '.join(argv) for argv in fetch_calls), fetch_calls)

    def test_review_pr_rejects_malicious_base_ref_without_fetch(self):
        self._assert_bad_base_ref_rejected('--upload-pack=x')

    def test_review_pr_rejects_reflog_base_ref_without_fetch(self):
        self._assert_bad_base_ref_rejected('@{-1}')

    def test_review_records_metrics(self):
        self.shipped('m1', 'feat/m1-sub')
        code, data, out = run_script('review.py', ['--pr', '1', '--task', 'm1'], self.repo, 'ok', self.env)
        self.assertEqual(code, 0, out)
        self.assertEqual(data['verdict'], 'PASS')

        code2, _, out2 = run_script('review.py', ['--pr', '1', '--task', 'm1'], self.repo, 'no_struct', self.env)
        self.assertEqual(code2, 5, out2)

        metrics_file = os.path.join(self.repo, '.rgs', 'metrics.jsonl')
        with open(metrics_file, encoding='utf-8') as f:
            lines = f.read().splitlines()
        # Line 0 is from prepare+implement in self.shipped(); lines 1 and 2 are the two reviews.
        self.assertEqual(len(lines), 3)
        rev1 = json.loads(lines[1])
        self.assertEqual(rev1['event'], 'agy')
        self.assertEqual(rev1['flow'], 'review')
        self.assertEqual(rev1['step'], 'review')
        self.assertEqual(rev1['task'], 'm1')
        self.assertEqual(rev1['round'], 1)
        self.assertEqual(rev1['model'], 'gemini-test-review')
        self.assertEqual(rev1['kind'], 'ok')
        self.assertFalse(rev1['continued'])
        self.assertIsInstance(rev1['wall_s'], (int, float))
        self.assertEqual(rev1['usage'], {
            'input_tokens': 1000, 'output_tokens': 10, 'thinking_tokens': 0, 'cache_read_tokens': 0,
        })
        self.assertNotIn(os.path.basename(self.tmp.path), lines[1])
        self.assertNotIn(self.tmp.path, json.dumps(json.loads(lines[1]), ensure_ascii=False).replace('\\\\', '\\'))
        self.assertNotIn('def add', lines[1])

        rev2 = json.loads(lines[2])
        self.assertEqual(rev2['step'], 'review')
        self.assertEqual(rev2['round'], 2)
        self.assertEqual(rev2['kind'], 'empty')


if __name__ == '__main__':
    unittest.main()
