"""doctor.py checks that need a real repository."""
import copy
import json
import os
import unittest
from unittest import mock

from helpers import TempDir, git, make_repo, run_script

PROFILE = {'knowledge_base': ['CLAUDE.md'], 'commands': {'quick': ['true'], 'verify': ['true']}}


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.repo, _ = make_repo(self.tmp.path, PROFILE)

    def tearDown(self):
        self.tmp.cleanup()

    def identity(self):
        code, data, out = run_script('doctor.py', ['--quick', '--json'], self.repo)
        return code, next(c for c in data['checks'] if c['check'] == 'git identity'), out

    def test_git_identity_ok(self):
        code, check, out = self.identity()
        self.assertEqual(code, 0, out)
        self.assertEqual((check['status'], check['detail']), ('ok', 'Test <test@example.com>'))

    def test_missing_git_identity_fails(self):
        # Without an identity, land/ship cannot commit; useConfigOnly stops git from guessing one.
        git(['config', '--unset', 'user.name'], self.repo)
        git(['config', '--unset', 'user.email'], self.repo)
        git(['config', 'user.useConfigOnly', 'true'], self.repo)
        empty = os.path.join(self.tmp.path, 'empty.gitconfig')
        open(empty, 'w').close()
        env = {'GIT_CONFIG_GLOBAL': empty, 'GIT_CONFIG_NOSYSTEM': '1'}
        code, data, out = run_script('doctor.py', ['--quick', '--json'], self.repo, extra_env=env)
        check = next(c for c in data['checks'] if c['check'] == 'git identity')
        self.assertEqual(code, 1, out)
        self.assertEqual(check['status'], 'fail')
        self.assertIn('user.email', check['detail'])

    def test_models_all_available(self):
        code, data, out = run_script('doctor.py', ['--json'], self.repo)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'ok')
        self.assertEqual(check['detail'], 'all configured models available')

    def test_models_partial_missing_warns(self):
        env = {'FAKE_AGY_MODELS': 'gemini-helium-high;gemini-4-hydrogen-high;gemini-4-neon-high;'
                                  'gemini-helium-xhigh;gemini-helium-low;gemini-4-hydrogen-low'}
        code, data, out = run_script('doctor.py', ['--json'], self.repo, extra_env=env)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'warn')
        self.assertEqual(check['detail'], 'reviewer: not listed: gemini-4-hydrogen-xhigh')

    def test_models_all_missing_for_role_fails(self):
        env = {'FAKE_AGY_MODELS': 'gemini-helium-high;gemini-4-hydrogen-high;gemini-4-neon-high;'
                                  'gemini-helium-xhigh;gemini-4-hydrogen-xhigh'}
        code, data, out = run_script('doctor.py', ['--json'], self.repo, extra_env=env)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('batch: none of gemini-helium-low, gemini-4-hydrogen-low is listed by agy models', check['detail'])

    def test_models_not_substring_match(self):
        env = {'FAKE_AGY_MODELS': 'gemini-helium-high-extra;gemini-4-hydrogen-high-extra;gemini-4-neon-high;'
                                  'gemini-helium-xhigh;gemini-4-hydrogen-xhigh;gemini-helium-low;gemini-4-hydrogen-low'}
        code, data, out = run_script('doctor.py', ['--json'], self.repo, extra_env=env)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('implementer: not listed: gemini-helium-high, gemini-4-hydrogen-high', check['detail'])
        self.assertIn('digest: none of gemini-helium-high, gemini-4-hydrogen-high is listed by agy models', check['detail'])

    def test_defaults_without_helium_warn(self):
        env = {'FAKE_AGY_MODELS': 'gemini-4-neon-high;gemini-4-hydrogen-high;gemini-4-hydrogen-xhigh;gemini-4-hydrogen-low'}
        code, data, out = run_script('doctor.py', ['--json'], self.repo, extra_env=env)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'warn')
        for expected in (
            'implementer: not listed: gemini-helium-high',
            'reviewer: not listed: gemini-helium-xhigh',
            'batch: not listed: gemini-helium-low',
            'digest: not listed: gemini-helium-high',
        ):
            self.assertIn(expected, check['detail'])
        self.assertNotIn('none of', check['detail'])

    def test_version_warning_lists_verified_versions(self):
        code, data, out = run_script('doctor.py', ['--quick', '--json'], self.repo,
                                     extra_env={'FAKE_AGY_VERSION': 'agy 1.3.0'})
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy')
        self.assertEqual(check['status'], 'warn')
        self.assertIn('1.5.28', check['detail'])
        self.assertIn('1.6.1', check['detail'])

    def test_quota_ok_low_and_error(self):
        code, data, out = run_script('doctor.py', ['--json'], self.repo)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy quota')
        self.assertEqual(check['status'], 'ok')
        self.assertIn('Gemini Models weekly 80% 5h 80%', check['detail'])

        code_low, data_low, out_low = run_script('doctor.py', ['--json'], self.repo,
                                                 extra_env={'FAKE_AGY_USAGE': '0.03'})
        self.assertEqual(code_low, 0, out_low)
        check_low = next(c for c in data_low['checks'] if c['check'] == 'agy quota')
        self.assertEqual(check_low['status'], 'warn')
        self.assertIn('Gemini Models weekly 3% 5h 3%', check_low['detail'])

        code_err, data_err, out_err = run_script('doctor.py', ['--json'], self.repo,
                                                 extra_env={'FAKE_AGY_USAGE': 'error'})
        self.assertEqual(code_err, 0, out_err)
        check_err = next(c for c in data_err['checks'] if c['check'] == 'agy quota')
        self.assertEqual(check_err['status'], 'warn')
        self.assertIn('agy usage failed', check_err['detail'])

    def test_probe_success_and_cleanup(self):
        probe_tmp = os.path.join(self.tmp.path, 'probe_tmp_ok')
        os.makedirs(probe_tmp, exist_ok=True)
        env = {'TEMP': probe_tmp, 'TMP': probe_tmp, 'TMPDIR': probe_tmp}
        code, data, out = run_script('doctor.py', ['--probe', '--quick', '--json'], self.repo,
                                     scenario='probe_tools', extra_env=env)
        self.assertEqual(code, 0, out)
        checks = {c['check']: c for c in data['checks']}
        self.assertEqual(checks['probe reviewer']['status'], 'ok')
        self.assertIn('read_file', checks['probe reviewer']['detail'])
        self.assertIn('write_file', checks['probe reviewer']['detail'])
        self.assertEqual(checks['probe implementer']['status'], 'ok')
        self.assertIn('edit_file', checks['probe implementer']['detail'])
        self.assertIn('write_file', checks['probe implementer']['detail'])
        self.assertNotIn('probe tools', checks)
        self.assertEqual(os.listdir(probe_tmp), [])

    def test_probe_failure_and_cleanup(self):
        probe_tmp = os.path.join(self.tmp.path, 'probe_tmp_fail')
        os.makedirs(probe_tmp, exist_ok=True)
        env = {'TEMP': probe_tmp, 'TMP': probe_tmp, 'TMPDIR': probe_tmp}
        code, data, out = run_script('doctor.py', ['--probe', '--quick', '--json'], self.repo,
                                     scenario='ok', extra_env=env)
        self.assertEqual(code, 1, out)
        checks = {c['check']: c for c in data['checks']}
        self.assertEqual(checks['probe reviewer']['status'], 'fail')
        self.assertIn('no read tool allowed', checks['probe reviewer']['detail'])
        self.assertIn('no write tool denied', checks['probe reviewer']['detail'])
        self.assertEqual(checks['probe implementer']['status'], 'fail')
        self.assertIn('no write tool allowed', checks['probe implementer']['detail'])
        self.assertIn('calc.py missing def sub', checks['probe implementer']['detail'])
        self.assertEqual(os.listdir(probe_tmp), [])

    def test_probe_falls_back_when_first_model_is_unavailable(self):
        probe_tmp = os.path.join(self.tmp.path, 'probe_tmp_fallback')
        os.makedirs(probe_tmp, exist_ok=True)
        env = {
            'TEMP': probe_tmp, 'TMP': probe_tmp, 'TMPDIR': probe_tmp,
            'FAKE_AGY_MODEL_SCENARIOS': 'gemini-helium-high=model_unavailable',
        }
        code, data, out = run_script('doctor.py', ['--probe', '--quick', '--json'], self.repo,
                                     scenario='probe_tools', extra_env=env)
        self.assertEqual(code, 0, out)
        checks = {c['check']: c for c in data['checks']}
        self.assertEqual(checks['probe implementer']['status'], 'ok')
        self.assertIn('model=gemini-4-hydrogen-high (skipped gemini-helium-high: model_unavailable)',
                      checks['probe implementer']['detail'])
        self.assertEqual(checks['probe reviewer']['status'], 'ok')
        self.assertIn('model=gemini-4-neon-high,', checks['probe reviewer']['detail'])
        self.assertNotIn('skipped', checks['probe reviewer']['detail'])
        self.assertEqual(os.listdir(probe_tmp), [])

    def test_probe_fails_when_every_model_is_unavailable(self):
        probe_tmp = os.path.join(self.tmp.path, 'probe_tmp_all_unavailable')
        os.makedirs(probe_tmp, exist_ok=True)
        env = {'TEMP': probe_tmp, 'TMP': probe_tmp, 'TMPDIR': probe_tmp}
        code, data, out = run_script('doctor.py', ['--probe', '--quick', '--json'], self.repo,
                                     scenario='model_unavailable', extra_env=env)
        self.assertEqual(code, 1, out)
        checks = {c['check']: c for c in data['checks']}
        self.assertEqual(checks['probe reviewer']['status'], 'fail')
        self.assertIn('kind=model_unavailable', checks['probe reviewer']['detail'])
        self.assertEqual(checks['probe implementer']['status'], 'fail')
        self.assertIn('kind=model_unavailable', checks['probe implementer']['detail'])
        self.assertIn('skipped gemini-helium-high: model_unavailable, gemini-4-hydrogen-high: model_unavailable',
                      checks['probe implementer']['detail'])
        self.assertEqual(os.listdir(probe_tmp), [])

    def test_probe_not_run_by_default_and_unknown_tool_warns(self):
        code, data, out = run_script('doctor.py', ['--quick', '--json'], self.repo)
        self.assertEqual(code, 0, out)
        names = [c['check'] for c in data['checks']]
        self.assertNotIn('probe reviewer', names)
        self.assertNotIn('probe implementer', names)

        import doctor
        import rgs_common as rc
        checks = []

        def fake_call_agy(prompt, cwd, model, mode=None, timeout_s=300, role='reviewer'):
            log_path = os.path.join(cwd, '.agents', 'rgs-guard.log')
            with open(log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'tool': 'mystery_tool', 'decision': 'deny'}) + '\n')
            return rc.AgyResult('ok', model, {'status': 'SUCCESS', 'response': 'done'})

        with mock.patch.object(rc, 'call_agy', side_effect=fake_call_agy):
            doctor.run_probes(['agy'], 'agy 1.5.28', rc.DEFAULT_PROFILE,
                              lambda n, s, d='': checks.append({'check': n, 'status': s, 'detail': d}))
        warn = next(c for c in checks if c['check'] == 'probe tools')
        self.assertEqual(warn['status'], 'warn')
        self.assertIn('mystery_tool', warn['detail'])


class PermissionRulesTest(unittest.TestCase):
    def test_path_with_spaces_is_quoted_like_the_command(self):
        import doctor
        rules = doctor.permission_rules('D:\\Claude Code\\RGS_skills\\skills\\rgs-core')
        self.assertEqual(rules[0], 'Bash(python -I "D:/Claude Code/RGS_skills/skills/rgs-core/scripts/rgs.py":*)')
        # The rule is a prefix of the command Claude runs.
        command = 'python -I "D:/Claude Code/RGS_skills/skills/rgs-core/scripts/review.py" --pr 1'
        self.assertTrue(command.startswith(rules[1][len('Bash('):-len(':*)')]))
        self.assertEqual(len(rules), 7)
        self.assertTrue(all(r.count('"') == 2 for r in rules))

    def test_path_without_spaces_is_not_quoted(self):
        import doctor
        rules = doctor.permission_rules('C:/tools/rgs-core')
        self.assertEqual(rules[0], 'Bash(python -I C:/tools/rgs-core/scripts/rgs.py:*)')
        self.assertFalse(any('"' in r for r in rules))


class DoctorFacetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir()
        self.folder = os.path.join(self.tmp.path, 'plain_dir')
        os.makedirs(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def test_facet_quick_ok(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--model', 'gemini-4-neon-high', '--quick', '--json'], self.folder)
        self.assertEqual(code, 0, out)
        checks = {c['check']: c for c in data['checks']}
        for expected in ('python', 'agy', 'model', 'agy models'):
            self.assertIn(expected, checks)
            self.assertNotEqual(checks[expected]['status'], 'fail')
        self.assertNotIn('git repo', checks)

    def test_facet_model_not_listed(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--model', 'gemini-9-x', '--quick', '--json'], self.folder)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('not listed: gemini-9-x', check['detail'])

    def test_facet_not_substring_match(self):
        env = {'FAKE_AGY_MODELS': 'gemini-4-neon-high'}
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--model', 'gemini-4-neon', '--quick', '--json'], self.folder, extra_env=env)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('not listed: gemini-4-neon', check['detail'])

    def test_facet_invalid_model_prefix(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--model', 'opus-5-5', '--quick', '--json'], self.folder)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'model')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('invalid model opus-5-5', check['detail'])
        self.assertIn('gemini-', check['detail'])

    def test_facet_missing_model(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--quick', '--json'], self.folder)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'model')
        self.assertEqual(check['status'], 'fail')
        self.assertIn('--models <M1,M2,...> is required', check['detail'])

    def test_facet_model_chain_ok(self):
        chain = 'gemini-4-neon-high,gemini-helium-xhigh,gemini-4-hydrogen-xhigh,claude-opus-5-5-high'
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--models', chain, '--quick', '--json'], self.folder)
        self.assertEqual(code, 0, out)
        checks = {c['check']: c for c in data['checks']}
        self.assertEqual(checks['model']['status'], 'ok')
        self.assertEqual(checks['agy models']['status'], 'ok')

    def test_facet_chain_with_unlisted_fallback_warns(self):
        env = {'FAKE_AGY_MODELS': 'gemini-4-neon-high;gemini-helium-xhigh;gemini-4-hydrogen-xhigh'}
        chain = 'gemini-4-neon-high,gemini-helium-xhigh,gemini-4-hydrogen-xhigh,claude-opus-5-5-high'
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--models', chain, '--quick', '--json'],
                                     self.folder, extra_env=env)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'warn')
        self.assertIn('not listed: claude-opus-5-5-high', check['detail'])

    def test_facet_chain_with_no_listed_model_fails(self):
        env = {'FAKE_AGY_MODELS': 'gemini-4-neon-high'}
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--models', 'gemini-9-x,claude-x', '--quick', '--json'],
                                     self.folder, extra_env=env)
        self.assertEqual(code, 1, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy models')
        self.assertEqual(check['status'], 'fail')

    def test_facet_with_init_and_probe_exit_2(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--init'], self.folder)
        self.assertEqual(code, 2, out)
        code_p, _, out_p = run_script('doctor.py', ['--flow', 'facet', '--probe'], self.folder)
        self.assertEqual(code_p, 2, out_p)

    def test_facet_quota_uses_usage_json(self):
        code, data, out = run_script('doctor.py', ['--flow', 'facet', '--model', 'gemini-4-neon-high', '--json'], self.folder)
        self.assertEqual(code, 0, out)
        check = next(c for c in data['checks'] if c['check'] == 'agy quota')
        self.assertEqual(check['status'], 'ok')
        self.assertIn('Gemini Models weekly 80% 5h 80%', check['detail'])


class DoctorUnitTest(unittest.TestCase):
    def test_run_command_is_known_tool(self):
        import doctor
        import rgs_common as rc
        self.assertTrue(doctor.is_known_tool('run_command'))
        checks = []

        def fake_call_agy(prompt, cwd, model, mode=None, timeout_s=300, role='reviewer'):
            log_path = os.path.join(cwd, '.agents', 'rgs-guard.log')
            with open(log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'tool': 'run_command', 'decision': 'allow'}) + '\n')
            return rc.AgyResult('ok', model, {'status': 'SUCCESS', 'response': 'done'})

        with mock.patch.object(rc, 'call_agy', side_effect=fake_call_agy):
            doctor.run_probes(['agy'], 'agy 1.5.28', rc.DEFAULT_PROFILE,
                              lambda n, s, d='': checks.append({'check': n, 'status': s, 'detail': d}))
        self.assertNotIn('probe tools', [c['check'] for c in checks])

    def test_check_agy_quota_ignores_stderr_and_handles_bad_fractions(self):
        import doctor
        valid = json.dumps({
            'status': 'SUCCESS',
            'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
                {'window': 'weekly', 'remaining_fraction': 0.8},
                {'window': '5h', 'remaining_fraction': 0.8},
            ]}]}},
        })
        with mock.patch.object(doctor, 'run_split', return_value=(0, valid, 'some progress text\n')):
            status, detail = doctor.check_agy_quota(['agy'])
        self.assertEqual(status, 'ok')
        self.assertIn('Gemini Models weekly 80% 5h 80%', detail)

        bad_frac = json.dumps({
            'status': 'SUCCESS',
            'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
                {'window': 'weekly', 'remaining_fraction': float('inf')},
                {'window': '5h'},
                {'window': 'daily', 'remaining_fraction': '0.5'},
            ]}]}},
        })
        with mock.patch.object(doctor, 'run_split', return_value=(0, bad_frac, '')):
            status, detail = doctor.check_agy_quota(['agy'])
        self.assertEqual(status, 'ok')
        self.assertIn('weekly ?', detail)
        self.assertIn('5h ?', detail)
        self.assertIn('daily ?', detail)

        for stdout in ('not json', json.dumps({'status': 'ERROR'}), json.dumps({'status': 'SUCCESS', 'command': {'data': {}}})):
            with self.subTest(stdout=stdout):
                with mock.patch.object(doctor, 'run_split', return_value=(0, stdout, '')):
                    status, detail = doctor.check_agy_quota(['agy'])
                self.assertEqual(status, 'warn')
                self.assertIn('agy usage', detail)

    def test_check_profile_models_command_failure(self):
        import doctor
        import rgs_common as rc
        with mock.patch.object(doctor, 'quiet', return_value=(1, 'boom')):
            status, detail = doctor.check_profile_models(['agy'], rc.DEFAULT_PROFILE)
        self.assertEqual(status, 'fail')
        self.assertIn('agy models failed', detail)

    def test_run_probes_repo_setup_failure_and_missing_agy(self):
        import doctor
        import rgs_common as rc
        checks = []

        def fake_git(args, cwd, check=True):
            if args and args[0] == 'commit':
                raise rc.RgsError('commit failed')
            return ''

        with mock.patch.object(rc, 'git', side_effect=fake_git), \
             mock.patch.object(rc, 'call_agy') as mock_call:
            doctor.run_probes(['agy'], 'agy 1.5.28', rc.DEFAULT_PROFILE,
                              lambda n, s, d='': checks.append({'check': n, 'status': s, 'detail': d}))
        mock_call.assert_not_called()
        by_name = {c['check']: c for c in checks}
        self.assertEqual(by_name['probe reviewer']['status'], 'fail')
        self.assertIn('probe repo setup failed', by_name['probe reviewer']['detail'])
        self.assertEqual(by_name['probe implementer']['status'], 'fail')
        self.assertIn('probe repo setup failed', by_name['probe implementer']['detail'])

        no_agy_checks = []
        doctor.run_probes(None, 'unknown', rc.DEFAULT_PROFILE,
                          lambda n, s, d='': no_agy_checks.append({'check': n, 'status': s, 'detail': d}))
        self.assertEqual(no_agy_checks, [
            {'check': 'probe reviewer', 'status': 'fail', 'detail': 'agy not found'},
            {'check': 'probe implementer', 'status': 'fail', 'detail': 'agy not found'},
        ])

    def test_run_probes_implementer_allow_commands_is_empty(self):
        import doctor
        import rgs_common as rc
        profile = copy.deepcopy(rc.DEFAULT_PROFILE)
        profile['agy']['implementer']['allow_commands'] = ['pytest -q']
        seen = {}

        def fake_call_agy(prompt, cwd, model, mode=None, timeout_s=300, role='reviewer'):
            with open(os.path.join(cwd, '.agents', 'rgs-guard.json'), encoding='utf-8') as f:
                seen[role] = json.load(f)
            return rc.AgyResult('ok', model, {'status': 'SUCCESS', 'response': 'done'})

        with mock.patch.object(rc, 'call_agy', side_effect=fake_call_agy):
            doctor.run_probes(['agy'], 'agy 1.5.28', profile, lambda n, s, d='': None)
        self.assertEqual(seen['implementer']['allow_commands'], [])


if __name__ == '__main__':
    unittest.main()
