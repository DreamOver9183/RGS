"""Read, filter, summarize, and render rgs delegation telemetry (.rgs/metrics.jsonl)."""
from datetime import datetime
import json
import math
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rgs_common as rc  # noqa: E402

_SINCE_UNITS = {'d': 86400, 'h': 3600, 'm': 60}
_KNOWN_STEPS = ('implement', 'fix', 'autofix-fix', 'review', 'batch', 'digest')


def parse_since(text):
    """Parse a duration string like '30d', '12h', or '90m' into seconds."""
    if not isinstance(text, str):
        raise ValueError(f'invalid --since value {text!r}: expected format like 30d, 12h, 90m')
    m = re.fullmatch(r'([1-9]\d*)([dhm])', text.strip())
    if not m:
        raise ValueError(f'invalid --since value {text!r}: expected <positive integer><d|h|m>, e.g. 30d, 12h, 90m')
    return int(m.group(1)) * _SINCE_UNITS[m.group(2)]


def _parse_time(text):
    if not isinstance(text, str) or not text:
        return None
    try:
        if text.endswith('Z'):
            text = text[:-1] + '+00:00'
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, OSError, OverflowError):
        return None


def _is_number(val):
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def load(repo, since_seconds=None):
    """Load records from <repo>/.rgs/metrics.jsonl, skipping malformed lines and filtering by time."""
    path = os.path.join(rc.rgs_dir(repo), 'metrics.jsonl')
    if not os.path.isfile(path):
        return []
    cutoff = (time.time() - since_seconds) if since_seconds is not None else None
    records = []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            raw = line.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if cutoff is not None:
                ts = _parse_time(obj.get('time'))
                if ts is None or ts < cutoff:
                    continue
            records.append(obj)
    return records


def summarize(records):
    """Aggregate telemetry records into period, models, steps, autofix, and tasks summaries."""
    parsed_times = []
    for r in records:
        t_str = r.get('time')
        ts = _parse_time(t_str)
        if ts is not None:
            parsed_times.append((ts, t_str))
    period = {
        'from': min(parsed_times, key=lambda item: item[0])[1] if parsed_times else None,
        'to': max(parsed_times, key=lambda item: item[0])[1] if parsed_times else None,
        'records': len(records),
    }

    model_buckets = {}
    steps = {step: 0 for step in _KNOWN_STEPS}
    autofix_runs = 0
    autofix_passed = 0
    autofix_first_pass = 0
    autofix_reasons = {}
    tasks = {}

    for rec in records:
        event = rec.get('event')
        task_id = rec.get('task')
        if isinstance(task_id, str) and task_id:
            t_entry = tasks.setdefault(task_id, {
                'manual_fix_rounds': 0,
                'autofix_fix_rounds': 0,
                'implement_model': None,
            })
        else:
            t_entry = None

        if event == 'agy':
            raw_model = rec.get('model')
            model = raw_model if isinstance(raw_model, str) and raw_model else 'unknown'
            bucket = model_buckets.setdefault(model, {
                'calls': 0,
                'ok': 0,
                'kinds': {},
                'wall_s': [],
                'input_tokens': [],
                'output_tokens': [],
            })
            bucket['calls'] += 1
            raw_kind = rec.get('kind')
            kind = raw_kind if isinstance(raw_kind, str) and raw_kind else 'unknown'
            if kind == 'ok':
                bucket['ok'] += 1
            bucket['kinds'][kind] = bucket['kinds'].get(kind, 0) + 1
            wall_s = rec.get('wall_s')
            if _is_number(wall_s):
                bucket['wall_s'].append(wall_s)
            usage = rec.get('usage')
            if isinstance(usage, dict):
                in_tok = usage.get('input_tokens')
                out_tok = usage.get('output_tokens')
                if _is_number(in_tok):
                    bucket['input_tokens'].append(in_tok)
                if _is_number(out_tok):
                    bucket['output_tokens'].append(out_tok)

            step = rec.get('step')
            if isinstance(step, str) and step:
                steps[step] = steps.get(step, 0) + 1

            if t_entry is not None:
                if step == 'fix':
                    t_entry['manual_fix_rounds'] += 1
                elif step == 'autofix-fix':
                    t_entry['autofix_fix_rounds'] += 1
                elif step == 'implement' and isinstance(rec.get('model'), str) and rec.get('model'):
                    t_entry['implement_model'] = rec['model']

        elif event == 'autofix':
            autofix_runs += 1
            if rec.get('result') == 'passed':
                autofix_passed += 1
                fix_rounds = rec.get('fix_rounds')
                if _is_number(fix_rounds) and 0 <= fix_rounds <= 1:
                    autofix_first_pass += 1
            reason = rec.get('reason')
            if isinstance(reason, str) and reason:
                autofix_reasons[reason] = autofix_reasons.get(reason, 0) + 1

    models = {}
    for model, b in model_buckets.items():
        calls_n = b['calls']
        models[model] = {
            'calls': calls_n,
            'ok': b['ok'],
            'ok_rate': round(b['ok'] / calls_n, 2) if calls_n else None,
            'kinds': b['kinds'],
            'median_wall_s': statistics.median(b['wall_s']) if b['wall_s'] else None,
            'median_input_tokens': statistics.median(b['input_tokens']) if b['input_tokens'] else None,
            'median_output_tokens': statistics.median(b['output_tokens']) if b['output_tokens'] else None,
            'total_input_tokens': sum(b['input_tokens']),
            'total_output_tokens': sum(b['output_tokens']),
        }

    autofix = {
        'runs': autofix_runs,
        'passed': autofix_passed,
        'first_pass': autofix_first_pass,
        'first_pass_rate': round(autofix_first_pass / autofix_runs, 2) if autofix_runs else None,
        'reasons': autofix_reasons,
    }

    return {
        'period': period,
        'models': models,
        'steps': steps,
        'autofix': autofix,
        'tasks': tasks,
    }


def _fmt_num(val, suffix=''):
    if val is None:
        return '-'
    if isinstance(val, float) and val.is_integer():
        return f'{int(val)}{suffix}'
    return f'{val}{suffix}'


def _fmt_rate(val):
    if val is None:
        return '-'
    return f'{val * 100:.0f}%'


def render(summary):
    """Render a telemetry summary dictionary as human-readable Traditional Chinese text tables."""
    period = summary.get('period') or {}
    if not period.get('records'):
        return '沒有遙測紀錄'

    lines = [
        f"遙測彙整（{period.get('from') or '-'} ～ {period.get('to') or '-'}，共 {period['records']} 筆紀錄）",
    ]

    models = summary.get('models') or {}
    if models:
        lines += [
            '',
            '## 模型統計',
            '| 模型 | 呼叫 | 成功 | 成功率 | 耗時中位數 | 輸入中位數 | 輸出中位數 | 總輸入 | 總輸出 |',
            '| :-- | --: | --: | --: | --: | --: | --: | --: | --: |',
        ]
        for model, m in models.items():
            lines.append(
                f"| {model} | {m['calls']} | {m['ok']} | {_fmt_rate(m.get('ok_rate'))} "
                f"| {_fmt_num(m.get('median_wall_s'), 's')} | {_fmt_num(m.get('median_input_tokens'))} "
                f"| {_fmt_num(m.get('median_output_tokens'))} | {m.get('total_input_tokens', 0)} "
                f"| {m.get('total_output_tokens', 0)} |"
            )

    steps = summary.get('steps') or {}
    lines += [
        '',
        '## 步驟次數',
        '| 步驟 | 次數 |',
        '| :-- | --: |',
    ]
    for step, count in steps.items():
        lines.append(f'| {step} | {count} |')

    autofix = summary.get('autofix') or {}
    lines += [
        '',
        '## 自動修正（autofix）',
        f"執行 {autofix.get('runs', 0)} 次，通過 {autofix.get('passed', 0)} 次，"
        f"一次通過 {autofix.get('first_pass', 0)} 次（一次通過率 {_fmt_rate(autofix.get('first_pass_rate'))}）",
    ]
    reasons = autofix.get('reasons') or {}
    if reasons:
        lines.append('停止原因：' + '、'.join(f'{k} ({v})' for k, v in sorted(reasons.items())))

    tasks = summary.get('tasks') or {}
    if tasks:
        lines += [
            '',
            '## 任務統計',
            '| 任務 | 實作模型 | 人工修正輪數 | 自動修正輪數 |',
            '| :-- | :-- | --: | --: |',
        ]
        for tid, t in tasks.items():
            lines.append(
                f"| {tid} | {t.get('implement_model') or '-'} | {t.get('manual_fix_rounds', 0)} "
                f"| {t.get('autofix_fix_rounds', 0)} |"
            )

    return '\n'.join(lines)
