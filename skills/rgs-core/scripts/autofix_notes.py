"""Build fix instructions and failure fingerprints from check command output."""
import hashlib
import json
import os
import re

ERROR_LINE_PATTERNS = [
    re.compile(r'Traceback \(most recent call last\)'),
    re.compile(r'^(?:FAIL|ERROR):'),
    re.compile(r'^\w*Error\b'),
    re.compile(r'\berror\b:'),
    re.compile(r'AssertionError'),
    re.compile(r'^FAILED'),
    re.compile(r'^E\s'),
]

MIN_BLOCK = 200
UNITTEST_FAIL_RE = re.compile(r'^(FAIL|ERROR): (\S+) \(([^)]+)\)', re.M)

_WIN_PATH_RE = re.compile(r'''[A-Za-z]:[\\/][^\s:'"]*''')
_POSIX_PATH_RE = re.compile(r'''(?<![\w.])/[^\s:'"]+''')
_LINE_WORD_RE = re.compile(r'\bline \d+')
_COLON_LINE_RE = re.compile(r':\d+(?=[:)])')
_DURATION_RE = re.compile(r'\d+(?:\.\d+)?\s?(?:s|ms|sec|seconds)\b')
_HEX_RE = re.compile(r'0x[0-9a-fA-F]+')
_TMP_RE = re.compile(r'\btmp\w+|\brgs_\w+')


def _read_log(result):
    log_path = result.get('log')
    if log_path and os.path.isfile(log_path):
        with open(log_path, encoding='utf-8', errors='replace') as f:
            return f.read()
    if result.get('output') is not None:
        return result['output']
    return '\n'.join(result.get('tail') or [])


def _truncate_block(text, max_len):
    if len(text) <= max_len:
        return text, False
    if max_len <= 0:
        return '', True
    omitted = len(text)
    for _ in range(4):
        marker = f'\n（以下省略 {omitted} 字元）'
        if len(marker) > max_len:
            marker = f'（以下省略 {omitted} 字元）'
            if len(marker) > max_len:
                return text[:max_len], True
        keep = max_len - len(marker)
        new_omitted = len(text) - keep
        if new_omitted == omitted:
            return text[:keep] + marker, True
        omitted = new_omitted
    marker = f'\n（以下省略 {omitted} 字元）'
    if len(marker) > max_len:
        marker = f'（以下省略 {omitted} 字元）'
        if len(marker) > max_len:
            return text[:max_len], True
    keep = max_len - len(marker)
    return text[:keep] + marker, True


def excerpt(log_text, limit):
    """Extract error segments (3 lines before, 15 lines after) or last 60 lines, capped at limit."""
    lines = log_text.splitlines()
    if not lines:
        return '', False
    ranges = []
    for i, line in enumerate(lines):
        if any(rx.search(line) for rx in ERROR_LINE_PATTERNS):
            start = max(0, i - 3)
            end = min(len(lines), i + 16)
            if ranges and start <= ranges[-1][1]:
                ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end), ranges[-1][2])
            else:
                ranges.append((start, end, i))
    if ranges:
        blocks = ['\n'.join(lines[s:e]) for s, e, _ in ranges]
        err_blocks = ['\n'.join(lines[err_i:e]) for _, e, err_i in ranges]
    else:
        tail = '\n'.join(lines[-60:])
        blocks = [tail]
        err_blocks = [tail]
    sep = '\n...\n'
    full = sep.join(blocks)
    if len(full) <= limit:
        return full, False
    if limit <= 0:
        return '', True
    k = 1
    for cand in range(len(blocks), 0, -1):
        dropped = len(blocks) - cand
        marker = f'\n（以下省略 {dropped} 段錯誤輸出）' if dropped > 0 else ''
        if cand * MIN_BLOCK + len(sep) * (cand - 1) + len(marker) <= limit:
            k = cand
            break
    dropped = len(blocks) - k
    tail_marker = f'\n（以下省略 {dropped} 段錯誤輸出）' if dropped > 0 else ''
    if k == 1 and len(tail_marker) >= limit:
        tail_marker = ''
    kept_blocks = blocks[:k]
    kept_err_blocks = err_blocks[:k]
    budget = max(0, limit - len(sep) * (k - 1) - len(tail_marker))
    lo, hi = 0, max(len(b) for b in kept_blocks)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sum(min(len(b), mid) for b in kept_blocks) <= budget:
            lo = mid
        else:
            hi = mid - 1
    cap = lo
    trimmed = []
    rem = budget - sum(min(len(b), cap) for b in kept_blocks)
    for b, eb in zip(kept_blocks, kept_err_blocks):
        if len(b) > cap:
            extra = min(rem, len(b) - cap)
            rem -= extra
            alloc = cap + extra
            if len(b) > alloc:
                tb, _ = _truncate_block(eb, alloc)
                trimmed.append(tb)
            else:
                trimmed.append(b)
        else:
            trimmed.append(b)
    out = sep.join(trimmed) + tail_marker
    if len(out) > limit:
        out = out[:limit]
    return out, True


def _basename(match):
    p = match.group(0).replace('\\', '/').rstrip('/')
    if not p:
        return '/'
    return p.rsplit('/', 1)[-1]


def _normalize(text):
    text = _WIN_PATH_RE.sub(_basename, text)
    text = _POSIX_PATH_RE.sub(_basename, text)
    text = _LINE_WORD_RE.sub('line N', text)
    text = _COLON_LINE_RE.sub(':N', text)
    text = _DURATION_RE.sub('T', text)
    text = _HEX_RE.sub('0xX', text)
    text = _TMP_RE.sub('TMP', text)
    return re.sub(r'\s+', ' ', text).strip()


def fingerprint(results):
    """Compute a 16-char sha256 fingerprint across failed run_commands results."""
    failed = [r for r in (results or []) if r.get('exit', 0) != 0]
    if not failed:
        return ''
    items = []
    for r in failed:
        log_text = _read_log(r)
        exc, _ = excerpt(log_text, 10**9)
        tests = sorted({f'{m.group(1)}:{m.group(2)} ({m.group(3)})' for m in UNITTEST_FAIL_RE.finditer(log_text)})
        items.append({
            'command': r.get('command', ''),
            'excerpt': _normalize(exc),
            'tests': tests,
        })
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def build_notes(round_no, results, formatting, limit=6000):
    """Format Traditional Chinese fix instructions for failed checks and formatting issues."""
    failed = [r for r in (results or []) if r.get('exit', 0) != 0]
    header = (
        f'# 自動修正第 {round_no} 輪\n\n'
        '以下是檢查失敗的原始輸出，請修正產品程式碼讓它通過；'
        '**不要刪除或放寬測試、不要加 skip**，除非 spec 明確要求。\n'
    )
    fmt_section = ''
    if formatting:
        fmt_lines = ['\n## 格式問題\n']
        for rel in sorted(formatting):
            problems = ', '.join(formatting[rel])
            fmt_lines.append(f'- `{rel}`：{problems}')
        fmt_section = '\n'.join(fmt_lines) + '\n'

    cmd_headers = []
    cmd_logs = []
    for r in failed:
        cmd_headers.append(f"\n## 失敗指令：`{r.get('command', '')}`（exit {r.get('exit')}）\n\n```\n")
        cmd_logs.append(_read_log(r))
    cmd_footer = '\n```\n'

    fixed_len = len(header) + len(fmt_section) + sum(len(h) + len(cmd_footer) for h in cmd_headers)
    avail = max(0, limit - fixed_len)
    per_cmd = avail // len(failed) if failed else 0

    parts = [header]
    for i, hdr in enumerate(cmd_headers):
        budget = per_cmd + (avail % len(failed) if i == 0 else 0)
        exc, _ = excerpt(cmd_logs[i], budget)
        parts.append(hdr + exc + cmd_footer)
    if fmt_section:
        parts.append(fmt_section)

    notes = ''.join(parts)
    if len(notes) > limit:
        notes, _ = _truncate_block(notes, limit)
    return notes
