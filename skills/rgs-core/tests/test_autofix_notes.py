"""Unit tests for autofix_notes.py."""
import os
import unittest

from helpers import TempDir, write

import autofix_notes


class AutofixNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_excerpt_traceback_unittest_and_pytest_errors(self):
        tb_lines = [f'setup {i}' for i in range(10)] + [
            'Traceback (most recent call last):',
            '  File "calc.py", line 2, in add',
            '    return a / b',
            'ZeroDivisionError: division by zero',
        ] + [f'after {i}' for i in range(25)]
        exc, trunc = autofix_notes.excerpt('\n'.join(tb_lines), 6000)
        self.assertFalse(trunc)
        self.assertNotIn('setup 0', exc)
        self.assertIn('setup 7', exc)
        self.assertIn('Traceback (most recent call last):', exc)
        self.assertIn('ZeroDivisionError: division by zero', exc)
        self.assertIn('after 14', exc)
        self.assertNotIn('after 16', exc)

        # Two distant unittest errors stay separated by '...'; close ones merge.
        ut_lines = (
            ['FAIL: test_one (test_calc.TestCalc)', 'AssertionError: 1 != 2']
            + [f'mid {i}' for i in range(30)]
            + ['ERROR: test_two (test_calc.TestCalc)', 'ValueError: bad']
        )
        exc_ut, _ = autofix_notes.excerpt('\n'.join(ut_lines), 6000)
        self.assertIn('\n...\n', exc_ut)
        self.assertIn('FAIL: test_one', exc_ut)
        self.assertIn('ERROR: test_two', exc_ut)

        close_lines = ['FAILED tests/test_a.py::test_x', 'E   assert 1 == 2']
        exc_close, _ = autofix_notes.excerpt('\n'.join(close_lines), 6000)
        self.assertNotIn('\n...\n', exc_close)
        self.assertIn('FAILED tests/test_a.py::test_x', exc_close)
        self.assertIn('E   assert 1 == 2', exc_close)

    def test_excerpt_no_error_line_takes_last_60_and_ignores_false_positives(self):
        lines = [f'line {i}: error_count = 0, no_error = True' for i in range(1, 101)]
        exc, trunc = autofix_notes.excerpt('\n'.join(lines), 10000)
        self.assertFalse(trunc)
        out_lines = exc.splitlines()
        self.assertEqual(len(out_lines), 60)
        self.assertTrue(out_lines[0].startswith('line 41:'))
        self.assertTrue(out_lines[-1].startswith('line 100:'))

    def test_excerpt_truncation_at_limit(self):
        lines = ['AssertionError: boom'] + [f'detail line {i} ' + ('x' * 30) for i in range(12)]
        text, trunc = autofix_notes.excerpt('\n'.join(lines), 150)
        self.assertTrue(trunc)
        self.assertLessEqual(len(text), 150)
        self.assertIn('（以下省略', text)
        self.assertIn('字元）', text)

        # Multiple segments: short one preserved, long one truncated.
        multi = (
            ['FAIL: test_short (T)']
            + [f'pad {i}' for i in range(30)]
            + ['ERROR: test_long (T)']
            + [f'long detail {i} ' + ('y' * 40) for i in range(15)]
        )
        text_m, trunc_m = autofix_notes.excerpt('\n'.join(multi), 500)
        self.assertTrue(trunc_m)
        self.assertLessEqual(len(text_m), 500)
        self.assertIn('FAIL: test_short (T)', text_m)
        self.assertIn('ERROR: test_long (T)', text_m)
        self.assertIn('（以下省略', text_m)
        self.assertIn('字元）', text_m)

    def test_fingerprint_normalization_and_test_names(self):
        log1 = os.path.join(self.tmp.path, 'run1.log')
        log2 = os.path.join(self.tmp.path, 'run2.log')
        write(log1, (
            'FAIL: test_add (test_calc.TestCalc)\n'
            'Traceback (most recent call last):\n'
            '  File "C:\\Users\\alice\\tmpabc123\\calc.py", line 12, in add\n'
            '    calc.py:12: (calc.py:12) obj at 0x00007FF1234 in rgs_work_111\n'
            'AssertionError: -1 != 3\n'
            'Ran 1 test in 0.015s\n'
        ))
        write(log2, (
            'FAIL: test_add (test_calc.TestCalc)\n'
            'Traceback (most recent call last):\n'
            '  File "/home/bob/rgs_test_xyz/calc.py", line 99, in   add\n'
            '    calc.py:99: (calc.py:99) obj at 0xdeadbeef in tmpzzz999\n'
            'AssertionError: -1 != 3\n'
            'Ran 1 test in 230 ms\n'
        ))
        r1 = {'command': 'python -m unittest', 'exit': 1, 'log': log1}
        r2 = {'command': 'python -m unittest', 'exit': 1, 'log': log2}
        fp1 = autofix_notes.fingerprint([r1])
        fp2 = autofix_notes.fingerprint([r2])
        self.assertEqual(len(fp1), 16)
        self.assertEqual(fp1, fp2)

        # Passing commands are ignored.
        r_pass = {'command': 'echo ok', 'exit': 0, 'output': 'ok'}
        self.assertEqual(autofix_notes.fingerprint([r_pass, r1]), fp1)

        # Different failed test name produces a different fingerprint.
        log3 = os.path.join(self.tmp.path, 'run3.log')
        write(log3, (
            'FAIL: test_sub (test_calc.TestCalc)\n'
            'AssertionError: -1 != 3\n'
        ))
        r3 = {'command': 'python -m unittest', 'exit': 1, 'log': log3}
        self.assertNotEqual(fp1, autofix_notes.fingerprint([r3]))

    def test_build_notes_includes_command_excerpt_formatting_and_limit(self):
        log1 = os.path.join(self.tmp.path, 'cmd1.log')
        write(log1, '$ python -m unittest\nFAIL: test_add (test_calc.TestCalc)\nAssertionError: -1 != 3\n')
        results = [
            {'command': 'echo ok', 'exit': 0, 'output': 'ok'},
            {'command': 'python -m unittest', 'exit': 1, 'log': log1},
        ]
        notes = autofix_notes.build_notes(2, results, {'calc.py': ['missing final newline']})
        self.assertIn('# 自動修正第 2 輪', notes)
        self.assertIn('不要刪除或放寬測試', notes)
        self.assertIn('python -m unittest', notes)
        self.assertIn('exit 1', notes)
        self.assertIn('AssertionError: -1 != 3', notes)
        self.assertIn('calc.py', notes)
        self.assertIn('missing final newline', notes)

        capped = autofix_notes.build_notes(1, results, {'calc.py': ['missing final newline']}, limit=220)
        self.assertLessEqual(len(capped), 220)

    def _many_segments(self, n):
        lines = []
        for i in range(n):
            lines.append(f'Error: case {i}')
            lines.extend(f'noise {i}-{j} ' + ('z' * 10) for j in range(20))
        return '\n'.join(lines)

    def test_excerpt_many_segments_keeps_error_lines_and_reports_dropped(self):
        text, trunc = autofix_notes.excerpt(self._many_segments(100), 6000)
        self.assertTrue(trunc)
        self.assertLessEqual(len(text), 6000)
        parts = text.split('\n...\n')
        self.assertGreater(len(parts), 1)
        for idx, part in enumerate(parts):
            self.assertIn(f'Error: case {idx}', part)
        dropped = 100 - len(parts)
        self.assertGreater(dropped, 0)
        self.assertIn('（以下省略', text)
        self.assertTrue(text.endswith(f'（以下省略 {dropped} 段錯誤輸出）'))

    def test_excerpt_15_segments_limit_300_keeps_first_error_line(self):
        text, trunc = autofix_notes.excerpt(self._many_segments(15), 300)
        self.assertTrue(trunc)
        self.assertLessEqual(len(text), 300)
        self.assertIn('Error: case 0', text)

    def test_excerpt_tiny_limit_20_not_only_separators(self):
        text, trunc = autofix_notes.excerpt(self._many_segments(15), 20)
        self.assertTrue(trunc)
        self.assertLessEqual(len(text), 20)
        self.assertTrue(text.strip('.\n'))

    def test_excerpt_limit_smaller_than_tail_marker_keeps_error_prefix(self):
        text, trunc = autofix_notes.excerpt(self._many_segments(15), 10)
        self.assertTrue(trunc)
        self.assertLessEqual(len(text), 10)
        self.assertTrue(text)
        self.assertTrue('Error: case 0'.startswith(text))
        self.assertNotIn('以下省略', text)


if __name__ == '__main__':
    unittest.main()
