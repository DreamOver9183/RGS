import os
import unittest
from unittest import mock

from helpers import TempDir, git, make_repo, run_script, write

import impact_index
import rgs_common as rc


class ImpactIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        os.makedirs(self.tmp.path, exist_ok=True)
        self.repo, _ = make_repo(
            self.tmp.path,
            files={
                'lib.py': (
                    'def compute(a, b):\n'
                    '    return a + b\n'
                    '\n\n'
                    'class Helper:\n'
                    '    pass\n'
                ),
                'app.py': (
                    'from lib import Helper, compute\n'
                    '\n'
                    'def run():\n'
                    '    h = Helper()\n'
                    '    return compute(1, 2), h\n'
                ),
                'CLAUDE.md': '# KB\n',
            },
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_rename_marks_old_removed_new_added_and_lists_external_usage(self):
        write(
            os.path.join(self.repo, 'lib.py'),
            'def calculate(a, b):\n    return a + b\n\n\nclass Helper:\n    pass\n',
        )
        index = impact_index.build(self.repo, 'HEAD')
        by_sym = {s['symbol']: s for s in index['symbols']}
        self.assertEqual(by_sym['compute']['kind'], 'removed')
        self.assertEqual(by_sym['compute']['files'], ['lib.py'])
        self.assertEqual(by_sym['calculate']['kind'], 'added')
        self.assertEqual(by_sym['calculate']['files'], ['lib.py'])
        self.assertNotIn('Helper', by_sym)
        self.assertEqual(index['external_callers'], 1)
        self.assertEqual(by_sym['compute']['external'], 2)
        self.assertTrue(any(u.startswith('app.py:5: return compute(1, 2)') for u in by_sym['compute']['usages']))

        md = impact_index.render(index)
        self.assertIn('這份索引由 `git grep` 產生，只是審查的起點', md)
        self.assertIn('### compute（刪除；定義在 `lib.py`）', md)
        self.assertIn('### calculate（新增；定義在 `lib.py`）', md)
        self.assertIn('- [外部] `app.py:5: return compute(1, 2), h`', md)

    def test_signature_change_marks_changed_and_respects_changed_file_external_flag(self):
        write(
            os.path.join(self.repo, 'lib.py'),
            'def compute(a, b, c=0):\n    return a + b + c\n\n\nclass Helper:\n    pass\n',
        )
        index = impact_index.build(self.repo, 'HEAD')
        entry = index['symbols'][0]
        self.assertEqual((entry['symbol'], entry['kind']), ('compute', 'changed'))
        self.assertEqual(entry['external'], 2)
        self.assertEqual(index['external_callers'], 1)

        # Updating app.py in the same change makes its usages internal (not [外部]).
        write(
            os.path.join(self.repo, 'app.py'),
            'from lib import Helper, compute\n\ndef run():\n    h = Helper()\n    return compute(1, 2, 3), h\n',
        )
        index2 = impact_index.build(self.repo, 'HEAD')
        entry2 = index2['symbols'][0]
        self.assertEqual(entry2['external'], 0)
        self.assertEqual(index2['external_callers'], 0)
        md2 = impact_index.render(index2)
        self.assertNotIn('[外部]', md2)
        self.assertIn('- `app.py:5: return compute(1, 2, 3), h`', md2)

    def test_delete_and_pure_move_across_lines_or_files(self):
        # Step 1: pure move within lib.py (Helper moves to top) while compute is deleted.
        write(
            os.path.join(self.repo, 'lib.py'),
            '# moved Helper within lib.py\nclass Helper:\n    pass\n',
        )
        index_same = impact_index.build(self.repo, 'HEAD')
        syms_same = {s['symbol']: s['kind'] for s in index_same['symbols']}
        self.assertEqual(syms_same, {'compute': 'removed'})

        # Step 2: cross-file pure move of Helper from lib.py into moved.py.
        write(
            os.path.join(self.repo, 'moved.py'),
            'class Helper:\n    pass\n',
        )
        write(
            os.path.join(self.repo, 'lib.py'),
            '# compute removed, Helper moved to moved.py\n',
        )
        index_cross = impact_index.build(self.repo, 'HEAD')
        syms_cross = {s['symbol']: s['kind'] for s in index_cross['symbols']}
        self.assertEqual(syms_cross, {'compute': 'removed'})

    def test_excludes_deny_read_worktree_copy_and_review_exclude(self):
        write(os.path.join(self.repo, '.env'), 'SECRET_CALL=compute(1, 2)\n')
        write(os.path.join(self.repo, 'local.properties'), 'note=compute(1, 2)\n')
        write(os.path.join(self.repo, 'docs', 'origins', 'draft.py'), 'compute(1, 2)\n')
        write(os.path.join(self.repo, 'docs', 'origins', 'ignored_def.py'), 'def origin_only():\n    pass\n')
        write(os.path.join(self.repo, 'lib.py'), 'def compute(a, b, c):\n    return a + b + c\n')
        profile = rc.deep_merge(
            rc.DEFAULT_PROFILE,
            {'worktree_copy': ['local.properties'], 'review': {'exclude': ['docs/origins/**']}},
        )
        exclude = impact_index.exclude_from(profile)
        index = impact_index.build(self.repo, 'HEAD', exclude=exclude, profile=profile)
        syms = {s['symbol']: s for s in index['symbols']}
        self.assertNotIn('origin_only', syms)
        usage_files = [u.split(':', 1)[0] for u in syms['compute']['usages']]
        self.assertEqual(set(usage_files), {'app.py'})

    def test_untracked_file_definitions_added(self):
        write(os.path.join(self.repo, 'extra.py'), 'def brand_new(x):\n    return x\n')
        write(os.path.join(self.repo, 'app.py'), 'from extra import brand_new\nbrand_new(1)\n')
        index = impact_index.build(self.repo, 'HEAD')
        syms = {s['symbol']: s for s in index['symbols']}
        self.assertIn('brand_new', syms)
        self.assertEqual(syms['brand_new']['kind'], 'added')
        self.assertEqual(syms['brand_new']['files'], ['extra.py'])
        self.assertTrue(any(u.startswith('app.py:2: brand_new(1)') for u in syms['brand_new']['usages']))

    def test_symlink_file_and_dir_outside_repo_skipped(self):
        outside_file = os.path.join(self.tmp.path, 'outside.py')
        write(outside_file, 'def leaked_file_sym():\n    pass\n')
        outside_dir = os.path.join(self.tmp.path, 'outside_dir')
        write(os.path.join(outside_dir, 'mod.py'), 'def leaked_dir_sym():\n    pass\n')
        try:
            os.symlink(outside_file, os.path.join(self.repo, 'linked.py'))
            os.symlink(outside_dir, os.path.join(self.repo, 'linked_dir'), target_is_directory=True)
        except OSError as e:
            self.skipTest(f'symlinks not supported: {e}')
        index = impact_index.build(self.repo, 'HEAD')
        syms = {s['symbol']: s for s in index['symbols']}
        self.assertNotIn('leaked_file_sym', syms)
        self.assertNotIn('leaked_dir_sym', syms)

    def test_untracked_realpath_outside_repo_skipped(self):
        write(os.path.join(self.repo, 'escaped.py'), 'def escaped_sym():\n    pass\nescaped_sym()\n')
        write(os.path.join(self.repo, 'app.py'), 'escaped_sym()\n')
        outside_target = os.path.join(self.tmp.path, 'outside', 'escaped.py')
        real_realpath = os.path.realpath

        def fake_realpath(path):
            if os.path.basename(path) == 'escaped.py':
                return outside_target
            return real_realpath(path)

        with mock.patch.object(impact_index.os.path, 'realpath', side_effect=fake_realpath):
            index = impact_index.build(self.repo, 'HEAD')
            found_usages = impact_index.usages(self.repo, 'escaped_sym')
        syms = {s['symbol']: s for s in index['symbols']}
        self.assertNotIn('escaped_sym', syms)
        self.assertFalse(any(u.startswith('escaped.py:') for u in found_usages))
        self.assertIn('app.py:1: escaped_sym()', found_usages)

    def test_short_dunder_and_false_def_names_ignored_and_multilang(self):
        write(
            os.path.join(self.repo, 'poly.py'),
            '\n'.join([
                'def ab():',
                '    pass',
                'def __init__(self):',
                '    pass',
                'def xyz(x):',
                '    return undefined(x)',
                'const arrowFn = (a) => a',
                'fun kotlinFn(x: Int) {}',
                'func (s *Srv) goMethod() {}',
                'public record JavaRec(int x) {}',
            ]) + '\n',
        )
        defs = impact_index.changed_definitions(self.repo, 'HEAD')
        names = {d['symbol'] for d in defs}
        self.assertNotIn('ab', names)
        self.assertNotIn('__init__', names)
        self.assertNotIn('undefined', names)
        for expected in ('xyz', 'arrowFn', 'kotlinFn', 'goMethod', 'JavaRec'):
            self.assertIn(expected, names)

    def test_limits_symbols_per_symbol_and_bytes(self):
        # 1) > 30 symbols: 1 removed, 1 changed, 31 added -> total 33, 3 omitted, removed/changed first.
        many_defs = ['def compute(a, b, c):', '    return a + b + c']
        for i in range(31):
            many_defs.append(f'def added_fn_{i:02d}(x):')
            many_defs.append('    return x')
        write(os.path.join(self.repo, 'lib.py'), '\n'.join(many_defs) + '\n')
        # Add 24 usages of Helper? Wait: Helper was removed -> 24 usages of Helper in caller.py.
        caller_lines = ['from lib import Helper'] + [f'h_{i} = Helper()' for i in range(24)]
        write(os.path.join(self.repo, 'caller.py'), '\n'.join(caller_lines) + '\n')

        index = impact_index.build(self.repo, 'HEAD')
        self.assertEqual(len(index['symbols']), 30)
        self.assertEqual(index['omitted_symbols'], 3)
        self.assertEqual(index['symbols'][0]['symbol'], 'Helper')
        self.assertEqual(index['symbols'][0]['kind'], 'removed')
        self.assertEqual(index['symbols'][1]['symbol'], 'compute')
        self.assertEqual(index['symbols'][1]['kind'], 'changed')

        helper_entry = index['symbols'][0]
        # 25 lines in caller.py + 2 lines in app.py = 27 usages total, 20 shown.
        self.assertEqual(helper_entry['usages_total'], 27)
        self.assertEqual(len(helper_entry['usages']), 20)

        # Render with large bytes limit to verify symbol & per_symbol truncation notices.
        full_md = impact_index.render({**index, 'limits': {'bytes': 100000}})
        self.assertIn('另有 7 處未列出', full_md)
        self.assertIn('另有 3 個符號未列出', full_md)

        # 2) > 6 KB default byte limit: add long lines in usages for added_fn_00..24 so 6144 bytes is exceeded.
        long_pad = 'x' * 120
        use_lines = [f'added_fn_{i:02d}({j})  # {long_pad}' for i in range(25) for j in range(3)]
        write(os.path.join(self.repo, 'uses.py'), '\n'.join(use_lines) + '\n')

        big_index = impact_index.build(self.repo, 'HEAD')
        rendered = impact_index.render(big_index)
        self.assertLessEqual(len(rendered.encode('utf-8')), impact_index.LIMITS['bytes'])
        self.assertIn('（索引超過 6 KB，以下省略）', rendered)

    def test_secret_snippet_redacted_and_cli_json_and_markdown(self):
        part1, part2 = 'AIza', 'Q' * 35
        fake_key = part1 + part2
        write(
            os.path.join(self.repo, 'lib.py'),
            'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n',
        )
        write(
            os.path.join(self.repo, 'app.py'),
            f'from lib import compute\n\ndef run():\n    return compute(1, 2)  # {fake_key}\n',
        )
        index = impact_index.build(self.repo, 'HEAD')
        usages = index['symbols'][0]['usages']
        self.assertIn('app.py:4: <redacted: possible secret>', usages)
        self.assertNotIn(fake_key, str(index))
        md = impact_index.render(index)
        self.assertNotIn(fake_key, md)
        self.assertIn('<redacted: possible secret>', md)

        code, data, out = run_script('impact_index.py', ['--base', 'HEAD', '--json'], self.repo)
        self.assertEqual(code, 0, out)
        self.assertEqual(data['symbols'][0]['symbol'], 'compute')
        self.assertNotIn(fake_key, out)
        self.assertIn('<redacted: possible secret>', out)

        code_md, data_md, out_md = run_script('impact_index.py', ['--base', 'HEAD'], self.repo)
        self.assertEqual(code_md, 0, out_md)
        self.assertIsNone(data_md)
        self.assertIn('### compute（簽名變更；定義在 `lib.py`）', out_md)
        self.assertNotIn(fake_key, out_md)

    def test_commit_range_with_explicit_head_ref(self):
        base = git(['rev-parse', 'HEAD'], self.repo)
        write(
            os.path.join(self.repo, 'lib.py'),
            'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n',
        )
        git(['add', 'lib.py'], self.repo)
        git(['commit', '-q', '-m', 'change signature'], self.repo)
        head = git(['rev-parse', 'HEAD'], self.repo)
        index = impact_index.build(self.repo, base, head=head)
        self.assertEqual(index['head'], head)
        self.assertEqual(index['symbols'][0]['symbol'], 'compute')
        self.assertEqual(index['symbols'][0]['external'], 2)
        self.assertTrue(any(u.startswith('app.py:5: ') for u in index['symbols'][0]['usages']))

    def test_same_name_definition_in_other_file_is_not_skipped(self):
        write(os.path.join(self.repo, 'sub.py'), 'class Sub:\n    def compute(self, a, b):\n        return a + b\n')
        git(['add', 'sub.py'], self.repo)
        git(['commit', '-q', '-m', 'add sub'], self.repo)

        write(
            os.path.join(self.repo, 'lib.py'),
            'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n',
        )
        index = impact_index.build(self.repo, 'HEAD')
        entry = index['symbols'][0]
        self.assertEqual((entry['symbol'], entry['kind']), ('compute', 'changed'))
        self.assertTrue(any(u.startswith('sub.py:2: def compute(self, a, b):') for u in entry['usages']))
        self.assertFalse(any(u.startswith('lib.py:1:') for u in entry['usages']))
        self.assertEqual(entry['external'], 3)

        all_def_skipped = impact_index.usages(self.repo, 'compute')
        self.assertFalse(any(u.startswith('lib.py:1:') for u in all_def_skipped))
        self.assertFalse(any(u.startswith('sub.py:2:') for u in all_def_skipped))

    def test_diff_mnemonic_prefix_and_noprefix_config(self):
        write(os.path.join(self.repo, 'docs', 'origins', 'ignored.py'), 'def skipped_fn():\n    pass\n')
        git(['add', 'docs/origins/ignored.py'], self.repo)
        git(['commit', '-q', '-m', 'add ignored'], self.repo)

        write(os.path.join(self.repo, 'lib.py'), 'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n')
        write(os.path.join(self.repo, 'docs', 'origins', 'ignored.py'), 'def skipped_fn(x):\n    return x\n')
        exclude = ['docs/origins/**']

        git(['config', 'diff.mnemonicPrefix', 'true'], self.repo)
        idx1 = impact_index.build(self.repo, 'HEAD', exclude=exclude)
        syms1 = {s['symbol']: s for s in idx1['symbols']}
        self.assertEqual(syms1['compute']['files'], ['lib.py'])
        self.assertNotIn('skipped_fn', syms1)

        git(['config', 'diff.mnemonicPrefix', 'false'], self.repo)
        git(['config', 'diff.noprefix', 'true'], self.repo)
        idx2 = impact_index.build(self.repo, 'HEAD', exclude=exclude)
        syms2 = {s['symbol']: s for s in idx2['symbols']}
        self.assertEqual(syms2['compute']['files'], ['lib.py'])
        self.assertNotIn('skipped_fn', syms2)

    def test_diff_paths_with_spaces_and_chinese_characters(self):
        space_rel = 'my dir/lib.py'
        zh_rel = '模組/lib.py'
        write(os.path.join(self.repo, space_rel), 'def space_fn(a):\n    return a\n')
        write(os.path.join(self.repo, zh_rel), 'def zh_fn(a):\n    return a\n')
        write(os.path.join(self.repo, 'app.py'), 'space_fn(1)\nzh_fn(2)\n')
        git(['add', space_rel, zh_rel, 'app.py'], self.repo)
        git(['commit', '-q', '-m', 'spaces and zh'], self.repo)

        write(os.path.join(self.repo, space_rel), 'def space_fn(a, b):\n    return a + b\n')
        write(os.path.join(self.repo, zh_rel), 'def zh_fn(a, b):\n    return a + b\n')

        idx = impact_index.build(self.repo, 'HEAD')
        syms = {s['symbol']: s for s in idx['symbols']}
        self.assertEqual(syms['space_fn']['files'], [space_rel])
        self.assertEqual(syms['zh_fn']['files'], [zh_rel])
        self.assertEqual(syms['zh_fn']['usages'], ['app.py:2: zh_fn(2)'])

        idx_excl = impact_index.build(self.repo, 'HEAD', exclude=['my dir/**'])
        self.assertNotIn('space_fn', {s['symbol'] for s in idx_excl['symbols']})

    def test_two_phase_move_cancellation_across_files(self):
        # Case 1: a.py deletes parse, b.py moves parse within b.py -> removed in a.py only.
        write(os.path.join(self.repo, 'a.py'), 'def parse(x):\n    return x\n')
        write(os.path.join(self.repo, 'b.py'), 'X = 1\n\n\ndef parse(x):\n    return x + 1\n')
        git(['add', 'a.py', 'b.py'], self.repo)
        git(['commit', '-q', '-m', 'add a and b'], self.repo)

        write(os.path.join(self.repo, 'a.py'), '# deleted parse\n')
        write(os.path.join(self.repo, 'b.py'), 'def parse(x):\n    return x + 1\n\n\nX = 1\n')
        idx1 = impact_index.build(self.repo, 'HEAD')
        syms1 = {s['symbol']: s for s in idx1['symbols']}
        self.assertEqual(syms1['parse']['kind'], 'removed')
        self.assertEqual(syms1['parse']['files'], ['a.py'])

        # Case 2: a.py changes parse signature, z.py moves parse within z.py -> changed in a.py, z.py listed in usages.
        write(os.path.join(self.repo, 'b.py'), 'X = 1\n')
        write(os.path.join(self.repo, 'a.py'), 'def parse(x):\n    return x\n')
        write(os.path.join(self.repo, 'z.py'), 'Z = 1\n\n\ndef parse(x):\n    return x + 2\n')
        git(['add', 'a.py', 'b.py', 'z.py'], self.repo)
        git(['commit', '-q', '-m', 'reset for case 2'], self.repo)

        write(os.path.join(self.repo, 'a.py'), 'def parse(x, y):\n    return x + y\n')
        write(os.path.join(self.repo, 'z.py'), 'def parse(x):\n    return x + 2\n\n\nZ = 1\n')
        idx2 = impact_index.build(self.repo, 'HEAD')
        syms2 = {s['symbol']: s for s in idx2['symbols']}
        self.assertEqual(syms2['parse']['kind'], 'changed')
        self.assertEqual(syms2['parse']['files'], ['a.py'])
        self.assertTrue(any(u.startswith('z.py:1: def parse(x):') for u in syms2['parse']['usages']))

    def test_in_place_signature_change_not_cancelled_across_files(self):
        # Case 1: a.py changes compute(a, b) -> compute(a, b, c) while b.py adds compute(a, b).
        write(os.path.join(self.repo, 'a.py'), 'def compute(a, b):\n    return a + b\n')
        git(['add', 'a.py'], self.repo)
        git(['commit', '-q', '-m', 'add a.py'], self.repo)

        write(os.path.join(self.repo, 'a.py'), 'def compute(a, b, c):\n    return a + b + c\n')
        write(os.path.join(self.repo, 'b.py'), 'def compute(a, b):\n    return a + b\n')
        idx1 = impact_index.build(self.repo, 'HEAD')
        syms1 = {s['symbol']: s for s in idx1['symbols']}
        self.assertEqual(syms1['compute']['kind'], 'changed')
        self.assertIn('a.py', syms1['compute']['files'])

        # Case 2 (symmetric): a.py changes compute signature while b.py deletes compute(a, b, c).
        write(os.path.join(self.repo, 'a.py'), 'def compute(a, b):\n    return a + b\n')
        write(os.path.join(self.repo, 'b.py'), 'def compute(a, b, c):\n    return a + b + c\n')
        git(['add', 'a.py', 'b.py'], self.repo)
        git(['commit', '-q', '-m', 'add a.py and b.py'], self.repo)

        write(os.path.join(self.repo, 'a.py'), 'def compute(a, b, c):\n    return a + b + c\n')
        write(os.path.join(self.repo, 'b.py'), '# deleted compute\n')
        idx2 = impact_index.build(self.repo, 'HEAD')
        syms2 = {s['symbol']: s for s in idx2['symbols']}
        self.assertEqual(syms2['compute']['kind'], 'changed')
        self.assertIn('a.py', syms2['compute']['files'])

    def test_sanitize_error_paths_url_creds_and_secrets(self):
        dbl_repo = self.repo.replace('\\', '\\\\')
        err_paths = RuntimeError(f'failed at {dbl_repo} and https://user:tok@host/x')
        sanitized = impact_index.sanitize_error(err_paths, [(self.repo, '<repo>')])
        self.assertNotIn(dbl_repo, sanitized)
        self.assertNotIn(self.repo, sanitized)
        self.assertNotIn('user:tok', sanitized)
        self.assertIn('<repo>', sanitized)
        self.assertIn('https://<redacted>@host/x', sanitized)

        at_pw = impact_index.sanitize_error(RuntimeError('https://user:p@ss@host/x'), [])
        self.assertEqual(at_pw, 'https://<redacted>@host/x')
        self.assertNotIn('p@ss', at_pw)

        part1, part2 = 'AIza', 'Q' * 35
        fake_key = part1 + part2
        sanitized_sec = impact_index.sanitize_error(RuntimeError(f'leak {fake_key} here'), [])
        self.assertEqual(sanitized_sec, '<redacted: possible secret in error>')
        self.assertNotIn(fake_key, sanitized_sec)

    def test_form_feed_in_diff_and_line_separator_in_render(self):
        write(
            os.path.join(self.repo, 'lib.py'),
            'def compute(a, b):\n    return a + b\n\n\nclass Helper:\n    pass\nx = "a\x0cb"\ndef after_ff(z):\n    return z\n',
        )
        idx = impact_index.build(self.repo, 'HEAD')
        syms = {s['symbol']: s for s in idx['symbols']}
        self.assertIn('after_ff', syms)
        self.assertEqual(syms['after_ff']['kind'], 'added')

        pad = 'a\u2028' * 80
        write(os.path.join(self.repo, 'app.py'), '\n'.join(f'after_ff({i})  # {pad}' for i in range(10)) + '\n')
        idx_ls = impact_index.build(self.repo, 'HEAD', limits={'bytes': 1000})
        rendered = impact_index.render(idx_ls)
        self.assertLessEqual(len(rendered.encode('utf-8')), 1000)
        self.assertIn('\u2028', rendered)
        self.assertIn('（索引超過 6 KB，以下省略）', rendered)
        usage_lines = [ln for ln in rendered.split('\n') if ln.startswith('- `') or ln.startswith('- [外部] `')]
        self.assertTrue(1 <= len(usage_lines) <= 2, usage_lines)
        for ln in usage_lines:
            self.assertEqual(ln.count('`') % 2, 0, ln)

    def test_parse_diff_path(self):
        self.assertEqual(impact_index._parse_diff_path('"a/x\\"y.py"\t'), 'x"y.py')
        self.assertEqual(impact_index._parse_diff_path('"a/\\344\\270\\255\\346\\226\\207.py"'), '中文.py')
        self.assertEqual(impact_index._parse_diff_path('"b/a\\\\b.py"'), 'a\\b.py')
        self.assertIsNone(impact_index._parse_diff_path('/dev/null'))
        self.assertEqual(impact_index._parse_diff_path('"a/\\a\\b\\f\\r\\v.py"'), '\a\b\f\r\v.py')
        self.assertEqual(impact_index._parse_diff_path('"a/\\400.py"'), '\\400.py')

    def test_git_grep_column_config(self):
        git(['config', 'grep.column', 'true'], self.repo)
        write(os.path.join(self.repo, 'lib.py'), 'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n')
        idx = impact_index.build(self.repo, 'HEAD')
        self.assertIn('app.py:5: return compute(1, 2), h', idx['symbols'][0]['usages'])

    def test_git_grep_colon_filename(self):
        colon_name = 'v1:2:x.py'
        if os.name == 'nt':
            self.skipTest('Windows filenames do not support colons')
        try:
            write(os.path.join(self.repo, colon_name), 'compute(1, 2)\n')
        except OSError as e:
            self.skipTest(f'filesystem does not allow colons in filenames: {e}')
        write(os.path.join(self.repo, 'lib.py'), 'def compute(a, b, c):\n    return a + b + c\n\n\nclass Helper:\n    pass\n')
        found = impact_index.usages(self.repo, 'compute')
        self.assertIn(f'{colon_name}:1: compute(1, 2)', found)
        idx = impact_index.build(self.repo, 'HEAD')
        entry = idx['symbols'][0]
        self.assertEqual(len(entry['usage_paths']), len(entry['usages']))
        self.assertIn(colon_name, entry['usage_paths'])
        self.assertEqual(entry['external'], 2)
        rendered = impact_index.render(idx)
        self.assertIn(f'- `{colon_name}:1: compute(1, 2)`', rendered)


if __name__ == '__main__':
    unittest.main()
