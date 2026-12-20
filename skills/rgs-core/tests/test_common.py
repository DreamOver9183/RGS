import json
import os
import re
import shutil
import subprocess
import time
import unittest
from unittest import mock

from helpers import FAKE_AGY, TempDir, calls, git, make_repo, write

import rgs_common as rc


def pid_exists(pid):
    if os.name == 'nt':
        res = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'],
                             capture_output=True, text=True, stdin=subprocess.DEVNULL)
        for line in res.stdout.splitlines():
            if any(part == str(pid) for part in line.strip().split()):
                return True
        return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True


def kill_pid(pid):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                       capture_output=True, stdin=subprocess.DEVNULL)
    else:
        import signal
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


class CheckAgyArgsTest(unittest.TestCase):
    def test_forbidden_always_rejected_for_both_roles(self):
        for flag in rc.FORBIDDEN_ALWAYS:
            for role in ('implementer', 'reviewer'):
                with self.assertRaises(rc.RgsError) as ctx:
                    rc.check_agy_args([flag], role, 'gemini-4-hydrogen-high')
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(flag, str(ctx.exception))

    def test_forbidden_always_with_equals(self):
        for role in ('implementer', 'reviewer'):
            with self.assertRaises(rc.RgsError) as ctx:
                rc.check_agy_args(['--sandbox=true'], role, 'gemini-4-hydrogen-high')
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn('--sandbox', str(ctx.exception))

    def test_forbidden_for_reviewer(self):
        for flag in rc.FORBIDDEN_FOR_REVIEWER:
            with self.assertRaises(rc.RgsError) as ctx:
                rc.check_agy_args([flag], 'reviewer', 'gemini-4-hydrogen-high')
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn(flag, str(ctx.exception))

    def test_implementer_allowed_and_forbidden_flags(self):
        # Allowed for implementer
        rc.check_agy_args(['--mode', 'accept-edits'], 'implementer', 'gemini-4-hydrogen-high')
        rc.check_agy_args(['--conversation', 'conv-123'], 'implementer', 'gemini-4-hydrogen-high')
        rc.check_agy_args(['-r', '--yolo'], 'implementer', 'gemini-4-hydrogen-high')
        rc.check_agy_args(['--resume', '--yolo'], 'implementer', 'gemini-4-hydrogen-high')
        rc.check_agy_args(['--add-dir', 'src'], 'implementer', 'gemini-4-hydrogen-high')

        # Rejected modes for implementer
        with self.assertRaises(rc.RgsError) as ctx:
            rc.check_agy_args(['--mode', 'auto'], 'implementer', 'gemini-4-hydrogen-high')
        self.assertEqual(ctx.exception.code, 2)
        self.assertTrue('--mode' in str(ctx.exception) or 'auto' in str(ctx.exception))

        with self.assertRaises(rc.RgsError) as ctx:
            rc.check_agy_args(['--mode=plan'], 'implementer', 'gemini-4-hydrogen-high')
        self.assertEqual(ctx.exception.code, 2)
        self.assertTrue('--mode' in str(ctx.exception) or 'plan' in str(ctx.exception))

    def test_prompt_content_not_mistaken_for_flags(self):
        rc.check_agy_args(['-p', 'please do not use --yolo or --sandbox'], 'reviewer', 'gemini-4-hydrogen-high')
        rc.check_agy_args(['-p', '--dangerously-skip-permissions'], 'implementer', 'gemini-4-hydrogen-high')

    def test_model_validation(self):
        for role in ('implementer', 'reviewer'):
            for bad_model in (None, '', 'Gemini-4', 'opus-5-5', 'gpt-4o'):
                with self.subTest(role=role, model=bad_model):
                    with self.assertRaises(rc.RgsError) as ctx:
                        rc.check_agy_args([], role, bad_model)
                    self.assertEqual(ctx.exception.code, 2)
                    if bad_model is not None:
                        self.assertIn(str(bad_model), str(ctx.exception))
            # Gemini is allowed for every role
            rc.check_agy_args([], role, 'gemini-4-hydrogen-high')

    def test_reviewer_may_fall_back_to_other_models(self):
        """D-22: reviewers may use GPT-OSS and Claude through agy; code is still written by Gemini only."""
        for model in ('gpt-oss-120b-medium', 'claude-opus-5-5-high'):
            with self.subTest(model=model):
                rc.check_agy_args([], 'reviewer', model)
                with self.assertRaises(rc.RgsError) as ctx:
                    rc.check_agy_args([], 'implementer', model)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn('gemini-', str(ctx.exception))

    def test_unknown_role(self):
        with self.assertRaises(rc.RgsError) as ctx:
            rc.check_agy_args([], 'admin', 'gemini-4-hydrogen-high')
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn('admin', str(ctx.exception))

    def test_new_forbidden_flags_and_resume(self):
        for flag in ('-r', '--resume', '--resume=conv-1'):
            with self.assertRaises(rc.RgsError) as ctx:
                rc.check_agy_args([flag], 'reviewer', 'gemini-4-hydrogen-high')
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn(flag.partition('=')[0], str(ctx.exception))
        for role in ('implementer', 'reviewer'):
            for flag in ('--settings', '--settings=x.json'):
                with self.assertRaises(rc.RgsError) as ctx:
                    rc.check_agy_args([flag], role, 'gemini-4-hydrogen-high')
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn('--settings', str(ctx.exception))

    def test_classify_new_quota_markers(self):
        for msg in ('5-hour usage limit reached', 'NON_RETRYABLE_QUOTA_EXCEEDED'):
            res_err = rc.classify(1, '', msg, 'gemini-4-hydrogen-high', False)
            self.assertEqual(res_err.kind, 'quota', msg)
            payload = json.dumps({'status': 'ERROR', 'error': {'message': msg}})
            res_json = rc.classify(0, payload, '', 'gemini-4-hydrogen-high', False)
            self.assertEqual(res_json.kind, 'quota', msg)

    def test_classify_model_unavailable_and_priority(self):
        msg = 'invalid model selection (--model "gemini-3.8-flash-high" --effort ""): model gemini-3.8-flash-high is not recognized as a known model or custom model in settings'
        payload = json.dumps({'status': 'ERROR', 'error': msg})
        res_json = rc.classify(1, payload, '', 'gemini-3.8-flash-high', False)
        self.assertEqual(res_json.kind, 'model_unavailable')
        self.assertIn('is not recognized as a known model', res_json.detail)

        res_stderr = rc.classify(1, '', msg.upper(), 'gemini-3.8-flash-high', False)
        self.assertEqual(res_stderr.kind, 'model_unavailable')
        self.assertIn('IS NOT RECOGNIZED AS A KNOWN MODEL', res_stderr.detail)

        # model_unavailable takes priority over quota markers
        both = json.dumps({'status': 'ERROR', 'error': msg + ' RESOURCE_EXHAUSTED 429'})
        res_prio = rc.classify(1, both, 'quota exceeded', 'gemini-3.8-flash-high', False)
        self.assertEqual(res_prio.kind, 'model_unavailable')

        # Regular quota remains quota
        res_quota = rc.classify(1, '', 'usage limit reached', 'gemini-4-hydrogen-high', False)
        self.assertEqual(res_quota.kind, 'quota')


class CallAgyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        os.environ['RGS_AGY'] = FAKE_AGY
        os.environ['FAKE_AGY_DIR'] = os.path.join(self.tmp.path, 'state')
        self.schema = os.path.join(self.tmp.path, 'schema.json')
        write(self.schema, json.dumps({'type': 'object', 'properties': {'verdict': {}, 'findings': {}}}))
        rc.install_guard(self.tmp.path, {
            'role': 'reviewer', 'roots': [self.tmp.path], 'write_allow': [],
            'deny_read': [], 'read_commands': True, 'allow_commands': [],
        })

    def tearDown(self):
        for key in ('RGS_AGY', 'FAKE_AGY_DIR', 'FAKE_AGY_SCENARIO', 'FAKE_AGY_QUOTA_MODEL',
                    'FAKE_AGY_LABEL', 'FAKE_AGY_MODEL_SCENARIOS'):
            os.environ.pop(key, None)
        self.tmp.cleanup()

    def call(self, scenario, **kw):
        os.environ['FAKE_AGY_SCENARIO'] = scenario
        kw.setdefault('model', 'gemini-test-1')
        return rc.call_agy(prompt='hi', cwd=self.tmp.path, timeout_s=30, **kw)

    def test_text_success(self):
        result = self.call('ok')
        self.assertEqual(result.kind, 'ok')
        self.assertEqual(result.response, 'done')

    def test_structured_success(self):
        result = self.call('ok', schema_path=self.schema)
        self.assertTrue(result.ok)
        self.assertEqual(result.structured['verdict'], 'PASS')

    def test_timeout_reported_as_success_is_not_ok(self):
        result = self.call('timeout')
        self.assertEqual(result.kind, 'timeout')
        self.assertEqual(rc.exit_code_for(result), rc.EXIT_NO_RESULT)

    def test_error_status_even_with_pass_text(self):
        self.assertEqual(self.call('error').kind, 'error')

    def test_quota(self):
        result = self.call('quota')
        self.assertEqual(result.kind, 'quota')
        self.assertEqual(rc.exit_code_for(result), rc.EXIT_QUOTA)

    def test_missing_structured_output(self):
        self.assertEqual(self.call('no_struct', schema_path=self.schema).kind, 'empty')

    def test_fallback_to_next_model_on_quota(self):
        os.environ['FAKE_AGY_SCENARIO'] = 'quota_model'
        os.environ['FAKE_AGY_QUOTA_MODEL'] = 'gemini-test-1'
        result = rc.call_with_fallback(['gemini-test-1', 'gemini-test-2'], prompt='hi', cwd=self.tmp.path, timeout_s=30)
        self.assertTrue(result.ok)
        self.assertEqual(result.model, 'gemini-test-2')
        self.assertEqual(result.tried, [('gemini-test-1', 'quota'), ('gemini-test-2', 'ok')])

    def test_fallback_on_model_unavailable(self):
        os.environ['FAKE_AGY_MODEL_SCENARIOS'] = 'gemini-test-1=model_unavailable'
        result = rc.call_with_fallback(['gemini-test-1', 'gemini-test-2'], prompt='hi', cwd=self.tmp.path, timeout_s=30)
        self.assertTrue(result.ok)
        self.assertEqual(result.model, 'gemini-test-2')
        self.assertEqual(result.tried, [('gemini-test-1', 'model_unavailable'), ('gemini-test-2', 'ok')])
        self.assertEqual(len(calls(os.path.join(self.tmp.path, 'state'))), 2)

    def test_error_stops_fallback_immediately(self):
        os.environ['FAKE_AGY_MODEL_SCENARIOS'] = 'gemini-test-1=error'
        result = rc.call_with_fallback(['gemini-test-1', 'gemini-test-2'], prompt='hi', cwd=self.tmp.path, timeout_s=30)
        self.assertEqual(result.kind, 'error')
        self.assertEqual(result.tried, [('gemini-test-1', 'error')])
        self.assertEqual(len(calls(os.path.join(self.tmp.path, 'state'))), 1)

    def test_all_models_unavailable_returns_exit_no_result(self):
        os.environ['FAKE_AGY_SCENARIO'] = 'model_unavailable'
        result = rc.call_with_fallback(['gemini-test-1', 'gemini-test-2'], prompt='hi', cwd=self.tmp.path, timeout_s=30)
        self.assertEqual(result.kind, 'model_unavailable')
        self.assertEqual(result.tried, [('gemini-test-1', 'model_unavailable'), ('gemini-test-2', 'model_unavailable')])
        self.assertEqual(rc.exit_code_for(result), rc.EXIT_NO_RESULT)

    def test_saves_raw_output(self):
        prefix = os.path.join(self.tmp.path, 'out', 'run')
        self.call('ok', save_as=prefix)
        for ext in ('.json', '.err', '.prompt.md', '.log'):
            self.assertTrue(os.path.exists(prefix + ext), ext)

    def test_invalid_model_raises_and_does_not_call_agy(self):
        for role, model in (('reviewer', 'opus-5-5'), ('implementer', 'claude-opus-5-5-high')):
            with self.subTest(role=role, model=model):
                with self.assertRaises(rc.RgsError) as ctx:
                    rc.call_agy(prompt='hi', cwd=self.tmp.path, model=model, role=role)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(model, str(ctx.exception))
        calls_dir = os.path.join(self.tmp.path, 'state', 'calls')
        self.assertTrue(not os.path.exists(calls_dir) or len(os.listdir(calls_dir)) == 0)

    def test_role_and_mode_permissions(self):
        with self.assertRaises(rc.RgsError) as ctx:
            self.call('ok', role='reviewer', mode='accept-edits')
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn('--mode', str(ctx.exception))
        self.assertIn('reviewer', str(ctx.exception))

        result = self.call('ok', role='implementer', mode='accept-edits')
        self.assertTrue(result.ok)

    def test_log_file_arg_passed(self):
        self.call('ok')
        calls_list = calls(os.path.join(self.tmp.path, 'state'))
        self.assertTrue(len(calls_list) > 0)
        self.assertIn('--log-file', calls_list[0]['argv'])

    def test_reported_model_scenarios(self):
        # Default Fake <model>
        res1 = self.call('ok')
        self.assertEqual(res1.reported_model, 'Fake gemini-test-1')
        self.assertEqual(res1.summary()['reported_model'], 'Fake gemini-test-1')

        # FAKE_AGY_LABEL specified
        os.environ['FAKE_AGY_LABEL'] = 'Gemini 4 Neon (High)'
        res2 = self.call('ok')
        self.assertEqual(res2.reported_model, 'Gemini 4 Neon (High)')
        self.assertEqual(res2.summary()['reported_model'], 'Gemini 4 Neon (High)')

        # FAKE_AGY_LABEL empty string
        os.environ['FAKE_AGY_LABEL'] = ''
        res3 = self.call('ok')
        self.assertIsNone(res3.reported_model)
        self.assertIsNone(res3.summary()['reported_model'])

    def test_log_file_retention_and_cleanup(self):
        state_dir = os.path.join(self.tmp.path, 'state')
        prefix = os.path.join(self.tmp.path, 'saved_run')
        self.call('ok', save_as=prefix)
        dest_log = prefix + '.log'
        self.assertTrue(os.path.exists(dest_log))
        with open(dest_log, encoding='utf-8') as f:
            self.assertIn('label="Fake gemini-test-1"', f.read())

        call1 = calls(state_dir)[-1]
        temp_log1 = call1['argv'][call1['argv'].index('--log-file') + 1]
        norm_temp1 = os.path.normcase(os.path.abspath(temp_log1))
        norm_dest = os.path.normcase(os.path.abspath(dest_log))
        norm_tmp = os.path.normcase(os.path.abspath(self.tmp.path))

        self.assertNotEqual(norm_temp1, norm_dest)
        self.assertFalse(norm_temp1.startswith(norm_tmp + os.sep) or norm_temp1 == norm_tmp)
        self.assertFalse(os.path.exists(temp_log1))

        self.call('ok')
        call2 = calls(state_dir)[-1]
        temp_log2 = call2['argv'][call2['argv'].index('--log-file') + 1]
        self.assertFalse(os.path.exists(temp_log2))

    def test_selftest_bad_command_does_not_start_agy(self):
        hooks_path = os.path.join(self.tmp.path, '.agents', 'hooks.json')
        exe = f'"{rc.sys.executable}"' if ' ' in rc.sys.executable else rc.sys.executable
        write(hooks_path, json.dumps({'rgs-guard': {'PreToolUse': [{'matcher': '*', 'hooks': [
            {'type': 'command', 'command': f'{exe} -I nonexistent_guard_script.py', 'timeout': 10}]}]}}))
        prefix = os.path.join(self.tmp.path, 'out', 'bad')
        result = self.call('ok', save_as=prefix)
        self.assertEqual(result.kind, 'guard_failed')
        self.assertTrue(result.detail.startswith('guard self-test:'))
        self.assertEqual(calls(os.path.join(self.tmp.path, 'state')), [])
        self.assertTrue(os.path.exists(prefix + '.prompt.md'))
        for ext in ('.json', '.err', '.log'):
            self.assertFalse(os.path.exists(prefix + ext), ext)

    def test_selftest_failure_variants_and_log_truncate(self):
        agents = os.path.join(self.tmp.path, '.agents')
        hooks_path = os.path.join(agents, 'hooks.json')
        log_path = os.path.join(agents, 'rgs-guard.log')

        # Log size stays unchanged after passing self-test
        write(log_path, json.dumps({'tool': 'read_file', 'decision': 'allow'}) + '\n')
        size_before = os.path.getsize(log_path)
        self.assertIsNone(rc.guard_selftest(self.tmp.path))
        self.assertEqual(os.path.getsize(log_path), size_before)

        # Policy allows writing probe path -> guard returns allow -> guard_failed
        write(os.path.join(agents, 'rgs-guard.json'), json.dumps({
            'role': 'implementer', 'roots': [os.path.dirname(self.tmp.path)],
            'write_allow': ['rgs-guard-selftest-*.txt'], 'deny_read': [],
        }))
        res_allow = self.call('ok')
        self.assertEqual(res_allow.kind, 'guard_failed')
        self.assertIn('allow', res_allow.detail)

        # Timeout
        exe = f'"{rc.sys.executable}"' if ' ' in rc.sys.executable else rc.sys.executable
        write(os.path.join(self.tmp.path, 'sleep_hook.py'), 'import time\ntime.sleep(5)\n')
        write(hooks_path, json.dumps({'rgs-guard': {'PreToolUse': [{'matcher': '*', 'hooks': [
            {'type': 'command', 'command': f'{exe} -I ..{os.sep}sleep_hook.py', 'timeout': 1}]}]}}))
        res_to = self.call('ok')
        self.assertEqual(res_to.kind, 'guard_failed')
        self.assertIn('timed out', res_to.detail)

        # Missing rgs-guard entry
        write(hooks_path, json.dumps({'other': {}}))
        res_no_entry = self.call('ok')
        self.assertEqual(res_no_entry.kind, 'guard_failed')
        self.assertIn('no rgs-guard', res_no_entry.detail)

        # Non-finite timeout (Infinity)
        write(hooks_path, '{"rgs-guard": {"PreToolUse": [{"matcher": "*", "hooks": '
                          '[{"type": "command", "command": "x", "timeout": Infinity}]}]}}')
        res_inf = self.call('ok')
        self.assertEqual(res_inf.kind, 'guard_failed')
        self.assertIn('invalid timeout', res_inf.detail)

        # Missing hooks.json
        os.remove(hooks_path)
        res_missing = self.call('ok')
        self.assertEqual(res_missing.kind, 'guard_failed')
        self.assertIn('hooks.json missing', res_missing.detail)

    def test_hook_failed_log_triggers_guard_failed(self):
        result = self.call('hook_failed_log')
        self.assertEqual(result.kind, 'guard_failed')
        self.assertTrue(result.detail.startswith('agy log:'))
        self.assertIn('jsonhook__rgs-guard', result.detail)

    def test_hook_skipped_and_hook_ok(self):
        skipped = self.call('hook_skipped')
        self.assertEqual(skipped.kind, 'guard_failed')
        self.assertIn('write_file x1', skipped.detail)

        ok = self.call('hook_ok')
        self.assertEqual(ok.kind, 'ok')

    def test_resume_ignores_earlier_turn_unguarded_calls(self):
        conv_id = 'conv-resume-test'
        brain = os.environ['RGS_AGY_BRAIN']
        tpath = os.path.join(brain, conv_id, '.system_generated', 'logs', 'transcript_full.jsonl')
        write(tpath, '\n'.join([
            json.dumps({'step_index': 0, 'type': 'USER_INPUT', 'content': 'old'}),
            json.dumps({'step_index': 1, 'type': 'PLANNER_RESPONSE',
                        'tool_calls': [{'name': 'write_file', 'args': {'Path': 'x.txt'}}]}),
        ]) + '\n')
        result = self.call('ok', role='implementer', conversation=conv_id)
        self.assertEqual(result.kind, 'ok')

    def test_missing_transcript_fails_only_when_ok(self):
        with mock.patch.object(rc, 'agy_transcript_path', return_value=None):
            res_ok = self.call('ok')
            self.assertEqual(res_ok.kind, 'guard_failed')
            self.assertIn('transcript', res_ok.detail)

            res_err = self.call('error')
            self.assertEqual(res_err.kind, 'error')
            self.assertIn('stream was interrupted', res_err.detail)

    def test_guard_failed_overrides_error_and_stops_fallback(self):
        with mock.patch.object(rc, 'guard_failures_in_agy_log', return_value='agy log: hook failed'):
            res = self.call('error')
        self.assertEqual(res.kind, 'guard_failed')
        self.assertIn('agy log: hook failed', res.detail)
        self.assertEqual(res.data.get('status'), 'ERROR')
        self.assertEqual(rc.exit_code_for(res), 5)

        os.environ['FAKE_AGY_SCENARIO'] = 'hook_skipped'
        fb = rc.call_with_fallback(['gemini-test-1', 'gemini-test-2'], prompt='hi', cwd=self.tmp.path, timeout_s=30)
        self.assertEqual(fb.kind, 'guard_failed')
        self.assertEqual(fb.tried, [('gemini-test-1', 'guard_failed')])
        self.assertEqual(len(calls(os.path.join(self.tmp.path, 'state'))), 2)  # 1 from res + 1 from fb

    def test_transcript_path_whitelist_rejects_unsafe_ids(self):
        brain = os.environ['RGS_AGY_BRAIN']
        valid_id = '550e8400-e29b-41d4-a716-446655440000'
        tpath = os.path.join(brain, valid_id, '.system_generated', 'logs', 'transcript_full.jsonl')
        write(tpath, '')
        self.assertEqual(rc.agy_transcript_path(valid_id), tpath)
        for bad in ('D:foo', 'a\x00b', '..'):
            self.assertIsNone(rc.agy_transcript_path(bad), repr(bad))

    def test_missing_conversation_id_and_resume_fallback(self):
        with mock.patch.object(rc, 'classify',
                               return_value=rc.AgyResult('ok', 'gemini-test-1', {'status': 'SUCCESS', 'response': 'done'})):
            res_ok = self.call('ok')
        self.assertEqual(res_ok.kind, 'guard_failed')
        self.assertIn('no conversation_id', res_ok.detail)

        conv_id = 'conv-resume-no-cid'
        brain = os.environ['RGS_AGY_BRAIN']
        tpath = os.path.join(brain, conv_id, '.system_generated', 'logs', 'transcript_full.jsonl')
        write(tpath, '\n'.join([
            json.dumps({'step_index': 0, 'type': 'USER_INPUT', 'content': 'old'}),
            json.dumps({'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': []}),
        ]) + '\n')
        with mock.patch.object(rc, 'classify',
                               return_value=rc.AgyResult('error', 'gemini-test-1', None, '', 1, 'err')):
            res_resume = self.call('hook_skipped', role='implementer', conversation=conv_id)
        self.assertEqual(res_resume.kind, 'guard_failed')
        self.assertIn('without a guard decision', res_resume.detail)

    def test_resume_new_conversation_id_checks_from_start(self):
        brain = os.environ['RGS_AGY_BRAIN']
        write(os.path.join(brain, 'conv-A', '.system_generated', 'logs', 'transcript_full.jsonl'),
              '\n'.join(json.dumps({'step_index': i, 'type': 'USER_INPUT', 'content': 'x'}) for i in range(20)) + '\n')
        write(os.path.join(brain, 'conv-B', '.system_generated', 'logs', 'transcript_full.jsonl'),
              json.dumps({'step_index': 0, 'type': 'PLANNER_RESPONSE',
                          'tool_calls': [{'name': 'write_file', 'args': {'Path': 'x.txt'}}]}) + '\n')
        with mock.patch.object(rc, 'classify',
                               return_value=rc.AgyResult('ok', 'gemini-test-1',
                                                         {'conversation_id': 'conv-B', 'status': 'SUCCESS',
                                                          'response': 'done'})):
            res = self.call('ok', role='implementer', conversation='conv-A')
        self.assertEqual(res.kind, 'guard_failed')
        self.assertIn('write_file x1', res.detail)

    def test_transcript_without_step_index_still_counted(self):
        conv_id = 'conv-no-step-index'
        brain = os.environ['RGS_AGY_BRAIN']
        write(os.path.join(brain, conv_id, '.system_generated', 'logs', 'transcript_full.jsonl'),
              json.dumps({'type': 'PLANNER_RESPONSE',
                          'tool_calls': [{'name': 'write_file', 'args': {'Path': 'x.txt'}}]}) + '\n')
        with mock.patch.object(rc, 'classify',
                               return_value=rc.AgyResult('ok', 'gemini-test-1',
                                                         {'conversation_id': conv_id, 'status': 'SUCCESS',
                                                          'response': 'done'})):
            res = self.call('ok')
        self.assertEqual(res.kind, 'guard_failed')
        self.assertIn('write_file x1', res.detail)


class ReportedModelFromLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_reported_model_returns_last_label(self):
        path = os.path.join(self.tmp.path, 'multi_labels.log')
        content = (
            'I1017 00:00:00.000000 1 model.go:1] Propagating: label="A"\n'
            'Some irrelevant log text without label\n'
            'I1017 00:00:01.000000 1 model.go:2] Propagating: label="B (High)"\n'
            'I1017 00:00:02.000000 1 model.go:3] Propagating: label="C"\n'
        )
        write(path, content)
        self.assertEqual(rc.reported_model_from_log(path), 'C')

    def test_reported_model_no_label(self):
        path = os.path.join(self.tmp.path, 'no_label.log')
        write(path, 'Some irrelevant log text\nAnother line without label\n')
        self.assertIsNone(rc.reported_model_from_log(path))

    def test_reported_model_nonexistent_path(self):
        self.assertIsNone(rc.reported_model_from_log(os.path.join(self.tmp.path, 'nonexistent.log')))

    def test_reported_model_none_and_empty_path(self):
        self.assertIsNone(rc.reported_model_from_log(None))
        self.assertIsNone(rc.reported_model_from_log(''))


class KillTreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.state = os.path.join(self.tmp.path, 'state')
        os.makedirs(self.state, exist_ok=True)
        os.environ['RGS_AGY'] = FAKE_AGY
        os.environ['FAKE_AGY_DIR'] = self.state
        os.environ['FAKE_AGY_SCENARIO'] = 'sleep_child'
        self.pids = {}
        rc.install_guard(self.tmp.path, {
            'role': 'reviewer', 'roots': [self.tmp.path], 'write_allow': [],
            'deny_read': [], 'read_commands': True, 'allow_commands': [],
        })

    def tearDown(self):
        for key in ('RGS_AGY', 'FAKE_AGY_DIR', 'FAKE_AGY_SCENARIO', 'FAKE_AGY_LABEL'):
            os.environ.pop(key, None)
        for p in (self.pids.get('child'), self.pids.get('parent')):
            if p and pid_exists(p):
                kill_pid(p)
        self.tmp.cleanup()

    def test_kill_tree_terminates_parent_and_child(self):
        started = time.time()
        result = rc.call_agy(prompt='hi', cwd=self.tmp.path, model='gemini-test-1',
                             timeout_s=1, grace_s=2)
        elapsed = time.time() - started
        self.assertEqual(result.kind, 'timeout')
        self.assertEqual(result.reported_model, 'Fake gemini-test-1')
        self.assertEqual(result.summary()['reported_model'], 'Fake gemini-test-1')
        self.assertLess(elapsed, 30)

        pids_file = os.path.join(self.state, 'pids.json')
        self.assertTrue(os.path.exists(pids_file))
        with open(pids_file, encoding='utf-8') as f:
            self.pids = json.load(f)
        parent_pid = self.pids['parent']
        child_pid = self.pids['child']

        deadline = time.time() + 10
        parent_dead = False
        child_dead = False
        while time.time() < deadline:
            if not parent_dead and not pid_exists(parent_pid):
                parent_dead = True
            if not child_dead and not pid_exists(child_pid):
                child_dead = True
            if parent_dead and child_dead:
                break
            time.sleep(0.5)

        self.assertTrue(parent_dead, f"parent process {parent_pid} still running")
        self.assertTrue(child_dead, f"child process {child_pid} still running")


class HelpersTest(unittest.TestCase):
    def test_parse_allowed_files(self):
        spec = ('# 任務\n\n## 可修改的檔案\n\n- `src/a.py`\n- `tests/test_*.py`：新增\n\n'
                '## 驗收條件\n\n- `not/this.py`\n')
        self.assertEqual(rc.parse_allowed_files(spec), ['src/a.py', 'tests/test_*.py'])

    def test_parse_allowed_files_english(self):
        spec = '### Files you may change\n* `app/x.kt`\n'
        self.assertEqual(rc.parse_allowed_files(spec), ['app/x.kt'])

    def test_match_any(self):
        self.assertTrue(rc.match_any('docs/rgs/specs/M1.md', ['docs/rgs/**']))
        self.assertTrue(rc.match_any('sub/local.properties', ['local.properties']))
        self.assertTrue(rc.match_any('RimTaiName_KEY_01.txt', ['*_KEY_*']))
        self.assertFalse(rc.match_any('src/app.py', ['tests/*.py']))

    def test_decode_output_utf8_and_ansi_code_page(self):
        text = '驗收條件 1 ... ok'
        self.assertEqual(rc.decode_output(text.encode('utf-8')), text)
        # Python children on a zh-TW Windows write piped output in cp950, not UTF-8.
        import locale
        encoding = locale.getencoding() if hasattr(locale, 'getencoding') else locale.getpreferredencoding(False)
        try:
            raw = text.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            self.skipTest(f'the ANSI code page {encoding} cannot encode the sample')
        if raw == text.encode('utf-8'):
            self.skipTest('the ANSI code page is UTF-8 here')
        self.assertEqual(rc.decode_output(raw), text)

    def test_find_gh_override(self):
        os.environ['RGS_GH'] = 'fake_gh.py'
        try:
            self.assertEqual(rc.find_gh()[1:], ['fake_gh.py'])
        finally:
            os.environ.pop('RGS_GH')

    def test_render_template_fills_placeholders(self):
        text = rc.render_template('prompts/fix.md', fix='F', rules='R', extra_allowed='')
        self.assertIn('`F`', text)
        self.assertNotIn('{{', text)

    def test_default_profile_models_and_partial_merge(self):
        agy = rc.DEFAULT_PROFILE['agy']
        self.assertEqual(agy['implementer']['models'],
                         ['gemini-helium-high', 'gemini-4-hydrogen-high', 'gemini-4-neon-high'])
        self.assertEqual(agy['reviewer']['models'],
                         ['gemini-4-neon-high', 'gemini-helium-xhigh', 'gemini-4-hydrogen-xhigh'])
        self.assertEqual(agy['batch']['models'], ['gemini-helium-low', 'gemini-4-hydrogen-low'])
        self.assertEqual(agy['digest']['models'], ['gemini-helium-high', 'gemini-4-hydrogen-high'])

        tmp = TempDir()
        try:
            write(os.path.join(tmp.path, '.rgs', 'profile.json'),
                  json.dumps({'agy': {'implementer': {'models': ['gemini-4-neon-high']}}}))
            loaded, has_profile = rc.load_profile(tmp.path)
            self.assertTrue(has_profile)
            self.assertEqual(loaded['agy']['implementer']['models'], ['gemini-4-neon-high'])
            self.assertEqual(loaded['agy']['implementer']['timeout_s'], 3600)
            self.assertEqual(loaded['agy']['reviewer']['models'],
                             ['gemini-4-neon-high', 'gemini-helium-xhigh', 'gemini-4-hydrogen-xhigh'])
        finally:
            tmp.cleanup()

    def test_profile_example_matches_defaults(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'templates', 'profile.example.json')
        with open(path, encoding='utf-8') as f:
            example = json.load(f)
        for role in ('implementer', 'reviewer', 'batch', 'digest'):
            with self.subTest(role=role):
                self.assertEqual(example['agy'][role]['models'], rc.DEFAULT_PROFILE['agy'][role]['models'])


class IsolatedWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.created = []

    def tearDown(self):
        for path in self.created:
            if os.path.exists(path):
                def onerror(func, p, _):
                    os.chmod(p, 0o700)
                    func(p)
                shutil.rmtree(path, onerror=onerror)
        self.tmp.cleanup()

    def test_isolated_workspace_sealed(self):
        ws = rc.isolated_workspace(prefix='test_sealed_', files={'hello.txt': 'world'}, sealed=True)
        self.created.append(ws)
        guard_json = os.path.join(ws, '.agents', 'rgs-guard.json')
        self.assertTrue(os.path.exists(guard_json))
        with open(guard_json, encoding='utf-8') as f:
            policy = json.load(f)
        self.assertEqual(policy['role'], 'sealed')
        content_file = os.path.join(ws, 'hello.txt')
        self.assertTrue(os.path.exists(content_file))
        with open(content_file, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'world')

    def test_isolated_workspace_default_is_reviewer(self):
        ws = rc.isolated_workspace(prefix='test_reviewer_', files={'notes.txt': 'data'})
        self.created.append(ws)
        guard_json = os.path.join(ws, '.agents', 'rgs-guard.json')
        self.assertTrue(os.path.exists(guard_json))
        with open(guard_json, encoding='utf-8') as f:
            policy = json.load(f)
        self.assertEqual(policy['role'], 'reviewer')
        content_file = os.path.join(ws, 'notes.txt')
        self.assertTrue(os.path.exists(content_file))
        with open(content_file, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'data')


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.folder = os.path.join(self.tmp.path, 'files_folder')
        os.makedirs(self.folder)
        write(os.path.join(self.folder, 'f1.txt'), 'content1')
        write(os.path.join(self.folder, 'f2.txt'), 'content2')
        profile = {'knowledge_base': ['CLAUDE.md'], 'commands': {'quick': ['true'], 'verify': ['true']}}
        repo_root = os.path.join(self.tmp.path, 'repo_root')
        os.makedirs(repo_root)
        self.repo, _ = make_repo(repo_root, profile)

    def tearDown(self):
        self.tmp.cleanup()

    def test_files_no_changes_same_digest(self):
        s1 = rc.snapshot(self.folder)
        self.assertEqual(s1['kind'], 'files')
        s2 = rc.snapshot(self.folder)
        self.assertEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), [])

    def test_files_added(self):
        s1 = rc.snapshot(self.folder)
        write(os.path.join(self.folder, 'f3.txt'), 'content3')
        s2 = rc.snapshot(self.folder)
        self.assertNotEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), ['f3.txt'])

    def test_files_deleted(self):
        s1 = rc.snapshot(self.folder)
        os.remove(os.path.join(self.folder, 'f2.txt'))
        s2 = rc.snapshot(self.folder)
        self.assertNotEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), ['f2.txt'])

    def test_files_modified_size_changed(self):
        s1 = rc.snapshot(self.folder)
        write(os.path.join(self.folder, 'f1.txt'), 'longer_content')
        s2 = rc.snapshot(self.folder)
        self.assertNotEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), ['f1.txt'])

    def test_files_modified_mtime_changed(self):
        path = os.path.join(self.folder, 'f1.txt')
        s1 = rc.snapshot(self.folder)
        st = os.stat(path)
        new_mtime = st.st_mtime + 50
        os.utime(path, (new_mtime, new_mtime))
        s2 = rc.snapshot(self.folder)
        self.assertNotEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), ['f1.txt'])

    def test_files_ignore(self):
        write(os.path.join(self.folder, '.agents', 'hooks.json'), '{}')
        s1 = rc.snapshot(self.folder, ignore=('.agents/**',))
        self.assertNotIn('.agents/hooks.json', s1['entries'])
        write(os.path.join(self.folder, '.agents', 'rgs-guard.json'), '{}')
        s2 = rc.snapshot(self.folder, ignore=('.agents/**',))
        self.assertEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), [])

    def test_files_git_folder_skipped(self):
        git_dir = os.path.join(self.folder, '.git')
        os.makedirs(git_dir)
        write(os.path.join(git_dir, 'config'), 'dummy')
        s = rc.snapshot(self.folder)
        self.assertTrue(all(not k.startswith('.git') for k in s['entries']))

    def test_git_no_changes(self):
        s1 = rc.snapshot(self.repo)
        self.assertEqual(s1['kind'], 'git')
        s2 = rc.snapshot(self.repo)
        self.assertEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), [])

    def test_git_modified_tracked(self):
        s1 = rc.snapshot(self.repo)
        write(os.path.join(self.repo, 'calc.py'), 'def add(a, b):\n    return a + b + 1\n')
        s2 = rc.snapshot(self.repo)
        self.assertEqual(rc.snapshot_changes(s1, s2), ['calc.py'])

    def test_git_untracked_file(self):
        s1 = rc.snapshot(self.repo)
        write(os.path.join(self.repo, 'new_script.py'), 'print("hi")\n')
        s2 = rc.snapshot(self.repo)
        self.assertEqual(rc.snapshot_changes(s1, s2), ['new_script.py'])

    def test_git_deleted_tracked(self):
        s1 = rc.snapshot(self.repo)
        os.remove(os.path.join(self.repo, 'calc.py'))
        s2 = rc.snapshot(self.repo)
        self.assertEqual(rc.snapshot_changes(s1, s2), ['calc.py'])

    def test_git_already_modified_modified_again(self):
        write(os.path.join(self.repo, 'calc.py'), 'def add(a, b):\n    return a + b + 10\n')
        s1 = rc.snapshot(self.repo)
        write(os.path.join(self.repo, 'calc.py'), 'def add(a, b):\n    return a + b + 20\n')
        s2 = rc.snapshot(self.repo)
        self.assertNotEqual(s1['digest'], s2['digest'])
        self.assertEqual(rc.snapshot_changes(s1, s2), ['calc.py'])

    def test_git_new_commit_moves_head(self):
        s1 = rc.snapshot(self.repo)
        git(['commit', '--allow-empty', '-m', 'new commit'], self.repo)
        s2 = rc.snapshot(self.repo)
        changes = rc.snapshot_changes(s1, s2)
        self.assertIn('<HEAD>', changes)

    def test_snapshot_changes_incompatible_raises_rgs_error(self):
        s_git = rc.snapshot(self.repo)
        other_dir = os.path.join(self.tmp.path, 'other')
        os.makedirs(other_dir)
        s_file = rc.snapshot(other_dir)
        with self.assertRaises(rc.RgsError) as cm:
            rc.snapshot_changes(s_git, s_file)
        self.assertIn('cannot compare snapshots with different kind or root', str(cm.exception))
        another_dir = os.path.join(self.tmp.path, 'another')
        os.makedirs(another_dir)
        s_file2 = rc.snapshot(another_dir)
        with self.assertRaises(rc.RgsError) as cm:
            rc.snapshot_changes(s_file, s_file2)
        self.assertIn('cannot compare snapshots with different kind or root', str(cm.exception))


class UnguardedToolCallsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()

    def tearDown(self):
        self.tmp.cleanup()

    def write_transcript(self, conv_id, steps):
        brain = os.environ['RGS_AGY_BRAIN']
        tpath = os.path.join(brain, conv_id, '.system_generated', 'logs', 'transcript_full.jsonl')
        write(tpath, '\n'.join(json.dumps(s) for s in steps) + '\n')

    def write_guard_log(self, entries):
        log_path = os.path.join(self.tmp.path, '.agents', 'rgs-guard.log')
        content = '\n'.join(json.dumps(e) for e in entries) + ('\n' if entries else '')
        write(log_path, content)

    def test_invalid_arguments_then_retry_with_guard_entry(self):
        conv_id = 'conv-invalid-then-ok'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
             'error': "invalid arguments:\n- at '/findings/0': missing property 'id'"},
            {'step_index': 3, 'type': 'PLANNER_RESPONSE',
             'tool_calls': [{'name': 'finish', 'args': {'findings': []}}]},
            {'step_index': 4, 'type': 'GENERIC', 'status': 'DONE'},
        ])
        self.write_guard_log([{'tool': 'finish', 'decision': 'allow'}])
        self.assertIsNone(rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok'))

    def test_invalid_arguments_then_retry_without_guard_entry(self):
        conv_id = 'conv-invalid-then-no-guard'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
             'error': "invalid arguments:\n- at '/findings/0': missing property 'id'"},
            {'step_index': 3, 'type': 'PLANNER_RESPONSE',
             'tool_calls': [{'name': 'finish', 'args': {'findings': []}}]},
            {'step_index': 4, 'type': 'GENERIC', 'status': 'DONE'},
        ])
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('1 tool call(s)'))
        self.assertIn('finish x1', res)

    def test_two_calls_one_invalid_args_one_done(self):
        conv_id = 'conv-two-calls-one-invalid'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE',
             'tool_calls': [{'name': 'read_file', 'args': {}}, {'name': 'write_file', 'args': {'Path': 'a.txt'}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
             'error': 'invalid arguments:\n- missing property'},
            {'step_index': 3, 'type': 'GENERIC', 'status': 'DONE'},
        ])
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('1 tool call(s)'))
        self.assertIn('write_file x1', res)
        self.assertNotIn('read_file', res)

    def test_two_calls_insufficient_generic_results_counts_both(self):
        conv_id = 'conv-two-calls-short-generic'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE',
             'tool_calls': [{'name': 'read_file', 'args': {}}, {'name': 'write_file', 'args': {'Path': 'a.txt'}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
             'error': 'invalid arguments:\n- missing property'},
            {'step_index': 3, 'type': 'PLANNER_RESPONSE', 'tool_calls': []},
        ])
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('2 tool call(s)'))
        self.assertIn('read_file x1', res)
        self.assertIn('write_file x1', res)

    def test_non_consecutive_step_index_still_counted(self):
        conv_id = 'conv-non-consecutive-step'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
            {'step_index': 5, 'type': 'GENERIC', 'status': 'INVALID',
             'error': 'invalid arguments:\n- missing property'},
        ])
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('1 tool call(s)'))
        self.assertIn('finish x1', res)

    def test_missing_or_bool_step_index_still_counted(self):
        self.write_guard_log([])
        cases = [
            ('conv-missing-planner-step', [
                {'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
                {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
                 'error': 'invalid arguments:\n- missing property'},
            ]),
            ('conv-missing-result-step', [
                {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
                {'type': 'GENERIC', 'status': 'INVALID',
                 'error': 'invalid arguments:\n- missing property'},
            ]),
            ('conv-bool-step-index', [
                {'step_index': True, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
                {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID',
                 'error': 'invalid arguments:\n- missing property'},
            ]),
            ('conv-bool-result-step-index', [
                {'step_index': 0, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
                {'step_index': True, 'type': 'GENERIC', 'status': 'INVALID',
                 'error': 'invalid arguments:\n- missing property'},
            ]),
        ]
        for conv_id, steps in cases:
            with self.subTest(conv_id=conv_id):
                self.write_transcript(conv_id, steps)
                res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
                self.assertIsNotNone(res)
                self.assertTrue(res.startswith('1 tool call(s)'))
                self.assertIn('finish x1', res)

    def test_invalid_status_with_other_error_still_counted(self):
        conv_id = 'conv-invalid-other-error'
        self.write_transcript(conv_id, [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': [{'name': 'finish', 'args': {}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'INVALID', 'error': 'something else'},
        ])
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_id, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('1 tool call(s)'))
        self.assertIn('finish x1', res)

    def test_error_denied_by_hook_requires_guard_entry(self):
        steps = [
            {'step_index': 1, 'type': 'PLANNER_RESPONSE',
             'tool_calls': [{'name': 'write_file', 'args': {'Path': 'x.txt'}}]},
            {'step_index': 2, 'type': 'GENERIC', 'status': 'ERROR',
             'error': 'tool call denied by pre-tool hook: write denied'},
        ]
        conv_with_log = 'conv-hook-denied-logged'
        self.write_transcript(conv_with_log, steps)
        self.write_guard_log([{'tool': 'write_file', 'decision': 'deny'}])
        self.assertIsNone(rc.unguarded_tool_calls(self.tmp.path, 0, conv_with_log, -1, 'ok'))

        conv_no_log = 'conv-hook-denied-unlogged'
        self.write_transcript(conv_no_log, steps)
        self.write_guard_log([])
        res = rc.unguarded_tool_calls(self.tmp.path, 0, conv_no_log, -1, 'ok')
        self.assertIsNotNone(res)
        self.assertTrue(res.startswith('1 tool call(s)'))
        self.assertIn('write_file x1', res)


if __name__ == '__main__':
    unittest.main()
