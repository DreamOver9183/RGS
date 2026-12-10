"""Unit and git-ref tests for tamper_check.py."""
import os
import shutil
import subprocess
import unittest
from unittest import mock

from helpers import TempDir, git, make_repo, run_script, write

import rgs_common as rc
import tamper_check


class TamperCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_compare_detects_deleted_assert_decrease_and_new_skips(self):
        before = {
            'tests/test_a.py': 'assert x == 1\nself.assertEqual(a, b)\n',
            'tests/test_b.py': 'assert y == 2\n',
        }
        after = {
            'tests/test_a.py': '@unittest.skip("later")\nassert x == 1\n',
        }
        res = tamper_check.compare(before, after)
        self.assertTrue(res['hit'])
        self.assertEqual(res['deleted'], ['tests/test_b.py'])
        self.assertEqual(res['assert_decrease'], [{'file': 'tests/test_a.py', 'before': 2, 'after': 1}])
        self.assertEqual(res['new_skips'], [{'file': 'tests/test_a.py', 'line': '@unittest.skip("later")'}])

    def test_new_file_not_counted_as_assert_decrease(self):
        res_clean = tamper_check.compare({}, {'tests/test_new.py': 'x = 1\n'})
        self.assertFalse(res_clean['hit'])
        self.assertEqual(res_clean['assert_decrease'], [])

        res_with_skip = tamper_check.compare({}, {'tests/test_new.py': '@skip\ndef test_x(): pass\n'})
        self.assertTrue(res_with_skip['hit'])
        self.assertEqual(res_with_skip['assert_decrease'], [])
        self.assertEqual(res_with_skip['new_skips'], [{'file': 'tests/test_new.py', 'line': '@skip'}])

    def test_existing_same_skip_not_new_but_extra_copy_is(self):
        before = {'test_a.py': '    @skip\n    self.skipTest("later")\n'}
        after_same = {'test_a.py': '        @skip\n  self.skipTest("later")\n'}
        res_same = tamper_check.compare(before, after_same)
        self.assertFalse(res_same['hit'])
        self.assertEqual(res_same['new_skips'], [])

        after_extra = {'test_a.py': '@skip\n@skip\nself.skipTest("later")\n'}
        res_extra = tamper_check.compare(before, after_extra)
        self.assertTrue(res_extra['hit'])
        self.assertEqual(res_extra['new_skips'], [{'file': 'test_a.py', 'line': '@skip'}])

    def test_assert_and_skip_patterns_positives_and_negatives(self):
        assert_positives = [
            '    assert x == 1',
            'self.assertEqual(1, 1)',
            'expect(x).toBe(1)',
            'XCTAssertEqual(a, b)',
            'require.NoError(err)',
            't.Errorf("bad")',
        ]
        assert_negatives = [
            'assertion_count = 0',
            'assert_flag = True',
            '# assert x == 1',
            'expected = 1',
            't.Log("ok")',
        ]
        res_pos = tamper_check.compare(
            {'test_a.py': '\n'.join(assert_positives) + '\n'},
            {'test_a.py': 'pass\n'},
        )
        self.assertEqual(res_pos['assert_decrease'], [{'file': 'test_a.py', 'before': 6, 'after': 0}])

        res_neg = tamper_check.compare(
            {'test_a.py': '\n'.join(assert_negatives) + '\n'},
            {'test_a.py': 'pass\n'},
        )
        self.assertFalse(res_neg['hit'])
        self.assertEqual(res_neg['assert_decrease'], [])

        skip_positives = [
            '@unittest.skip("r")',
            '@unittest.skipIf(True, "r")',
            '@skip',
            'self.skipTest("later")',
            '@pytest.mark.skip',
            '@pytest.mark.xfail',
            'pytest.skip("r")',
            '@Ignore',
            '@Disabled',
            'it.skip("x", () => {})',
            'xit("x", () => {})',
            't.Skip("later")',
        ]
        skip_negatives = [
            'skip_list = []',
            'skip_reason = "none"',
            'def skip_helper(): pass',
            'skipped = True',
        ]
        res_skip = tamper_check.compare(
            {'test_a.py': ''},
            {'test_a.py': '\n'.join(skip_positives + skip_negatives) + '\n'},
        )
        self.assertEqual([item['line'] for item in res_skip['new_skips']], skip_positives)

    def test_snapshot_at_git_ref_and_skips_binary_and_ignored(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={
                'tests/test_calc.py': 'def test_ok():\n    assert 1 == 1\n    assert 2 == 2\n',
                '.gitignore': 'tests/ignored_test.py\n',
            },
        )
        bin_committed = os.path.join(repo, 'tests', 'bin_test.py')
        with open(bin_committed, 'wb') as f:
            f.write(b'assert 1\x00\x01\x02')
        git(['add', '-A'], repo)
        git(['commit', '-q', '-m', 'add binary test'], repo)

        globs = rc.DEFAULT_PROFILE['tests']['globs']
        before = tamper_check.snapshot_at(repo, 'HEAD', globs)
        self.assertEqual(list(before.keys()), ['tests/test_calc.py'])

        # Modify tracked test, add untracked test, add ignored test, add untracked binary test.
        write(os.path.join(repo, 'tests', 'test_calc.py'), 'def test_ok():\n    assert 1 == 1\n')
        write(os.path.join(repo, 'tests', 'test_extra.py'), '@skip\ndef test_extra(): pass\n')
        write(os.path.join(repo, 'tests', 'ignored_test.py'), 'assert 1 == 1\n')
        with open(os.path.join(repo, 'tests', 'bin2_test.py'), 'wb') as f:
            f.write(b'assert 2\x00\xff')

        after = tamper_check.snapshot(repo, globs)
        self.assertEqual(sorted(after.keys()), ['tests/test_calc.py', 'tests/test_extra.py'])

        comp = tamper_check.compare(before, after)
        self.assertTrue(comp['hit'])
        self.assertEqual(comp['assert_decrease'], [{'file': 'tests/test_calc.py', 'before': 2, 'after': 1}])
        self.assertEqual(comp['new_skips'], [{'file': 'tests/test_extra.py', 'line': '@skip'}])

    def test_cli_mode_exits_6_on_tamper(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'test_calc.py': 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 1)\n'},
        )
        spec = os.path.join(self.tmp.path, 'spec.md')
        write(spec, '# Spec\n\n## 可修改的檔案\n\n- `test_calc.py`\n')
        code, _, out = run_script('rgs.py', ['prepare', '--task', 't1', '--spec', spec], repo)
        self.assertEqual(code, 0, out)

        code, data, out = run_script('tamper_check.py', ['--task', 't1'], repo)
        self.assertEqual(code, 0, out)
        self.assertFalse(data['hit'])

        wt = os.path.join(self.tmp.path, 'repo.rgs', 't1')
        write(os.path.join(wt, 'test_calc.py'), 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n')
        code, data, out = run_script('tamper_check.py', ['--task', 't1'], repo)
        self.assertEqual(code, 6, out)
        self.assertTrue(data['hit'])
        self.assertEqual(data['assert_decrease'], [{'file': 'test_calc.py', 'before': 1, 'after': 0}])

    def test_compare_task_base_only_reads_changed_files(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={
                'tests/test_a.py': 'assert 1 == 1\nassert 2 == 2\n',
                'tests/test_b.py': 'assert 3 == 3\nassert 4 == 4\n',
            },
        )
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        only_a = tamper_check.snapshot_at(repo, 'HEAD', globs, only={'tests/test_a.py'})
        self.assertEqual(list(only_a.keys()), ['tests/test_a.py'])

        write(os.path.join(repo, 'tests', 'test_a.py'), 'assert 1 == 1\n')
        with mock.patch.object(tamper_check.subprocess, 'run', wraps=subprocess.run) as mock_run:
            comp = tamper_check.compare_task_base(repo, 'HEAD', globs)
        self.assertTrue(comp['hit'])
        self.assertEqual(comp['assert_decrease'], [{'file': 'tests/test_a.py', 'before': 2, 'after': 1}])
        show_calls = [c[0][0] for c in mock_run.call_args_list if c[0] and c[0][0][:2] == ['git', 'show']]
        self.assertEqual(len(show_calls), 1)
        self.assertTrue(show_calls[0][2].endswith(':tests/test_a.py'))

    def test_compare_task_base_detects_rename_to_non_test_as_deleted(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\nassert 2 == 2\n'},
        )
        base_sha = git(['rev-parse', 'HEAD'], repo)
        git(['mv', 'tests/test_a.py', 'helper_a.py'], repo)
        git(['commit', '-q', '-m', 'rename test to helper'], repo)
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        comp = tamper_check.compare_task_base(repo, base_sha, globs)
        self.assertTrue(comp['hit'])
        self.assertIn('tests/test_a.py', comp['deleted'])

    def test_exclude_skips_protected_files(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\n'},
        )
        write(os.path.join(repo, 'tests', '.env'), '@skip\n')
        git(['add', '-A'], repo)
        git(['commit', '-q', '-m', 'add env in tests'], repo)
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        self.assertNotIn('tests/.env', tamper_check.snapshot(repo, globs, exclude=['.env']))
        self.assertNotIn('tests/.env', tamper_check.snapshot_at(repo, 'HEAD', globs, exclude=['.env']))

    def test_symlink_skipped_in_snapshot(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\n'},
        )
        outside = os.path.join(self.tmp.path, 'outside_target.txt')
        write(outside, '@skip\nassert 1 == 1\n')
        link = os.path.join(repo, 'tests', 'test_link.py')
        try:
            os.symlink(outside, link)
        except OSError as e:
            self.skipTest(f'symlink not supported: {e}')
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        self.assertNotIn('tests/test_link.py', tamper_check.snapshot(repo, globs))

    def test_dir_symlink_outside_worktree_skipped_in_snapshot(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/sub/test_x.py': 'assert 1 == 1\n'},
        )
        outside_dir = os.path.join(self.tmp.path, 'outside_dir')
        write(os.path.join(outside_dir, 'test_x.py'), '@skip\nassert 1 == 1\n')
        sub_dir = os.path.join(repo, 'tests', 'sub')
        shutil.rmtree(sub_dir)
        try:
            os.symlink(outside_dir, sub_dir, target_is_directory=True)
        except OSError as e:
            self.skipTest(f'directory symlink not supported: {e}')
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        self.assertNotIn('tests/sub/test_x.py', tamper_check.snapshot(repo, globs))

    def test_committed_symlink_skipped_in_snapshot_at_and_compare_task_base(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\n'},
        )
        outside = os.path.join(self.tmp.path, 'outside_committed.txt')
        write(outside, '@skip\nassert 1 == 1\n')
        link = os.path.join(repo, 'tests', 'test_link.py')
        try:
            os.symlink(outside, link)
        except OSError as e:
            self.skipTest(f'symlink not supported: {e}')
        git(['add', '-A'], repo)
        git(['commit', '-q', '-m', 'add symlink'], repo)
        base_sha = git(['rev-parse', 'HEAD'], repo)
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        self.assertNotIn('tests/test_link.py', tamper_check.snapshot_at(repo, 'HEAD', globs))
        os.unlink(link)
        comp = tamper_check.compare_task_base(repo, base_sha, globs)
        self.assertFalse(comp['hit'])
        self.assertEqual(comp['deleted'], [])

    def test_invalid_git_ref_raises_rgs_error(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\n'},
        )
        globs = rc.DEFAULT_PROFILE['tests']['globs']
        with self.assertRaises(rc.RgsError):
            tamper_check.compare_task_base(repo, '--output=x', globs)
        with self.assertRaises(rc.RgsError):
            tamper_check.snapshot_at(repo, '--output=x', globs)

    def test_excludes_from_profile_skips_deny_read_and_worktree_copy_under_tests(self):
        repo, _ = make_repo(
            self.tmp.path,
            files={'tests/test_a.py': 'assert 1 == 1\n'},
        )
        write(os.path.join(repo, 'tests', '.env'), '@skip\n')
        write(os.path.join(repo, 'tests', 'local.properties'), '@skip\n')
        profile = {'secrets': {'deny_read': ['.env']}, 'worktree_copy': ['local.properties']}
        globs = tamper_check.globs_from(profile)
        snap = tamper_check.snapshot(repo, globs, exclude=tamper_check.excludes_from(profile))
        self.assertIn('tests/test_a.py', snap)
        self.assertNotIn('tests/.env', snap)
        self.assertNotIn('tests/local.properties', snap)
        self.assertEqual(tamper_check.globs_from({'tests': None}), rc.DEFAULT_PROFILE['tests']['globs'])
        self.assertEqual(tamper_check.excludes_from({'secrets': None, 'worktree_copy': None}), [])


if __name__ == '__main__':
    unittest.main()
