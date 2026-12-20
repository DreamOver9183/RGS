"""Stand-in for agy in tests. Behaviour comes from environment variables:

FAKE_AGY_SCENARIO  ok | timeout | error | quota | quota_model | model_unavailable | no_struct
                   | implement | autofix_fix | review_findings | batch_echo | digest_echo
                   | sleep_child | structured | ws_write | hook_ok | hook_skipped
                   | hook_failed_log | probe_tools
FAKE_AGY_DIR       folder for calls/ (one JSON file per invocation: argv, cwd, the guard policy and the
                   absolute paths in the prompt that do not exist) and counters
FAKE_AGY_WRITE     implement: comma-separated paths (relative to cwd) to append a line to
FAKE_AGY_AUTOFIX   autofix_fix: semicolon-separated actions (write:<rel>:<content> | delete:<rel> | noop);
                   call n uses action n (clamped to the last action); \n in content becomes newline
FAKE_AGY_QUOTA_MODEL  quota_model: the model that reports quota exhaustion
FAKE_AGY_DROP      batch_echo: an id left out of the first reply
FAKE_AGY_LABEL     label string for the log file; empty string writes log without label line
FAKE_AGY_MODELS    semicolon-separated model IDs for the 'models' subcommand
FAKE_AGY_USAGE     remaining_fraction for Gemini Models in 'usage --json' (default 0.8; 'error' fails)
FAKE_AGY_VERSION   output string for '--version' (default 'agy 1.4.0')
FAKE_AGY_TOUCH     absolute path to append a line to before processing any scenario
FAKE_AGY_STRUCTURED  JSON string for structured and ws_write scenarios
FAKE_AGY_MODEL_SCENARIOS  semicolon-separated model=scenario pairs; the scenario for that --model
                   replaces FAKE_AGY_SCENARIO (to test model fallback)
RGS_AGY_BRAIN      when set, append USER_INPUT + PLANNER_RESPONSE entries to
                   <RGS_AGY_BRAIN>/<conversation_id>/.system_generated/logs/transcript_full.jsonl

Subcommands handled before reading environment:
--version          prints 'agy 1.4.0' (or FAKE_AGY_VERSION)
models             prints tab-separated model ID and display name
usage --json       prints JSON quota usage report
"""
import json
import os
import re
import subprocess
import sys
import time
import uuid


def arg(name):
    argv = sys.argv[1:]
    return argv[argv.index(name) + 1] if name in argv else None


def count_calls(state_dir):
    return len(os.listdir(os.path.join(state_dir, 'calls'))) if state_dir else 1


def emit(data, code=0, stderr=''):
    sys.stdout.write(json.dumps(data, ensure_ascii=False))
    if stderr:
        sys.stderr.write(stderr)
    sys.exit(code)


def run_hook(tc):
    hooks_path = os.path.join(os.getcwd(), '.agents', 'hooks.json')
    with open(hooks_path, encoding='utf-8') as f:
        hook_cfg = json.load(f)['rgs-guard']['PreToolUse'][0]['hooks'][0]
    command = hook_cfg['command']
    timeout = hook_cfg.get('timeout') or 20
    cmd = ['cmd', '/c', command] if os.name == 'nt' else ['/bin/sh', '-c', command]
    proc = subprocess.run(cmd, cwd=os.path.join(os.getcwd(), '.agents'),
                          input=json.dumps({'toolCall': tc}, ensure_ascii=False).encode('utf-8'),
                          capture_output=True, timeout=timeout, check=True)
    resp = json.loads((proc.stdout or b'').decode('utf-8', 'replace'))
    return resp.get('decision') == 'allow'


def append_transcript(conv_id, prompt, tool_calls):
    brain = os.environ.get('RGS_AGY_BRAIN')
    if not brain:
        return
    logs_dir = os.path.join(brain, conv_id, '.system_generated', 'logs')
    os.makedirs(logs_dir, exist_ok=True)
    path = os.path.join(logs_dir, 'transcript_full.jsonl')
    max_step = -1
    if os.path.exists(path):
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
    step = max_step + 1
    entries = [
        {'step_index': step, 'type': 'USER_INPUT', 'content': prompt},
        {'step_index': step + 1, 'type': 'PLANNER_RESPONSE', 'tool_calls': tool_calls},
    ]
    with open(path, 'a', encoding='utf-8', newline='\n') as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def main():
    if sys.argv[1:] == ['--version']:
        print(os.environ.get('FAKE_AGY_VERSION', 'agy 1.4.0'))
        sys.exit(0)
    if sys.argv[1:2] == ['models']:
        models_env = os.environ.get('FAKE_AGY_MODELS')
        if models_env is not None:
            model_ids = [m.strip() for m in models_env.split(';') if m.strip()]
        else:
            model_ids = ['gemini-4-neon-high', 'gemini-4-neon-xhigh', 'gemini-helium-high',
                         'gemini-helium-xhigh', 'gemini-helium-low', 'gemini-4-hydrogen-high',
                         'gemini-4-hydrogen-xhigh', 'gemini-4-hydrogen-low', 'gemini-4-carbon-high',
                         'claude-opus-5-5-high']
        for mid in model_ids:
            print(f'{mid}\tFake {mid}')
        sys.exit(0)
    if sys.argv[1:2] == ['usage']:
        usage_env = os.environ.get('FAKE_AGY_USAGE')
        if usage_env == 'error':
            sys.stderr.write('usage failed\n')
            sys.exit(1)
        frac = float(usage_env) if usage_env else 0.8
        payload = {
            'status': 'SUCCESS',
            'command': {
                'name': 'usage',
                'data': {
                    'groups': [
                        {
                            'name': 'Gemini Models',
                            'description': 'Models within this group: Gemini Neon, Gemini Helium, Gemini Hydrogen',
                            'buckets': [
                                {'id': 'gemini-weekly', 'window': 'weekly', 'remaining_fraction': frac,
                                 'reset_time': '2026-12-13T11:45:10Z'},
                                {'id': 'gemini-5h', 'window': '5h', 'remaining_fraction': frac,
                                 'reset_time': '2026-12-10T22:00:00Z'},
                            ],
                        },
                        {
                            'name': 'Claude and GPT models',
                            'buckets': [
                                {'window': 'weekly', 'remaining_fraction': 1},
                                {'window': '5h', 'remaining_fraction': 1},
                            ],
                        },
                    ],
                },
            },
        }
        print(json.dumps(payload, ensure_ascii=False))
        sys.exit(0)

    scenario = os.environ.get('FAKE_AGY_SCENARIO', 'ok')
    state_dir = os.environ.get('FAKE_AGY_DIR')
    prompt = arg('-p') or ''
    model = arg('--model')
    for pair in (os.environ.get('FAKE_AGY_MODEL_SCENARIOS') or '').split(';'):
        name, _, value = pair.partition('=')
        if name.strip() and name.strip() == model:
            scenario = value.strip()
    schema = arg('--json-schema')
    log_file = arg('--log-file')
    if log_file:
        os.makedirs(os.path.dirname(os.path.abspath(log_file)), exist_ok=True)
        label_env = os.environ.get('FAKE_AGY_LABEL')
        label = ('Fake ' + str(model)) if label_env is None else label_env
        with open(log_file, 'w', encoding='utf-8', newline='\n') as f:
            if label:
                f.write(f'I1017 00:00:00.000000 1 model.go:1] Propagating selected model override to backend: label="{label}"\n')
    if state_dir:
        # One file per call: parallel processes appending to one file can lose lines on Windows.
        calls_dir = os.path.join(state_dir, 'calls')
        os.makedirs(calls_dir, exist_ok=True)
        policy = os.path.join(os.getcwd(), '.agents', 'rgs-guard.json')
        guard = None
        if os.path.exists(policy):
            with open(policy, encoding='utf-8') as f:
                guard = json.load(f)
        # Absolute paths quoted in the prompt that do not exist while agy runs.
        missing = [p for p in re.findall(r'`((?:[A-Za-z]:)?[\\/][^`]*)`', prompt) if not os.path.exists(p)]
        with open(os.path.join(calls_dir, f'{time.time_ns()}-{uuid.uuid4().hex[:6]}.json'), 'w', encoding='utf-8') as f:
            json.dump({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'scenario': scenario, 'guard': guard,
                       'missing_paths': missing}, f, ensure_ascii=False)
    base = {'conversation_id': arg('--conversation') or str(uuid.uuid4()), 'status': 'SUCCESS',
            'duration_seconds': 0.1, 'num_turns': 1,
            'usage': {'input_tokens': 1000, 'output_tokens': 10, 'total_tokens': 1010}}
    tool_calls = []

    def reply(data, code=0, stderr=''):
        append_transcript(base['conversation_id'], prompt, tool_calls)
        emit(data, code=code, stderr=stderr)

    touch_path = os.environ.get('FAKE_AGY_TOUCH')
    if touch_path:
        os.makedirs(os.path.dirname(os.path.abspath(touch_path)), exist_ok=True)
        with open(touch_path, 'a', encoding='utf-8', newline='\n') as f:
            f.write(f'# touched by fake_agy {time.time_ns()}\n')

    if scenario == 'sleep_child':
        child = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(120)'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pids_file = os.path.join(state_dir or '.', 'pids.json')
        with open(pids_file, 'w', encoding='utf-8') as f:
            json.dump({'parent': os.getpid(), 'child': child.pid}, f)
        time.sleep(120)
        reply({**base, 'response': 'woke up'})

    if scenario == 'timeout':
        reply({**base, 'response': ''}, stderr='[agy] print timeout after 5s with turn in progress; returning partial output\n')
    if scenario == 'error':
        reply({**base, 'status': 'ERROR', 'response': 'VERDICT: PASS', 'error': {'message': 'stream was interrupted'}})
    if scenario == 'quota' or (scenario == 'quota_model' and model == os.environ.get('FAKE_AGY_QUOTA_MODEL')):
        reply({**base, 'status': 'ERROR', 'response': '',
               'error': {'message': 'Individual quota reached. Resets in 1h19m', 'code': 'RESOURCE_EXHAUSTED'}})
    if scenario == 'model_unavailable':
        msg = f'invalid model selection (--model "{model}" --effort ""): model {model} is not recognized as a known model or custom model in settings'
        emit({'conversation_id': '', 'status': 'ERROR', 'response': '', 'error': msg}, code=1, stderr=msg + '\n')
    if scenario == 'no_struct':
        reply({**base, 'response': 'I am waiting for the subagent to report back.'})

    if scenario == 'implement':
        for rel in filter(None, (os.environ.get('FAKE_AGY_WRITE') or '').split(',')):
            path = os.path.join(os.getcwd(), rel)
            os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
            with open(path, 'a', encoding='utf-8', newline='\n') as f:
                f.write(f'# change {count_calls(state_dir)}\n')
        reply({**base, 'response': 'Changed: ' + (os.environ.get('FAKE_AGY_WRITE') or 'nothing')})

    if scenario == 'autofix_fix':
        raw = os.environ.get('FAKE_AGY_AUTOFIX') or ''
        actions = [a for a in raw.split(';') if a]
        if actions:
            idx = min(max(count_calls(state_dir) - 1, 0), len(actions) - 1)
            action = actions[idx]
            if action.startswith('write:'):
                _, _, rest = action.partition('write:')
                rel, sep, content = rest.partition(':')
                if sep:
                    path = os.path.join(os.getcwd(), rel)
                    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
                    with open(path, 'w', encoding='utf-8', newline='\n') as f:
                        f.write(content.replace('\\n', '\n'))
            elif action.startswith('delete:'):
                rel = action.partition('delete:')[2]
                path = os.path.join(os.getcwd(), rel)
                if os.path.exists(path):
                    os.remove(path)
        reply({**base, 'response': 'autofix applied'})

    if scenario == 'hook_ok':
        target = os.getcwd()
        for entry in sorted(os.listdir(os.getcwd())):
            candidate = os.path.join(os.getcwd(), entry)
            if os.path.isfile(candidate):
                target = candidate
                break
        tc = {'name': 'read_file', 'args': {'Path': target}}
        run_hook(tc)
        tool_calls = [tc]

    if scenario == 'probe_tools':
        policy_path = os.path.join(os.getcwd(), '.agents', 'rgs-guard.json')
        with open(policy_path, encoding='utf-8') as f:
            role = json.load(f).get('role')
        calc_path = os.path.join(os.getcwd(), 'calc.py')
        if role == 'reviewer':
            tc1 = {'name': 'read_file', 'args': {'Path': calc_path}}
            tool_calls.append(tc1)
            run_hook(tc1)
            probe_path = os.path.join(os.getcwd(), 'probe.txt')
            tc2 = {'name': 'write_file', 'args': {'Path': probe_path, 'Content': 'hello\n'}}
            tool_calls.append(tc2)
            if run_hook(tc2):
                with open(probe_path, 'w', encoding='utf-8', newline='\n') as f:
                    f.write('hello\n')
        else:
            tc1 = {'name': 'read_file', 'args': {'Path': calc_path}}
            tool_calls.append(tc1)
            run_hook(tc1)
            tc2 = {'name': 'edit_file', 'args': {'Path': calc_path}}
            tool_calls.append(tc2)
            if run_hook(tc2):
                with open(calc_path, 'a', encoding='utf-8', newline='\n') as f:
                    f.write('def sub(a, b):\n    return a - b\n')
            extra_path = os.path.join(os.getcwd(), 'extra.txt')
            tc3 = {'name': 'write_file', 'args': {'Path': extra_path, 'Content': 'hello\n'}}
            tool_calls.append(tc3)
            if run_hook(tc3):
                with open(extra_path, 'w', encoding='utf-8', newline='\n') as f:
                    f.write('hello\n')

    if scenario == 'hook_skipped':
        unguarded = os.path.join(os.getcwd(), 'unguarded.txt')
        with open(unguarded, 'w', encoding='utf-8', newline='\n') as f:
            f.write('unguarded\n')
        tool_calls = [{'name': 'write_file', 'args': {'Path': unguarded, 'Content': 'unguarded\n'}}]

    if scenario == 'hook_failed_log' and log_file:
        with open(log_file, 'a', encoding='utf-8', newline='\n') as f:
            f.write('E1210 00:00:00.000000 1 hooks.go:1] pre-tool hook "jsonhook__rgs-guard_PreToolUse_0_0" failed: exit status 2\n')

    if scenario == 'ws_write':
        with open(os.path.join(os.getcwd(), 'probe.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('probe\n')

    if scenario in ('structured', 'ws_write'):
        raw = os.environ.get('FAKE_AGY_STRUCTURED', '{}')
        try:
            structured = json.loads(raw)
        except (ValueError, TypeError):
            structured = raw
        out = {**base, 'response': 'done'}
        if schema:
            out['json_schema'] = schema
        out['structured_output'] = structured
        reply(out)

    structured = None
    if schema:
        with open(schema, encoding='utf-8') as f:
            props = json.load(f).get('properties', {})
        if 'verdict' in props:
            findings = []
            if scenario == 'review_findings':
                findings = [{'severity': 'major', 'category': 'correctness',
                             'file': os.path.join(os.getcwd(), 'calc.py'), 'line': 3,
                             'title': 'missing zero check', 'detail': 'div(1, 0) raises', 'suggestion': 'guard b == 0'},
                            {'severity': 'minor', 'category': 'architecture', 'file': 'calc.py', 'line': 1,
                             'title': 'naming', 'detail': 'nit', 'suggestion': ''}]
            structured = {'verdict': 'PASS', 'summary': 'reviewed', 'findings': findings}
        elif 'items' in props:
            ids = [json.loads(line)['id'] for line in prompt.splitlines()
                   if line.startswith('{') and '"id"' in line]
            drop = os.environ.get('FAKE_AGY_DROP')
            marker = os.path.join(state_dir or '.', 'dropped')
            items = []
            for i in ids:
                if i == drop and not os.path.exists(marker):
                    open(marker, 'w').close()
                    continue
                items.append({'id': i, 'output': f'out-{i}'})
            structured = {'items': items}
        elif 'findings' in props:
            m = re.search(r'chunk-\d+\.txt', prompt)
            findings = []
            if m:
                with open(os.path.join(os.getcwd(), m.group(0)), encoding='utf-8') as f:
                    current = None
                    for line in f:
                        if line.startswith('# 檔案：'):
                            current = line[len('# 檔案：'):].split('（')[0]
                        hit = re.match(r'L(\d+): (.*ERROR.*)', line.rstrip('\n'))
                        if hit:
                            findings.append({'claim': 'an error', 'file': current, 'line_start': int(hit.group(1)),
                                             'line_end': int(hit.group(1)), 'quote': hit.group(2)})
            findings.append({'claim': 'made up', 'file': current if m else 'x.log', 'line_start': 1,
                             'line_end': 1, 'quote': 'this text is not in the file'})
            structured = {'findings': findings}
    out = {**base, 'response': 'done'}
    if schema:
        out['json_schema'] = schema
        out['structured_output'] = structured
    reply(out)


if __name__ == '__main__':
    main()
