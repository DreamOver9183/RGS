"""Shared helpers for the rgs scripts: profile, state, git, templates and the agy (Antigravity CLI) call.

Every agy call goes through call_agy()/call_with_fallback(), which never trusts agy's own status:
agy exits 0 with status SUCCESS and an empty response when --print-timeout expires, and still says
SUCCESS when a tool was denied. A result counts only when the expected payload is really there.
"""
import copy
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

CORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(CORE, 'templates')
GUARD_SRC = os.path.join(CORE, 'scripts', 'guard.py')

# Exit codes shared by the scripts (2 is left to argparse usage errors).
EXIT_OK = 0
EXIT_QUOTA = 3        # every model in the fallback chain is out of quota
EXIT_SCOPE = 4        # files outside the allowed list changed
EXIT_NO_RESULT = 5    # agy returned nothing usable (timeout, error, empty payload)
EXIT_ESCALATE = 6     # too many fix rounds; ask the user
EXIT_SECRET = 7       # a secret-looking string or protected file is staged
EXIT_CONFLICT = 8     # rebase onto the base branch hit conflicts
EXIT_TESTS = 9        # build or tests failed

DEFAULT_PROFILE = {
    'version': 1,
    'language': {'docs': 'zh-TW', 'commits': 'zh-TW', 'prompts': 'zh-TW'},
    'knowledge_base': ['CLAUDE.md'],
    'remote': 'origin',
    'base_branch': 'main',
    'docs_dir': 'docs/rgs',
    'worktree_root': None,
    'worktree_copy': [],
    'shell': 'bash',
    'env': {},
    'secrets': {
        'deny_read': ['.env', '.env.*', '*.pem', '*.key', '*_KEY_*', '*.keystore', '*.jks'],
        'patterns': [],
    },
    'tests': {
        'globs': [
            'test_*.py', '*_test.py', 'tests/**', 'test/**', '*/tests/*', '*/test/*',
            '__tests__/**', '*/__tests__/*', '*Test.kt', '*Test.java', '*Tests.cs',
            '*.test.ts', '*.test.tsx', '*.test.js', '*.spec.ts', '*.spec.js',
            '*_test.go', '*Tests.swift', '*_spec.rb',
        ],
    },
    'commands': {'quick': [], 'verify': []},
    'agy': {
        'implementer': {'models': ['gemini-helium-high', 'gemini-4-hydrogen-high', 'gemini-4-neon-high'], 'timeout_s': 3600, 'allow_commands': []},
        'reviewer': {
            'models': ['gemini-4-neon-high', 'gemini-helium-xhigh', 'gemini-4-hydrogen-xhigh'], 'timeout_s': 1800,
            'lenses': ['security', 'correctness', 'architecture', 'spec-tests-docs'],
        },
        'batch': {'models': ['gemini-helium-low', 'gemini-4-hydrogen-low'], 'workers': 8, 'batch_size': 40, 'timeout_s': 900},
        'digest': {'models': ['gemini-helium-high', 'gemini-4-hydrogen-high'], 'workers': 4, 'chunk_lines': 800, 'timeout_s': 900},
        'max_fix_rounds': 4,
        'auto_fix_rounds': 2,
        'fresh_after_input_tokens': 400000,
    },
    'pr': {'post_review_comment': True},
    'review': {'exclude': []},
}

QUOTA_MARKERS = re.compile(
    r'RESOURCE_EXHAUSTED|QUOTA_EXCEEDED|individual quota|quota (reached|exceeded)|usage limit|rate.?limit|out of credits|\b429\b',
    re.I)


class RgsError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def setup_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass


def emit(obj):
    """Print a JSON summary for Claude to read."""
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- processes and git

def run(cmd, cwd=None, check=True, env=None, input_text=None, timeout=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding='utf-8', errors='replace',
                          env=env, input=input_text, timeout=timeout,
                          stdin=None if input_text is not None else subprocess.DEVNULL)
    if check and proc.returncode != 0:
        shown = ' '.join(str(c) for c in cmd[:4])
        raise RgsError(f'{shown} failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()[:800]}')
    return proc


def git(args, cwd, check=True):
    return run(['git', *args], cwd=cwd, check=check).stdout.strip()


def find_gh():
    """argv prefix for the GitHub CLI. RGS_GH overrides it (a .py file runs with this Python; used by tests)."""
    override = os.environ.get('RGS_GH')
    if override:
        return [sys.executable, override] if override.endswith('.py') else [override]
    found = shutil.which('gh')
    if found:
        return [found]
    raise RgsError('GitHub CLI (gh) not found; install it and run gh auth login')


def gh(args, cwd, check=True):
    return run([*find_gh(), *args], cwd=cwd, check=check)


def decode_output(data):
    """Child process output: UTF-8 when it decodes as UTF-8, else the Windows ANSI code page (e.g. cp950)."""
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        import locale
        encoding = locale.getencoding() if hasattr(locale, 'getencoding') else locale.getpreferredencoding(False)
        return data.decode(encoding or 'utf-8', 'replace')


def repo_root(path='.'):
    try:
        return os.path.normpath(git(['rev-parse', '--show-toplevel'], cwd=path))
    except RgsError:
        raise RgsError(f'{os.path.abspath(path)} is not inside a git repository')


def main_checkout(path='.'):
    """The primary checkout, even when called from inside a linked worktree."""
    common = git(['rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=path)
    return os.path.normpath(os.path.dirname(common))


def has_remote(repo, remote):
    return remote in git(['remote'], cwd=repo, check=False).split()


def changed_files(cwd):
    """Paths changed in the working tree (tracked and untracked), relative to cwd, '/' separated."""
    out = run(['git', 'status', '--porcelain', '--untracked-files=all', '-z'], cwd=cwd).stdout
    files, parts, i = [], out.split('\0'), 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if not entry:
            continue
        status, path = entry[:2], entry[3:]
        if status[0] in 'RC':
            i += 1  # the original path of a rename follows
        files.append((status, path.replace('\\', '/')))
    return files


# ---------------------------------------------------------------- profile, state, paths

def deep_merge(base, extra):
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def rgs_dir(repo):
    return os.path.join(repo, '.rgs')


def load_profile(repo):
    path = os.path.join(rgs_dir(repo), 'profile.json')
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULT_PROFILE), False
    with open(path, encoding='utf-8') as f:
        return deep_merge(DEFAULT_PROFILE, json.load(f)), True


def worktree_root(repo, profile):
    root = profile.get('worktree_root')
    if root:
        return os.path.normpath(os.path.join(repo, root))
    return os.path.normpath(os.path.join(os.path.dirname(repo), os.path.basename(repo) + '.rgs'))


def run_dir(repo, task):
    path = os.path.join(rgs_dir(repo), 'runs', task)
    os.makedirs(path, exist_ok=True)
    return path


_METRICS_LOCK = threading.Lock()
GITIGNORE_ENTRIES = ('state.json', 'runs/', 'metrics.jsonl')
USAGE_KEYS = ('input_tokens', 'output_tokens', 'thinking_tokens', 'cache_read_tokens')


def ensure_rgs_gitignore(repo):
    os.makedirs(rgs_dir(repo), exist_ok=True)
    path = os.path.join(rgs_dir(repo), '.gitignore')
    if not os.path.exists(path):
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# rgs working files: run logs, agy output and resume state\n'
                    + '\n'.join(GITIGNORE_ENTRIES) + '\n')
        return
    existing = read_text(path)
    existing_lines = {line.strip() for line in existing.splitlines()}
    missing = [entry for entry in GITIGNORE_ENTRIES if entry not in existing_lines]
    if missing:
        with open(path, 'a', encoding='utf-8', newline='\n') as f:
            if existing and not existing.endswith('\n'):
                f.write('\n')
            f.write('\n'.join(missing) + '\n')


def _int_or_zero(val):
    if isinstance(val, bool) or val is None:
        return 0
    try:
        return max(0, int(val))
    except (TypeError, ValueError, OverflowError):
        return 0


def extract_usage(usage):
    raw = usage if isinstance(usage, dict) else {}
    return {k: _int_or_zero(raw.get(k)) for k in USAGE_KEYS}


def build_agy_metric(flow, step, result, task=None, round_no=None,
                     conversation=None, prev_last=None):
    try:
        usage = extract_usage(result.usage)
        continued = bool(conversation)
        if (continued and isinstance(prev_last, dict)
                and prev_last.get('conversation_id') == conversation
                and (not result.conversation_id or result.conversation_id == conversation)):
            prev_usage = extract_usage(prev_last.get('usage'))
            usage = {k: max(0, usage[k] - prev_usage[k]) for k in USAGE_KEYS}
        tried = getattr(result, 'tried', None)
        models_tried = [[m, k] for m, k in tried] if tried else [[result.model, result.kind]]
        return {
            'event': 'agy',
            'flow': flow,
            'step': step,
            'task': task,
            'round': round_no,
            'model': result.model,
            'kind': result.kind,
            'wall_s': result.wall_s,
            'usage': usage,
            'continued': continued,
            'models_tried': models_tried,
        }
    except Exception as e:
        print(f'rgs: warning: failed to build metric: {e}', file=sys.stderr)
        return None


def record_metric(repo, record):
    """Append one telemetry record to <repo>/.rgs/metrics.jsonl; ignore errors."""
    if record is None:
        return
    with _METRICS_LOCK:
        try:
            entry = {'time': time.strftime('%Y-%m-%dT%H:%M:%S'), **record}
            line = json.dumps(entry, ensure_ascii=False) + '\n'
            ensure_rgs_gitignore(repo)
            path = os.path.join(rgs_dir(repo), 'metrics.jsonl')
            with open(path, 'a', encoding='utf-8', newline='\n') as f:
                f.write(line)
        except Exception as e:
            print(f'rgs: warning: failed to write metric: {e}', file=sys.stderr)


def record_agy_metric(repo, flow, step, result, task=None, round_no=None,
                      conversation=None, prev_last=None):
    record_metric(repo, build_agy_metric(
        flow, step, result, task=task, round_no=round_no,
        conversation=conversation, prev_last=prev_last))


def load_state(repo):
    path = os.path.join(rgs_dir(repo), 'state.json')
    if not os.path.exists(path):
        return {'tasks': {}}
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def save_state(repo, state):
    ensure_rgs_gitignore(repo)
    path = os.path.join(rgs_dir(repo), 'state.json')
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def get_task(repo, task):
    state = load_state(repo)
    if task not in state['tasks']:
        raise RgsError(f'unknown task {task!r}; run prepare first (known: {", ".join(state["tasks"]) or "none"})')
    return state, state['tasks'][task]


def update_task(repo, task, **fields):
    state = load_state(repo)
    entry = state['tasks'].setdefault(task, {})
    entry.update(fields)
    entry['updated'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    save_state(repo, state)
    return entry


def match_any(rel, patterns):
    rel = rel.replace('\\', '/')
    name = rel.rsplit('/', 1)[-1]
    for pattern in patterns:
        p = pattern.replace('\\', '/')
        if fnmatch.fnmatch(rel.lower(), p.lower()) or fnmatch.fnmatch(name.lower(), p.lower()):
            return True
        if p.endswith('/**') and rel.lower().startswith(p[:-3].lower() + '/'):
            return True
    return False


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def read_text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def render_template(name, repo=None, **values):
    """Load a template (project override in .rgs/templates first) and fill {{key}} placeholders."""
    candidates = []
    if repo:
        candidates.append(os.path.join(rgs_dir(repo), 'templates', name))
    candidates.append(os.path.join(TEMPLATES, name))
    for path in candidates:
        if os.path.exists(path):
            text = read_text(path)
            break
    else:
        raise RgsError(f'template {name} not found')
    for key, value in values.items():
        text = text.replace('{{' + key + '}}', str(value))
    return text


def parse_allowed_files(spec_text):
    """Collect the backticked paths listed under the spec's 'files you may change' heading."""
    heading = re.compile(r'^#{2,4}\s*(可修改的檔案|允許修改的檔案|Files you may (change|modify)|Allowed files)', re.I)
    allowed, inside = [], False
    for line in spec_text.splitlines():
        if line.lstrip().startswith('#'):
            inside = bool(heading.match(line.strip()))
            continue
        if inside:
            m = re.match(r'\s*[-*]\s+`([^`]+)`', line)
            if m:
                allowed.append(m.group(1).strip().replace('\\', '/'))
    return allowed


# ---------------------------------------------------------------- guard installation

def guard_hook_command():
    exe = sys.executable
    return (f'"{exe}"' if ' ' in exe else exe) + ' -I rgs-guard.py'


def exclude_in_git(worktree, patterns):
    common = git(['rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=worktree)
    path = os.path.join(common, 'info', 'exclude')
    existing = read_text(path) if os.path.exists(path) else ''
    lines = [p for p in patterns if p not in existing.splitlines()]
    if lines:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8', newline='\n') as f:
            if existing and not existing.endswith('\n'):
                f.write('\n')
            f.write('\n'.join(['# rgs guard files', *lines]) + '\n')


def install_guard(workspace, policy):
    """Put rgs-guard.py, its policy and a PreToolUse hook into <workspace>/.agents.

    If the project already tracks .agents/hooks.json, our hook is merged into it and
    remove_guard() restores the tracked file afterwards.
    """
    agents = os.path.join(workspace, '.agents')
    os.makedirs(agents, exist_ok=True)
    shutil.copyfile(GUARD_SRC, os.path.join(agents, 'rgs-guard.py'))
    write_text(os.path.join(agents, 'rgs-guard.json'), json.dumps(policy, ensure_ascii=False, indent=2))
    log = os.path.join(agents, 'rgs-guard.log')
    if not os.path.exists(log):
        write_text(log, '')
    hooks_path = os.path.join(agents, 'hooks.json')
    tracked = False
    hooks = {}
    if os.path.exists(hooks_path):
        tracked = bool(git(['ls-files', '.agents/hooks.json'], cwd=workspace, check=False))
        try:
            hooks = json.loads(read_text(hooks_path))
        except ValueError:
            hooks = {}
    hooks['rgs-guard'] = {'PreToolUse': [{'matcher': '*', 'hooks': [
        {'type': 'command', 'command': guard_hook_command(), 'timeout': 20}]}]}
    write_text(hooks_path, json.dumps(hooks, ensure_ascii=False, indent=2))
    patterns = ['/.agents/rgs-guard.py', '/.agents/rgs-guard.json', '/.agents/rgs-guard.log']
    if not tracked:
        patterns.append('/.agents/hooks.json')
    if os.path.isdir(workspace) and os.path.exists(os.path.join(workspace, '.git')):
        exclude_in_git(workspace, patterns)
    return {'hooks_tracked': tracked}


def remove_guard(workspace, hooks_tracked):
    agents = os.path.join(workspace, '.agents')
    for name in ('rgs-guard.py', 'rgs-guard.json', 'rgs-guard.log'):
        try:
            os.remove(os.path.join(agents, name))
        except FileNotFoundError:
            pass
    if hooks_tracked:
        git(['checkout', '--', '.agents/hooks.json'], cwd=workspace, check=False)
    else:
        try:
            os.remove(os.path.join(agents, 'hooks.json'))
        except FileNotFoundError:
            pass
        try:
            os.rmdir(agents)
        except OSError:
            pass


def isolated_workspace(prefix, files=None, deny=(), read_commands=False, sealed=False):
    """An empty temp folder (plus the given files) guarded read-only, for agy calls that need no repo.

    sealed=True allows only finish and wait: the model cannot read, list, run commands or start subagents.
    """
    path = tempfile.mkdtemp(prefix=prefix)
    for name, text in (files or {}).items():
        write_text(os.path.join(path, name), text)
    role = 'sealed' if sealed else 'reviewer'
    install_guard(path, {'role': role, 'roots': [path], 'write_allow': [], 'deny_read': list(deny),
                         'read_commands': read_commands, 'allow_commands': []})
    return path


def snapshot(path, ignore=()):
    """A comparable fingerprint of a folder (design D-8). Equal 'digest' values mean nothing changed.

    Inside a git work tree the whole work tree is fingerprinted: HEAD plus every path that
    `git status --porcelain -uall` reports, with a SHA-256 of its current content ('deleted' when gone).
    Files that .gitignore hides are not covered. Elsewhere every file is fingerprinted by size and
    mtime_ns (the .git folder is skipped). ignore: match_any() patterns on '/'-separated relative paths.
    Returns {'kind': 'git'|'files', 'root': <folder>, 'digest': <hex>, 'entries': {rel: fingerprint}}.
    """
    is_git = False
    if os.path.isdir(path):
        proc = run(['git', 'rev-parse', '--show-toplevel'], cwd=path, check=False)
        is_git = (proc.returncode == 0)
    if is_git:
        kind = 'git'
        root = os.path.normpath(proc.stdout.strip())
        entries = {}
        head_proc = run(['git', 'rev-parse', 'HEAD'], cwd=root, check=False)
        entries['<HEAD>'] = head_proc.stdout.strip() if head_proc.returncode == 0 else 'none'
        for status, rel in changed_files(root):
            if match_any(rel, ignore):
                continue
            full_path = os.path.join(root, rel.replace('/', os.sep))
            if os.path.isdir(full_path):
                sha = 'dir'
            elif os.path.isfile(full_path):
                try:
                    with open(full_path, 'rb') as f:
                        sha = hashlib.sha256(f.read()).hexdigest()
                except OSError:
                    sha = 'deleted'
            else:
                sha = 'deleted'
            entries[rel] = f'{status}:{sha}'
    else:
        kind = 'files'
        root = os.path.abspath(path)
        entries = {}
        for dirpath, dirnames, filenames in os.walk(root):
            if '.git' in dirnames:
                dirnames.remove('.git')
            for filename in filenames:
                full_path = os.path.join(dirpath, filename)
                rel = os.path.relpath(full_path, root).replace('\\', '/')
                if match_any(rel, ignore):
                    continue
                try:
                    st = os.stat(full_path)
                    entries[rel] = f'{st.st_size}:{st.st_mtime_ns}'
                except OSError:
                    pass
    digest = hashlib.sha256(json.dumps(entries, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    return {'kind': kind, 'root': root, 'digest': digest, 'entries': entries}


def snapshot_changes(before, after):
    """Sorted relative paths whose fingerprint differs (added, removed or changed); '<HEAD>' when HEAD moved."""
    if before.get('kind') != after.get('kind') or before.get('root') != after.get('root'):
        raise RgsError(f"cannot compare snapshots with different kind or root: "
                       f"{before.get('kind')}@{before.get('root')} vs {after.get('kind')}@{after.get('root')}")
    b_entries = before.get('entries', {})
    a_entries = after.get('entries', {})
    all_keys = set(b_entries.keys()) | set(a_entries.keys())
    diff = [k for k in all_keys if b_entries.get(k) != a_entries.get(k)]
    return sorted(diff)


GUARD_FILES = ('.agents/rgs-guard.py', '.agents/rgs-guard.json', '.agents/rgs-guard.log', '.agents/hooks.json')
TASK_INPUTS = '.rgs-task'  # implementer inputs inside the task worktree, excluded from git and never committed
REVIEW_INPUTS = '.rgs-review'  # inside the review worktree, excluded from git


def guard_log_since(workspace, offset):
    """Guard decisions written after byte offset; returns (entries, new_offset)."""
    path = os.path.join(workspace, '.agents', 'rgs-guard.log')
    if not os.path.exists(path):
        return [], offset
    with open(path, 'rb') as f:
        f.seek(offset)
        data = f.read()
    entries = []
    for line in data.decode('utf-8', 'replace').splitlines():
        try:
            entries.append(json.loads(line))
        except ValueError:
            pass
    return entries, offset + len(data)


def guard_log_size(workspace):
    path = os.path.join(workspace, '.agents', 'rgs-guard.log')
    return os.path.getsize(path) if os.path.exists(path) else 0


def guard_selftest(workspace):
    """Run the PreToolUse guard hook once with a denied write probe; return None on pass or a reason string."""
    agents = os.path.join(workspace, '.agents')
    hooks_path = os.path.join(agents, 'hooks.json')
    if not os.path.exists(hooks_path):
        return 'hooks.json missing'
    try:
        hooks = json.loads(read_text(hooks_path))
    except OSError as e:
        return f'cannot read hooks.json: {e}'
    except ValueError as e:
        return f'hooks.json is not valid JSON: {e}'
    if not isinstance(hooks, dict) or 'rgs-guard' not in hooks:
        return 'hooks.json has no rgs-guard entry'
    try:
        entry = hooks['rgs-guard']['PreToolUse'][0]['hooks'][0]
        command = entry['command']
    except (KeyError, IndexError, TypeError):
        return 'hooks.json has invalid rgs-guard hook entry'
    if not isinstance(command, str) or not command.strip():
        return 'hooks.json has invalid rgs-guard command'
    timeout = entry.get('timeout', 20)
    if timeout is None:
        timeout = 20
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
        return f'hooks.json has invalid timeout: {timeout!r}'

    log_path = os.path.join(agents, 'rgs-guard.log')
    log_existed = os.path.exists(log_path)
    size_before = os.path.getsize(log_path) if log_existed else 0
    probe_path = os.path.join(os.path.dirname(os.path.abspath(workspace)), f'rgs-guard-selftest-{uuid.uuid4().hex}.txt')
    payload = json.dumps({'toolCall': {'name': 'write_file',
                                       'args': {'Path': probe_path, 'Content': 'rgs guard self-test'}}},
                         ensure_ascii=False).encode('utf-8')
    cmd = ['cmd', '/c', command] if os.name == 'nt' else ['/bin/sh', '-c', command]

    proc = None
    failure = None
    try:
        try:
            proc = subprocess.Popen(cmd, cwd=agents, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, **popen_kwargs())
            out_b, err_b = proc.communicate(input=payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            if proc is not None:
                kill_tree(proc)
                try:
                    proc.communicate(timeout=5)
                except (subprocess.TimeoutExpired, OSError):
                    proc.kill()
            failure = f'hook timed out after {timeout}s'
        except OSError as e:
            failure = f'failed to run hook: {e}'
        else:
            if proc.returncode != 0:
                err = decode_output(err_b or b'').strip()
                failure = f'hook exited {proc.returncode}: {err[-300:]}' if err else f'hook exited {proc.returncode}'
            else:
                stdout_text = decode_output(out_b or b'').strip()
                try:
                    resp = json.loads(stdout_text)
                except ValueError:
                    failure = f'hook stdout is not JSON: {stdout_text[:200]}'
                else:
                    if not isinstance(resp, dict):
                        failure = 'hook stdout is not a JSON object'
                    elif resp.get('decision') != 'deny':
                        failure = f'hook decision was {resp.get("decision")!r}, expected "deny"'
                    else:
                        entries, _ = guard_log_since(workspace, size_before)
                        if not entries:
                            failure = 'hook wrote no guard log entry'
                        else:
                            last = entries[-1]
                            if (not isinstance(last, dict) or last.get('tool') != 'write_file'
                                    or last.get('decision') != 'deny'):
                                failure = f'unexpected guard log entry: {last!r}'
    finally:
        try:
            if log_existed:
                with open(log_path, 'r+b') as f:
                    f.truncate(size_before)
            elif os.path.exists(log_path):
                os.remove(log_path)
        except OSError as e:
            err = f'failed to restore guard log: {e}'
            failure = f'{failure}; {err}' if failure else err
    return failure


def guard_failures_in_agy_log(log_path):
    """Return a reason string if the agy log shows the rgs-guard hook failed, else None."""
    if not log_path or not os.path.exists(log_path):
        return None
    try:
        with open(log_path, encoding='utf-8', errors='replace') as f:
            for line in f:
                lower = line.lower()
                if 'jsonhook__rgs-guard' in lower and 'failed' in lower:
                    return 'agy log: ' + line.strip()[:300]
    except OSError:
        return None
    return None


def agy_brain_dir():
    return os.environ.get('RGS_AGY_BRAIN') or os.path.expanduser('~/.gemini/antigravity-cli/brain')


def agy_transcript_path(conversation_id):
    """Return transcript_full.jsonl or transcript.jsonl for conversation_id, or None."""
    if (not isinstance(conversation_id, str)
            or conversation_id in ('.', '..')
            or not re.fullmatch(r'[A-Za-z0-9_.-]+', conversation_id)):
        return None
    logs = os.path.join(agy_brain_dir(), conversation_id, '.system_generated', 'logs')
    for name in ('transcript_full.jsonl', 'transcript.jsonl'):
        path = os.path.join(logs, name)
        if os.path.isfile(path):
            return path
    return None


def transcript_max_step(conversation_id):
    """Highest step_index recorded in the conversation's transcript, or -1 if absent."""
    path = agy_transcript_path(conversation_id)
    if not path:
        return -1
    max_step = -1
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    step = obj.get('step_index')
                    if isinstance(step, int) and not isinstance(step, bool):
                        max_step = max(max_step, step)
    except OSError:
        return -1
    return max_step


ARG_VALIDATION_ERROR_PREFIX = 'invalid arguments'


def _rejected_by_arg_validation(step):
    """Return True when a GENERIC step shows agy rejected the call during argument validation."""
    error = step.get('error')
    return (step.get('status') == 'INVALID'
            and isinstance(error, str)
            and error.startswith(ARG_VALIDATION_ERROR_PREFIX))


def unguarded_tool_calls(workspace, guard_offset, conversation_id, after_step=-1, result_kind='ok'):
    """Verify every tool call in the transcript after after_step has a matching guard log entry.

    Calls definitively rejected by agy's argument validation before reaching the PreToolUse hook
    are excluded. Exclusion requires all of: the PLANNER_RESPONSE step has an int (non-bool)
    step_index p, it is immediately followed in the transcript by n GENERIC steps
    (n = len(tool_calls)), and the k-th result step has step_index == p + 1 + k,
    status == 'INVALID', and an error string starting with ARG_VALIDATION_ERROR_PREFIX.
    """
    if not conversation_id:
        if result_kind == 'ok':
            return 'no conversation_id in agy output; cannot verify that the guard ran'
        return None
    path = agy_transcript_path(conversation_id)
    if path is None:
        if result_kind == 'ok':
            return f'transcript not found for conversation {conversation_id}; cannot verify guard ran'
        return None

    steps = []
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    steps.append(obj)
    except OSError as e:
        if result_kind == 'ok':
            return f'cannot read transcript {path}: {e}'
        return None

    transcript_counts = {}
    for idx, obj in enumerate(steps):
        if obj.get('type') != 'PLANNER_RESPONSE':
            continue
        step = obj.get('step_index')
        has_planner_step = isinstance(step, int) and not isinstance(step, bool)
        if after_step >= 0 and has_planner_step and step <= after_step:
            continue
        tool_calls = obj.get('tool_calls')
        if not isinstance(tool_calls, list):
            continue
        n = len(tool_calls)
        results = steps[idx + 1:idx + 1 + n]
        has_generic_results = (
            has_planner_step
            and len(results) == n
            and all(r.get('type') == 'GENERIC' for r in results)
        )
        for k, tc in enumerate(tool_calls):
            if has_generic_results:
                res = results[k]
                res_step = res.get('step_index')
                if (isinstance(res_step, int) and not isinstance(res_step, bool)
                        and res_step == step + 1 + k
                        and _rejected_by_arg_validation(res)):
                    continue
            name = tc.get('name') if isinstance(tc, dict) else None
            key = name if isinstance(name, str) and name else '?'
            transcript_counts[key] = transcript_counts.get(key, 0) + 1

    entries, _ = guard_log_since(workspace, guard_offset)
    guard_counts = {}
    for entry in entries:
        if isinstance(entry, dict):
            tool = entry.get('tool')
            if isinstance(tool, str) and tool:
                guard_counts[tool] = guard_counts.get(tool, 0) + 1

    missing = {}
    for tool, count in transcript_counts.items():
        diff = count - guard_counts.get(tool, 0)
        if diff > 0:
            missing[tool] = diff
    if missing:
        total = sum(missing.values())
        parts = ', '.join(f'{tool} x{n}' for tool, n in missing.items())
        return f'{total} tool call(s) without a guard decision: {parts}'
    return None


# ---------------------------------------------------------------- agy

FORBIDDEN_ALWAYS = ('--dangerously-skip-permissions', '--yolo', '-i', '--prompt-interactive',
                    '--remote-control', '--sandbox', '--settings')
FORBIDDEN_FOR_REVIEWER = ('--mode', '--add-dir', '--conversation', '-c', '--continue', '-r', '--resume')
IMPLEMENTER_MODES = ('accept-edits',)
VALUE_FLAGS = ('-p', '--model', '--output-format', '--print-timeout', '--mode', '--json-schema',
               '--conversation', '-r', '--resume', '--add-dir', '--log-file')
# Model ID prefixes each role may use (design D-14, D-22). Code is written by Gemini only; reviewers
# may fall back to the other models agy offers. A full ID is always required: agy's default may be Claude.
MODEL_PREFIXES = {
    'implementer': ('gemini-',),
    'reviewer': ('gemini-', 'gpt-oss-', 'claude-'),
}


def check_model(model, role):
    """Raise RgsError(code=2) unless model is a full model ID this role may use."""
    if role not in MODEL_PREFIXES:
        raise RgsError(f"unknown role: {role!r}", code=2)
    prefixes = MODEL_PREFIXES[role]
    if not isinstance(model, str) or not model.startswith(prefixes):
        raise RgsError(
            f"invalid model {model!r} for role {role!r}: must start with {' or '.join(prefixes)}"
            '（agy 的預設模型可能是 Claude，所以必須明確指定完整的模型 ID）',
            code=2,
        )


def check_agy_args(args, role, model):
    """Raise RgsError(code=2) when these agy arguments are not allowed for the role (design D-14).

    args is the argument list after the agy executable. The value after a flag in VALUE_FLAGS is
    not a flag: the prompt may well contain text such as "--yolo".
    """
    check_model(model, role)

    i = 0
    n = len(args)
    while i < n:
        item = args[i]
        if '=' in item:
            flag, _, val = item.partition('=')
            has_eq = True
        else:
            flag = item
            val = args[i + 1] if i + 1 < n else None
            has_eq = False

        if flag in FORBIDDEN_ALWAYS:
            raise RgsError(f"flag '{flag}' is forbidden for role '{role}'", code=2)

        if role == 'reviewer' and flag in FORBIDDEN_FOR_REVIEWER:
            raise RgsError(f"flag '{flag}' is forbidden for role '{role}'", code=2)

        if role == 'implementer' and flag == '--mode':
            if val not in IMPLEMENTER_MODES:
                raise RgsError(f"mode '{val}' is not allowed for role '{role}' (--mode)", code=2)

        if flag in VALUE_FLAGS:
            if has_eq:
                i += 1
            else:
                i += 2
        else:
            i += 1


def popen_kwargs():
    """Start a process in its own group so kill_tree() can stop everything it starts."""
    if os.name == 'nt':
        return {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
    return {'start_new_session': True}


def kill_tree(proc):
    """Stop proc and every process it started (design D-15)."""
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                       capture_output=True, stdin=subprocess.DEVNULL)
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            pass
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def reported_model_from_log(path):
    """Return the last model label recorded by agy in path, or None."""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            content = f.read()
    except OSError:
        return None
    matches = re.findall(r'label="([^"]*)"', content)
    return matches[-1] if matches else None


def find_agy():
    """argv prefix for agy. RGS_AGY overrides it (a .py file runs with this Python; used by tests)."""
    override = os.environ.get('RGS_AGY')
    if override:
        return [sys.executable, override] if override.endswith('.py') else [override]
    local = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'agy', 'bin', 'agy.exe')
    if os.path.exists(local):
        return [local]
    found = shutil.which('agy')
    if found:
        return [found]
    raise RgsError('agy (Antigravity CLI) not found; install it or set RGS_AGY')


class AgyResult:
    def __init__(self, kind, model, data=None, stderr='', returncode=None, detail='',
                 reported_model=None, wall_s=None):
        self.kind = kind            # ok | empty | error | quota | model_unavailable | timeout | guard_failed
        self.model = model
        self.data = data or {}
        self.stderr = stderr
        self.returncode = returncode
        self.detail = detail
        self.reported_model = reported_model
        self.wall_s = wall_s

    @property
    def ok(self):
        return self.kind == 'ok'

    @property
    def response(self):
        return self.data.get('response') or ''

    @property
    def structured(self):
        return self.data.get('structured_output')

    @property
    def conversation_id(self):
        return self.data.get('conversation_id')

    @property
    def usage(self):
        return self.data.get('usage') or {}

    def summary(self):
        return {'kind': self.kind, 'model': self.model, 'reported_model': self.reported_model,
                'conversation_id': self.conversation_id,
                'status': self.data.get('status'), 'duration_s': self.data.get('duration_seconds'),
                'wall_s': self.wall_s,
                'usage': self.usage, 'detail': self.detail}


def classify(returncode, stdout, stderr, model, want_structured, reported_model=None):
    try:
        data = json.loads(stdout) if stdout.strip() else None
    except ValueError:
        data = None
    if data is None:
        # The JSON may be preceded by prose; take the last line that parses.
        for line in reversed(stdout.strip().splitlines()):
            try:
                data = json.loads(line)
                break
            except ValueError:
                continue
    error_text = stderr + ' ' + (json.dumps(data.get('error'), ensure_ascii=False) if data and data.get('error') else '')
    if returncode != 0 or data is None or data.get('status') != 'SUCCESS':
        if 'is not recognized as a known model' in error_text.lower():
            kind = 'model_unavailable'
        elif QUOTA_MARKERS.search(error_text):
            kind = 'quota'
        else:
            kind = 'error'
        return AgyResult(kind, model, data, stderr, returncode,
                         detail=(error_text.strip() or stdout.strip())[:600],
                         reported_model=reported_model)
    if 'print timeout' in stderr:
        return AgyResult('timeout', model, data, stderr, returncode, detail=stderr.strip()[:300],
                         reported_model=reported_model)
    if want_structured:
        if not data.get('structured_output'):
            return AgyResult('empty', model, data, stderr, returncode,
                             detail='no structured_output (the model may have stopped before answering)',
                             reported_model=reported_model)
    elif not (data.get('response') or '').strip():
        return AgyResult('empty', model, data, stderr, returncode, detail='empty response',
                         reported_model=reported_model)
    return AgyResult('ok', model, data, stderr, returncode, reported_model=reported_model)


def call_agy(prompt, cwd, model, mode=None, schema_path=None, conversation=None, add_dirs=(),
             timeout_s=900, save_as=None, role='reviewer', grace_s=180):
    """Run one agy print-mode turn. save_as: path prefix for .json/.err/.prompt.md/.log copies.
    Log is written to a system temp file and copied to save_as + '.log' after agy exits, so agy's
    arguments never include paths under the main checkout.
    """
    call_started = time.time()
    prefix = find_agy()
    cmd = [*prefix, '-p', prompt, '--model', model, '--output-format', 'json',
           '--disable-slash-commands', '--print-timeout', f'{int(timeout_s)}s']
    if mode:
        cmd += ['--mode', mode]
    if schema_path:
        cmd += ['--json-schema', schema_path]
    if conversation:
        cmd += ['--conversation', conversation]
    for d in add_dirs:
        cmd += ['--add-dir', d]

    fd, log_path = tempfile.mkstemp(prefix='rgs_agy_', suffix='.log')
    os.close(fd)

    try:
        cmd += ['--log-file', log_path]
        check_agy_args(cmd[len(prefix):], role, model)

        if save_as:
            write_text(save_as + '.prompt.md', prompt)

        selftest_err = guard_selftest(cwd)
        if selftest_err:
            return AgyResult('guard_failed', model, None, '', None,
                             detail='guard self-test: ' + selftest_err,
                             wall_s=round(max(0.0, time.time() - call_started), 1))

        guard_offset = guard_log_size(cwd)
        after_step = transcript_max_step(conversation) if conversation else -1

        env = dict(os.environ, MSYS_NO_PATHCONV='1')
        started = time.time()
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, env=env, **popen_kwargs())
        try:
            out, err = proc.communicate(timeout=timeout_s + grace_s)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            try:
                out, err = proc.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                # A grandchild may still hold the pipes open; give up on the output.
                proc.kill()
                out, err = b'', b''
            stdout = (out or b'').decode('utf-8', 'replace')
            stderr = (err or b'').decode('utf-8', 'replace')
            reported = reported_model_from_log(log_path)
            result = AgyResult('timeout', model, None, stderr, None,
                               detail=f'killed after {int(time.time() - started)}s',
                               reported_model=reported)
        else:
            stdout = out.decode('utf-8', 'replace')
            stderr = err.decode('utf-8', 'replace')
            reported = reported_model_from_log(log_path)
            result = classify(proc.returncode, stdout, stderr, model, bool(schema_path),
                              reported_model=reported)

        reasons = []
        log_err = guard_failures_in_agy_log(log_path)
        if log_err:
            reasons.append(log_err)
        conv_id = result.conversation_id or conversation
        step_after = after_step if (conversation and conv_id == conversation) else -1
        call_err = unguarded_tool_calls(cwd, guard_offset, conv_id, step_after, result.kind)
        if call_err:
            reasons.append(call_err)
        if reasons:
            result = AgyResult('guard_failed', model, result.data, stderr, result.returncode,
                               detail='; '.join(reasons), reported_model=result.reported_model)

        if save_as:
            write_text(save_as + '.json', stdout)
            write_text(save_as + '.err', stderr)
            if os.path.exists(log_path):
                shutil.copyfile(log_path, save_as + '.log')
        result.wall_s = round(max(0.0, time.time() - call_started), 1)
        return result
    finally:
        if log_path and os.path.exists(log_path):
            try:
                os.remove(log_path)
            except OSError:
                pass


def call_with_fallback(models, **kwargs):
    """Try each model in turn while the previous one is out of quota or unavailable."""
    if isinstance(models, str):
        models = [models]
    tried = []
    result = None
    for model in models:
        result = call_agy(model=model, **kwargs)
        tried.append(result.kind)
        if result.kind not in ('quota', 'model_unavailable'):
            break
    result.tried = list(zip(models, tried))
    return result


def exit_code_for(result):
    if result.ok:
        return EXIT_OK
    return EXIT_QUOTA if result.kind == 'quota' else EXIT_NO_RESULT


def shell_cmd(command, profile):
    shell = profile.get('shell') or 'bash'
    if shell == 'bash' and shutil.which('bash'):
        return ['bash', '-lc', command]
    if shell in ('powershell', 'bash'):
        return ['powershell', '-NoProfile', '-Command', command]
    return ['cmd', '/c', command]


def run_commands(commands, cwd, profile, log_prefix, timeout_s=3600):
    """Run profile commands in order; stop at the first failure. Returns a list of result dicts."""
    env = dict(os.environ, **{k: str(v) for k, v in (profile.get('env') or {}).items()})
    env.setdefault('MSYS_NO_PATHCONV', '1')
    results = []
    for i, command in enumerate(commands, 1):
        started = time.time()
        try:
            proc = subprocess.run(shell_cmd(command, profile), cwd=cwd, capture_output=True, env=env,
                                  stdin=subprocess.DEVNULL, timeout=timeout_s)
            code = proc.returncode
            output = decode_output(proc.stdout) + decode_output(proc.stderr)
        except subprocess.TimeoutExpired:
            code, output = -1, f'timed out after {timeout_s}s'
        log = f'{log_prefix}-{i}.log'
        write_text(log, f'$ {command}\n{output}')
        results.append({'command': command, 'exit': code, 'seconds': round(time.time() - started, 1),
                        'log': log, 'tail': output.strip().splitlines()[-15:]})
        if code != 0:
            break
    return results
