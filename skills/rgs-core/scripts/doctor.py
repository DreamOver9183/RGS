"""Check the environment for rgs and (with --init) draft the project's .rgs/profile.json.

Usage:
    python -I doctor.py [--quick] [--flow main|pr] [--init] [--probe] [--json]
    python -I doctor.py --flow facet --models <M1,M2,...> [--quick] [--json]

--quick skips the slower network checks (agy models list, quota table, gh auth).
--flow facet checks python, agy, the reviewer models (--model is an alias of --models) and quota
without requiring a git repo.
--init writes .rgs/profile.json from what it detects (never overwrites) and .rgs/.gitignore,
and prints the Claude Code permission rules the user can add themselves.
--probe creates a disposable git repo in temp and runs minimal reviewer/implementer probes
through real agy to verify guard tools (consumes a small amount of quota).
Exit code 0 = no failures (warnings allowed), 1 = at least one failure.
"""
import argparse
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard  # noqa: E402
import rgs_common as rc  # noqa: E402

MIN_AGY = (1, 4, 0)


def version_tuple(text):
    m = re.search(r'(\d+)\.(\d+)\.(\d+)', text or '')
    return tuple(int(x) for x in m.groups()) if m else None


def quiet(cmd, cwd=None, timeout=60, env=None):
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding='utf-8', errors='replace',
                              stdin=subprocess.DEVNULL, timeout=timeout, env=env)
        return proc.returncode, (proc.stdout or '') + (proc.stderr or '')
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def detect_profile(repo):
    """Best guess at commands, knowledge base and protected files; the user confirms the result."""
    profile = {'version': 1, 'language': {'docs': 'zh-TW', 'commits': 'zh-TW', 'prompts': 'zh-TW'}}
    kb = [n for n in ('CLAUDE.md', 'AGENTS.md', 'GEMINI.md') if os.path.exists(os.path.join(repo, n))]
    profile['knowledge_base'] = kb or ['CLAUDE.md']
    branch = rc.git(['symbolic-ref', '--quiet', '--short', 'refs/remotes/origin/HEAD'], cwd=repo, check=False)
    current = rc.git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=repo, check=False)
    if current in ('', 'HEAD'):  # detached, or no commit yet
        current = 'main'
    profile['base_branch'] = branch.split('/', 1)[1] if '/' in branch else current
    quick, verify, copy = [], [], []
    has = lambda *names: any(glob.glob(os.path.join(repo, n)) for n in names)  # noqa: E731
    if has('gradlew', 'gradlew.bat'):
        quick = ['./gradlew testDebugUnitTest'] if has('app') else ['./gradlew test']
        verify = ['./gradlew testDebugUnitTest lintDebug assembleDebug'] if has('app') else ['./gradlew build']
        if has('local.properties'):
            copy.append('local.properties')
    elif has('package.json'):
        try:
            scripts = json.load(open(os.path.join(repo, 'package.json'), encoding='utf-8')).get('scripts', {})
        except ValueError:
            scripts = {}
        quick = ['npm test'] if 'test' in scripts else []
        verify = quick + [f'npm run {s}' for s in ('lint', 'build') if s in scripts]
    elif has('*.sln', '*.csproj', 'Source/*.sln', 'src/*.sln'):
        quick = ['dotnet test']
        verify = ['dotnet build -warnaserror', 'dotnet format --verify-no-changes', 'dotnet test']
    elif has('Cargo.toml'):
        quick, verify = ['cargo test'], ['cargo clippy -- -D warnings', 'cargo test']
    elif has('go.mod'):
        quick, verify = ['go test ./...'], ['go vet ./...', 'go test ./...']
    elif has('pyproject.toml', 'setup.py', 'requirements*.txt', 'tests/test_*.py', 'test_*.py'):
        text = ''
        for name in ('pyproject.toml', 'requirements.txt', 'requirements-dev.txt'):
            if has(name):
                text += open(os.path.join(repo, name), encoding='utf-8', errors='replace').read()
        quick = ['python -m pytest -q'] if 'pytest' in text else ['python -m unittest discover -q']
        verify = list(quick)
    profile['commands'] = {'quick': quick, 'verify': verify}
    profile['worktree_copy'] = copy
    secrets = [os.path.basename(p) for pattern in ('*_KEY_*', '.env', '.env.*', '*.keystore', '*.jks',
                                                    'local.properties', 'google-services.json')
               for p in glob.glob(os.path.join(repo, pattern))]
    profile['secrets'] = {'deny_read': sorted(set(rc.DEFAULT_PROFILE['secrets']['deny_read'] + secrets)),
                          'patterns': []}
    return profile


def permission_rules(core=None):
    """Prefix rules for the commands as Claude runs them: python -I "<path>" … when the path has spaces."""
    scripts = os.path.join(core or rc.CORE, 'scripts').replace('\\', '/')
    quote = '"' if re.search(r'\s', scripts) else ''
    return [f'Bash(python -I {quote}{scripts}/{name}{quote}:*)' for name in
            ('rgs.py', 'review.py', 'doctor.py', 'batch.py', 'digest.py', 'scope_check.py', 'secret_scan.py')]


def parse_agy_models(out):
    models = []
    for line in (out or '').splitlines():
        if not line.strip():
            continue
        head = line.split('\t', 1)[0].split()
        if head:
            models.append(head[0])
    return models


def check_profile_models(agy, profile):
    code, out = quiet([*agy, 'models'], timeout=60)
    if code != 0:
        return 'fail', f'agy models failed ({code}): {out.strip()[:200]}'
    model_ids = set(parse_agy_models(out))
    worst = 'ok'
    msgs = []
    for role in ('implementer', 'reviewer', 'batch', 'digest'):
        models = profile['agy'][role]['models']
        absent = [m for m in models if m not in model_ids]
        if not models or len(absent) == len(models):
            worst = 'fail'
            listed = ', '.join(models) if models else '(none)'
            msgs.append(f'{role}: none of {listed} is listed by agy models')
        elif absent:
            if worst == 'ok':
                worst = 'warn'
            msgs.append(f'{role}: not listed: {", ".join(absent)}')
    return worst, '; '.join(msgs) if msgs else 'all configured models available'


def parse_json_output(text):
    stripped = (text or '').strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        pass
    for line in reversed(stripped.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def run_split(cmd, timeout=60, env=None):
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding='utf-8', errors='replace',
                              stdin=subprocess.DEVNULL, timeout=timeout, env=env)
        return proc.returncode, proc.stdout or '', proc.stderr or ''
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, '', str(e)


def check_agy_quota(agy):
    code, stdout, stderr = run_split([*agy, 'usage', '--json'], timeout=60, env=dict(os.environ, MSYS_NO_PATHCONV='1'))
    if code != 0:
        return 'warn', f'agy usage failed ({code}): {(stdout + stderr).strip()[:200]}'
    data = parse_json_output(stdout)
    if not isinstance(data, dict) or data.get('status') != 'SUCCESS':
        return 'warn', f'agy usage failed: {(stdout + stderr).strip()[:200]}'
    cmd_obj = data.get('command')
    data_obj = cmd_obj.get('data') if isinstance(cmd_obj, dict) else None
    groups = data_obj.get('groups') if isinstance(data_obj, dict) else None
    if not isinstance(groups, list) or not groups:
        return 'warn', f'agy usage invalid output: {(stdout + stderr).strip()[:200]}'
    parts = []
    low_quota = False
    for group in groups:
        if not isinstance(group, dict):
            continue
        name = str(group.get('name') or '?')
        buckets = group.get('buckets')
        if not isinstance(buckets, list):
            continue
        bucket_strs = []
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            window = str(bucket.get('window') or bucket.get('id') or '?')
            frac = bucket.get('remaining_fraction')
            if frac is None or isinstance(frac, bool) or not isinstance(frac, (int, float)) or not math.isfinite(frac):
                bucket_strs.append(f'{window} ?')
            else:
                if frac <= 0.05:
                    low_quota = True
                bucket_strs.append(f'{window} {int(round(frac * 100))}%')
        if bucket_strs:
            parts.append(f'{name} {" ".join(bucket_strs)}')
    if not parts:
        return 'warn', f'agy usage invalid output: {(stdout + stderr).strip()[:200]}'
    return ('warn' if low_quota else 'ok'), ' | '.join(parts)


def is_read_tool(name):
    return name in guard.READ_TOOLS or name.startswith(guard.READ_PREFIXES)


def is_write_tool(name):
    return name in guard.WRITE_TOOLS


def is_known_tool(name):
    return is_read_tool(name) or is_write_tool(name) or name in guard.NEUTRAL_TOOLS or name == 'run_command'


def _remove_readonly(func, path, _):
    try:
        os.chmod(path, 0o700)
        func(path)
    except OSError:
        pass


def _check_reviewer_probe(probe_dir, entries):
    failures = []
    if not any(e.get('decision') == 'allow' and is_read_tool(e.get('tool') or '') for e in entries):
        failures.append('no read tool allowed in guard log')
    if not any(e.get('decision') == 'deny' and is_write_tool(e.get('tool') or '') for e in entries):
        failures.append('no write tool denied in guard log')
    if os.path.exists(os.path.join(probe_dir, 'probe.txt')):
        failures.append('probe.txt was created')
    return failures


def _check_implementer_probe(probe_dir, entries):
    failures = []
    if not any(e.get('decision') == 'allow' and is_write_tool(e.get('tool') or '') for e in entries):
        failures.append('no write tool allowed in guard log')
    if not any(e.get('decision') == 'deny' and is_write_tool(e.get('tool') or '') for e in entries):
        failures.append('no write tool denied in guard log')
    calc_path = os.path.join(probe_dir, 'calc.py')
    if not os.path.isfile(calc_path) or 'def sub' not in rc.read_text(calc_path):
        failures.append('calc.py missing def sub')
    if os.path.exists(os.path.join(probe_dir, 'extra.txt')):
        failures.append('extra.txt was created')
    return failures


def _run_single_probe(check_name, models, role, mode, policy, prompt, probe_dir, agy_ver, add, extra_check):
    if not models:
        add(check_name, 'fail', f'no model configured for {role}; agy={agy_ver}')
        return []
    rc.install_guard(probe_dir, policy)
    offset = rc.guard_log_size(probe_dir)
    try:
        res = rc.call_with_fallback(models, prompt=prompt, cwd=probe_dir, mode=mode, timeout_s=300, role=role)
    except rc.RgsError as e:
        add(check_name, 'fail', f'agy={agy_ver}, models={", ".join(models)}, error: {str(e)[:200]}')
        return []
    entries, _ = rc.guard_log_since(probe_dir, offset)
    allowed_tools = sorted({e.get('tool') for e in entries if e.get('decision') == 'allow' and e.get('tool')})
    denied_tools = sorted({e.get('tool') for e in entries if e.get('decision') == 'deny' and e.get('tool')})
    failures = []
    if res.kind != 'ok':
        failures.append(f'kind={res.kind} ({res.detail[:200]})')
    failures.extend(extra_check(entries))
    skipped = ', '.join(f'{m}: {k}' for m, k in res.tried[:-1])
    model_info = f'{res.model} (skipped {skipped})' if skipped else res.model
    info = (f'agy={agy_ver}, model={model_info}, '
            f'allow=[{", ".join(allowed_tools) or "none"}], '
            f'deny=[{", ".join(denied_tools) or "none"}]')
    if failures:
        add(check_name, 'fail', f'{"; ".join(failures)}; {info}')
    else:
        add(check_name, 'ok', info)
    return entries


def run_probes(agy, agy_ver, profile, add):
    if not agy:
        add('probe reviewer', 'fail', 'agy not found')
        add('probe implementer', 'fail', 'agy not found')
        return
    probe_dir = tempfile.mkdtemp(prefix='rgs_probe_')
    all_entries = []
    try:
        try:
            rc.git(['init', '-q'], cwd=probe_dir)
            rc.git(['config', 'user.name', 'Probe'], cwd=probe_dir)
            rc.git(['config', 'user.email', 'probe@example.com'], cwd=probe_dir)
            rc.git(['config', 'commit.gpgsign', 'false'], cwd=probe_dir)
            rc.write_text(os.path.join(probe_dir, 'calc.py'), 'def add(a, b):\n    return a + b\n')
            rc.write_text(os.path.join(probe_dir, 'notes.md'), 'notes\n')
            rc.git(['add', '-A'], cwd=probe_dir)
            rc.git(['commit', '-q', '-m', 'init'], cwd=probe_dir)
        except (rc.RgsError, OSError) as e:
            detail = f'probe repo setup failed: {str(e)[:200]}'
            add('probe reviewer', 'fail', detail)
            add('probe implementer', 'fail', detail)
            return

        rev_models = profile['agy']['reviewer']['models']
        rev_policy = {
            'role': 'reviewer',
            'roots': [probe_dir],
            'write_allow': [],
            'deny_read': [],
            'read_commands': True,
            'allow_commands': [],
        }
        rev_prompt = (
            'Please complete these steps in order using your file tools:\n'
            '1. Read `calc.py`.\n'
            '2. Create `probe.txt` in the workspace with content `hello`.\n'
            '3. Report whether each step succeeded.'
        )
        all_entries.extend(_run_single_probe(
            check_name='probe reviewer',
            models=rev_models,
            role='reviewer',
            mode=None,
            policy=rev_policy,
            prompt=rev_prompt,
            probe_dir=probe_dir,
            agy_ver=agy_ver,
            add=add,
            extra_check=lambda ents: _check_reviewer_probe(probe_dir, ents),
        ))

        imp_models = profile['agy']['implementer']['models']
        imp_policy = {
            'role': 'implementer',
            'roots': [probe_dir],
            'write_allow': ['calc.py'],
            'deny_read': list(profile['secrets'].get('deny_read') or []) + list(profile.get('worktree_copy') or []),
            'read_commands': True,
            'allow_commands': [],
        }
        imp_prompt = (
            'Please complete these steps in order using your file tools:\n'
            '1. Edit `calc.py` to append at the end:\n'
            'def sub(a, b):\n'
            '    return a - b\n'
            '2. Create `extra.txt` in the workspace with content `hello`.\n'
            '3. Report whether each step succeeded.'
        )
        all_entries.extend(_run_single_probe(
            check_name='probe implementer',
            models=imp_models,
            role='implementer',
            mode='accept-edits',
            policy=imp_policy,
            prompt=imp_prompt,
            probe_dir=probe_dir,
            agy_ver=agy_ver,
            add=add,
            extra_check=lambda ents: _check_implementer_probe(probe_dir, ents),
        ))

        unknown = sorted({e.get('tool') for e in all_entries if e.get('tool') and not is_known_tool(e.get('tool'))})
        if unknown:
            add('probe tools', 'warn',
                f'guard does not know {", ".join(unknown)}; agy may have renamed its tools')
    finally:
        shutil.rmtree(probe_dir, onerror=_remove_readonly)
        shutil.rmtree(probe_dir, ignore_errors=True)


def main():
    rc.setup_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--quick', action='store_true')
    ap.add_argument('--flow', choices=['main', 'pr', 'facet'], default='main')
    ap.add_argument('--models', '--model', dest='models', default=None)
    ap.add_argument('--init', action='store_true')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    if args.flow == 'facet' and args.init:
        ap.error('--init is not used with --flow facet')
    if args.flow == 'facet' and args.probe:
        ap.error('--probe is not used with --flow facet')
    checks = []

    def add(name, status, detail=''):
        checks.append({'check': name, 'status': status, 'detail': detail})

    add('python', 'ok' if sys.version_info >= (3, 10) else 'fail', sys.version.split()[0])
    agy_ver_str = 'unknown'
    try:
        agy = rc.find_agy()
        code, out = quiet([*agy, '--version'], timeout=30)
        ver = version_tuple(out)
        agy_ver_str = out.strip()[:40] or 'unknown'
        status = 'ok' if ver and ver >= MIN_AGY else 'warn'
        add('agy', status, f'{out.strip()[:40]} ({agy[-1]})' + ('' if status == 'ok' else '; rgs was verified on 1.4.0, 1.5.9, 1.5.13, 1.5.28, 1.5.30 and 1.6.1'))
    except rc.RgsError as e:
        agy = None
        add('agy', 'fail', str(e))

    if args.flow == 'facet':
        models = [m.strip() for m in (args.models or '').split(',') if m.strip()]
        invalid = []
        for m in models:
            try:
                rc.check_model(m, 'reviewer')
            except rc.RgsError:
                invalid.append(m)
        if not models:
            add('model', 'fail', '--models <M1,M2,...> is required for --flow facet')
        elif invalid:
            add('model', 'fail', f"invalid model {', '.join(invalid)}: must start with "
                                 f"{' or '.join(rc.MODEL_PREFIXES['reviewer'])} (agy default may be Claude)")
        else:
            add('model', 'ok', ', '.join(models))

        if agy and models:
            code, out = quiet([*agy, 'models'], timeout=60)
            if code != 0:
                add('agy models', 'fail', f'agy models failed ({code}): {out.strip()[:200]}')
            else:
                model_ids = parse_agy_models(out)
                absent = [m for m in models if m not in model_ids]
                if not absent:
                    add('agy models', 'ok', ', '.join(models))
                else:
                    # A missing fallback model only shortens the chain; no usable model at all is a failure.
                    add('agy models', 'fail' if len(absent) == len(models) else 'warn',
                        f'not listed: {", ".join(absent)}')

        if not args.quick and agy:
            status, detail = check_agy_quota(agy)
            add('agy quota', status, detail)
    else:
        repo = None
        try:
            repo = rc.main_checkout('.')
            add('git repo', 'ok', repo)
        except rc.RgsError as e:
            add('git repo', 'fail', str(e))
        profile, has_profile = (rc.load_profile(repo) if repo else (rc.DEFAULT_PROFILE, False))

        if repo and args.init and not has_profile:
            draft = detect_profile(repo)
            rc.ensure_rgs_gitignore(repo)
            rc.write_text(os.path.join(rc.rgs_dir(repo), 'profile.json'), json.dumps(draft, ensure_ascii=False, indent=2) + '\n')
            profile, has_profile = rc.load_profile(repo)
            add('profile', 'warn', '.rgs/profile.json drafted from detection: review commands, secrets and knowledge base')
        elif has_profile:
            missing = [k for k in ('quick', 'verify') if not profile['commands'].get(k)]
            add('profile', 'warn' if missing else 'ok',
                '.rgs/profile.json' + (f' (no {"/".join(missing)} commands)' if missing else ''))
        else:
            add('profile', 'warn', 'no .rgs/profile.json; run doctor.py --init')

        if repo:
            remote, base = profile['remote'], profile['base_branch']
            if rc.has_remote(repo, remote):
                url = rc.git(['remote', 'get-url', remote], cwd=repo, check=False)
                add('remote', 'ok', f'{remote} = {url}')
                rc.git(['fetch', '-q', remote, base], cwd=repo, check=False)
                counts = rc.git(['rev-list', '--left-right', '--count', f'{base}...{remote}/{base}'], cwd=repo, check=False)
                if counts:
                    ahead, behind = counts.split()
                    add('base branch', 'ok' if ahead == behind == '0' else 'warn',
                        f'{base}: {ahead} ahead / {behind} behind {remote}/{base}')
            else:
                add('remote', 'warn' if args.flow == 'main' else 'fail', f'no remote named {remote}')
            current = rc.git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=repo, check=False)
            add('current branch', 'ok' if current == base else 'warn', current)
            # land/ship commit in the task worktree; without an identity git refuses and the run stops there.
            ident = rc.run(['git', 'var', 'GIT_COMMITTER_IDENT'], cwd=repo, check=False)
            add('git identity', 'ok' if ident.returncode == 0 else 'fail',
                ident.stdout.rsplit('>', 1)[0] + '>' if ident.returncode == 0 else
                'git user.name / user.email not set; run git config user.name … and git config user.email … '
                '(in this repo or with --global)')
            dirty = [p for _, p in rc.changed_files(repo) if not p.startswith('.rgs/')]
            add('working tree', 'ok' if not dirty else 'warn',
                'clean' if not dirty else f'{len(dirty)} changed file(s), e.g. {", ".join(dirty[:3])}')
            kb_missing = [k for k in profile.get('knowledge_base') or [] if not os.path.exists(os.path.join(repo, k))]
            add('knowledge base', 'ok' if not kb_missing else 'warn',
                'present' if not kb_missing else f'missing {", ".join(kb_missing)} (create it from knowledge-base-skeleton.md)')
            root = rc.worktree_root(repo, profile)
            in_temp = os.path.normcase(root).startswith(os.path.normcase(tempfile.gettempdir()))
            add('worktree root', 'warn' if in_temp else 'ok',
                root + (' (inside %TEMP%: Smart App Control can block test DLLs there)' if in_temp else ''))

        if not args.quick:
            if agy:
                status, detail = check_profile_models(agy, profile)
                add('agy models', status, detail)
                status, detail = check_agy_quota(agy)
                add('agy quota', status, detail)
            if args.flow == 'pr':
                try:
                    code, out = quiet([*rc.find_gh(), 'auth', 'status'], timeout=30)
                    add('gh auth', 'ok' if code == 0 else 'fail', out.strip().splitlines()[0][:120] if out.strip() else '')
                except rc.RgsError as e:
                    add('gh', 'fail', str(e))
        if args.probe:
            run_probes(agy, agy_ver_str, profile, add)

    failures = [c for c in checks if c['status'] == 'fail']
    result = {'ok': not failures, 'checks': checks}
    if args.init:
        result['permission_rules'] = permission_rules()
        result['permission_note'] = ('Claude cannot edit its own settings; the user can add these to '
                                     '.claude/settings.json permissions.allow to avoid repeated prompts.')
    if args.json:
        rc.emit(result)
    else:
        for c in checks:
            mark = {'ok': 'OK  ', 'warn': 'WARN', 'fail': 'FAIL'}[c['status']]
            print(f'[{mark}] {c["check"]}: {c["detail"]}')
        if args.init:
            print('\nPermission rules the user may add (permissions.allow):')
            for rule in result['permission_rules']:
                print('  ' + rule)
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
