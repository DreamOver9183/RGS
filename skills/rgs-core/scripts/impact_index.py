"""Deterministic impact index: changed definitions -> usages across the repository.

Usage:
    python -I impact_index.py --base <ref> [--head <ref>] [--json]

Produces a Markdown (or JSON with --json) index of added, removed, or signature-changed
definitions and where they are used in the repository. Pure Python + git grep; no agy calls.
"""
import argparse
from collections import Counter
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rgs_common as rc  # noqa: E402
import secret_scan  # noqa: E402

LIMITS = {'symbols': 30, 'per_symbol': 20, 'bytes': 6144}

DEF_PATTERNS = [
    # Python
    re.compile(r'^\s*(?:async\s+)?def\s+(?P<name>\w+)\s*\('),
    re.compile(r'^\s*class\s+(?P<name>\w+)\b'),
    # Kotlin
    re.compile(r'\bfun\s+(?:<[^>]*>\s*)?(?:\w+\.)?(?P<name>\w+)\s*\('),
    re.compile(r'\b(?:class|interface|object)\s+(?P<name>\w+)\b'),
    # JS / TS
    re.compile(r'\bfunction\s*\*?\s*(?P<name>\w+)\s*\('),
    re.compile(r'\b(?:const|let|var)\s+(?P<name>\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>'),
    re.compile(r'\b(?:class|interface)\s+(?P<name>\w+)\b'),
    # Go
    re.compile(r'^\s*func\s+(?:\([^)]*\)\s*)?(?P<name>\w+)\s*\('),
    re.compile(r'\btype\s+(?P<name>\w+)\s+(?:struct|interface)\b'),
    # Java / C#
    re.compile(r'\b(?:class|interface|struct|enum|record)\s+(?P<name>\w+)\b'),
]

KIND_ORDER = {'removed': 0, 'changed': 1, 'added': 2}
KIND_LABEL = {'removed': '刪除', 'changed': '簽名變更', 'added': '新增'}
INTERNAL_IGNORE = list(rc.GUARD_FILES) + [rc.TASK_INPUTS + '/**', rc.REVIEW_INPUTS + '/**']
URL_CREDS_RE = re.compile(r'([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s?#\'"]+@')
_DIFF_ESCAPES = {
    '\\': ord('\\'),
    '"': ord('"'),
    'a': ord('\a'),
    'b': ord('\b'),
    'f': ord('\f'),
    'n': ord('\n'),
    'r': ord('\r'),
    't': ord('\t'),
    'v': ord('\v'),
}


def sanitize_error(err, paths=(), profile=None):
    """Mask paths, URL credentials, and secret-like strings in an error message (max 200 chars)."""
    msg = str(err)
    targets = []
    for path, label in (paths or ()):
        if not path:
            continue
        for base_path in (path, os.path.abspath(path), os.path.realpath(path)):
            fwd = base_path.replace('\\', '/')
            bwd = base_path.replace('/', '\\')
            dbl = bwd.replace('\\', '\\\\')
            for variant in (base_path, fwd, bwd, dbl):
                if variant:
                    targets.append((variant, label))
    seen = set()
    unique = []
    for variant, label in sorted(targets, key=lambda item: len(item[0]), reverse=True):
        if variant not in seen:
            seen.add(variant)
            unique.append((variant, label))
    flags = re.IGNORECASE if os.name == 'nt' else 0
    for variant, label in unique:
        msg = re.sub(re.escape(variant), lambda _m, rep=label: rep, msg, flags=flags)
    msg = URL_CREDS_RE.sub(r'\1<redacted>@', msg)
    if secret_scan.scan_text(msg, profile or rc.DEFAULT_PROFILE):
        return '<redacted: possible secret in error>'[:200]
    return msg[:200]


def exclude_from(profile):
    """Build the exclude glob list from profile (deny_read + worktree_copy + review.exclude)."""
    profile = profile or rc.DEFAULT_PROFILE
    return (
        list((profile.get('secrets') or {}).get('deny_read') or [])
        + list(profile.get('worktree_copy') or [])
        + list((profile.get('review') or {}).get('exclude') or [])
    )


def _ignored(rel, exclude=()):
    return rc.match_any(rel, INTERNAL_IGNORE + list(exclude or ()))


def check_ref(ref):
    if not ref or not isinstance(ref, str) or ref.startswith('-'):
        raise rc.RgsError(f'invalid git ref: {ref!r}', 2)


def _valid_symbol(name):
    if len(name) < 3:
        return False
    if name.startswith('__') and name.endswith('__'):
        return False
    return True


def _extract_def_name(line):
    for rx in DEF_PATTERNS:
        m = rx.search(line)
        if m:
            return m.group('name')
    return None


def _record_def(bucket, rel, line):
    name = _extract_def_name(line)
    if name and _valid_symbol(name):
        bucket.setdefault(name, []).append((rel, line.strip()))


def _safe_worktree_file(repo, real_repo, rel, exclude):
    """Return True if rel is a regular non-symlink file inside repo and its real path is not excluded."""
    full_path = os.path.join(repo, rel.replace('/', os.sep))
    if os.path.islink(full_path) or not os.path.isfile(full_path):
        return False
    real = os.path.realpath(full_path)
    try:
        common = os.path.commonpath([real_repo, real])
    except ValueError:
        return False
    if common != real_repo:
        return False
    real_rel = os.path.relpath(real, real_repo).replace('\\', '/')
    return not _ignored(real_rel, exclude)


def _safe_read_untracked(repo, real_repo, rel, exclude):
    """Read an untracked file only if it is a regular non-symlink text file inside repo and not excluded."""
    if not _safe_worktree_file(repo, real_repo, rel, exclude):
        return None
    full_path = os.path.join(repo, rel.replace('/', os.sep))
    try:
        with open(full_path, 'rb') as f:
            raw = f.read()
    except OSError:
        return None
    if b'\0' in raw:
        return None
    return raw.decode('utf-8', errors='replace')


def _parse_diff_path(raw):
    s = raw.rstrip('\t')
    if s.startswith('"') and s.endswith('"') and len(s) >= 2:
        inner = s[1:-1]
        buf = bytearray()
        i = 0
        n = len(inner)
        while i < n:
            ch = inner[i]
            if ch == '\\' and i + 1 < n:
                nxt = inner[i + 1]
                if nxt in _DIFF_ESCAPES:
                    buf.append(_DIFF_ESCAPES[nxt])
                    i += 2
                    continue
                if nxt in '0123' and i + 3 < n and all(c in '01234567' for c in inner[i + 2:i + 4]):
                    buf.append(int(inner[i + 1:i + 4], 8))
                    i += 4
                    continue
            buf.extend(ch.encode('utf-8'))
            i += 1
        s = buf.decode('utf-8', errors='replace')
    if s == '/dev/null':
        return None
    if s.startswith('a/') or s.startswith('b/'):
        s = s[2:]
    return s


def _cancel_pairs(items, key_fn, common_counts):
    remaining_counts = Counter(common_counts)
    out = []
    for item in items:
        k = key_fn(item)
        if remaining_counts[k] > 0:
            remaining_counts[k] -= 1
        else:
            out.append(item)
    return out


def changed_definitions(repo, base, head=None, exclude=()):
    """Find removed, signature-changed, and added definitions between base and head (or working tree)."""
    check_ref(base)
    if head is not None:
        check_ref(head)
    diff_range = base if head is None else f'{base}...{head}'
    diff_out = rc.run(
        ['git', '-c', 'core.quotepath=off', 'diff', '--no-color', '--no-ext-diff', '--no-textconv',
         '--src-prefix=a/', '--dst-prefix=b/', '--no-renames', '-U0', diff_range, '--'],
        cwd=repo,
    ).stdout

    minus_entries = {}
    plus_entries = {}
    current_file = None
    minus_file = None
    plus_file = None
    in_hunk = False
    skip_file = False

    for raw_line in diff_out.split('\n'):
        line = raw_line.rstrip('\r')
        if line.startswith('diff --git '):
            current_file = None
            minus_file = None
            plus_file = None
            in_hunk = False
            skip_file = False
            continue
        if not in_hunk:
            if (line.startswith('new file mode 120000')
                    or line.startswith('deleted file mode 120000')
                    or (line.startswith('index ') and line.endswith(' 120000'))):
                skip_file = True
            elif line.startswith('--- '):
                minus_file = _parse_diff_path(line[4:])
            elif line.startswith('+++ '):
                plus_file = _parse_diff_path(line[4:])
            elif line.startswith('@@'):
                current_file = plus_file or minus_file
                in_hunk = True
            continue
        if line.startswith('@@') or line.startswith('\\'):
            continue
        if line.startswith('-'):
            if not skip_file and current_file and not _ignored(current_file, exclude):
                _record_def(minus_entries, current_file, line[1:])
            continue
        if line.startswith('+'):
            if not skip_file and current_file and not _ignored(current_file, exclude):
                _record_def(plus_entries, current_file, line[1:])
            continue
        if line.startswith(' '):
            continue
        in_hunk = False

    if head is None:
        real_repo = os.path.realpath(repo)
        untracked = rc.run(['git', 'ls-files', '-z', '--others', '--exclude-standard'], cwd=repo).stdout
        for entry in untracked.split('\0'):
            if not entry:
                continue
            rel = entry.replace('\\', '/')
            if _ignored(rel, exclude):
                continue
            text = _safe_read_untracked(repo, real_repo, rel, exclude)
            if text is None:
                continue
            for raw_text_line in text.split('\n'):
                _record_def(plus_entries, rel, raw_text_line.rstrip('\r'))

    results = []
    for sym in set(minus_entries) | set(plus_entries):
        m_list = minus_entries.get(sym, [])
        p_list = plus_entries.get(sym, [])
        same_file = Counter(m_list) & Counter(p_list)
        rem_m1 = _cancel_pairs(m_list, lambda item: item, same_file)
        rem_p1 = _cancel_pairs(p_list, lambda item: item, same_file)
        in_place = {f for f, _ in rem_m1} & {f for f, _ in rem_p1}
        m_other = [item for item in rem_m1 if item[0] not in in_place]
        p_other = [item for item in rem_p1 if item[0] not in in_place]
        cross_file = Counter(s for _, s in m_other) & Counter(s for _, s in p_other)
        rem_m = [item for item in rem_m1 if item[0] in in_place] + _cancel_pairs(m_other, lambda item: item[1], cross_file)
        rem_p = [item for item in rem_p1 if item[0] in in_place] + _cancel_pairs(p_other, lambda item: item[1], cross_file)

        if not rem_m and not rem_p:
            continue
        if rem_m and not rem_p:
            kind = 'removed'
            files = sorted({f for f, _ in rem_m})
        elif not rem_m and rem_p:
            kind = 'added'
            files = sorted({f for f, _ in rem_p})
        else:
            kind = 'changed'
            files = sorted({f for f, _ in rem_m} | {f for f, _ in rem_p})
        results.append({'symbol': sym, 'kind': kind, 'files': files})

    results.sort(key=lambda item: (KIND_ORDER[item['kind']], item['symbol']))
    return results


def _usage_entries(repo, symbol, exclude=(), ref=None, profile=None, def_files=None):
    """Find whole-word usages of symbol via git grep, returning (path, formatted) pairs."""
    if not symbol or not re.fullmatch(r'\w+', symbol):
        raise rc.RgsError(f'invalid symbol: {symbol!r}', 2)
    profile = profile or rc.DEFAULT_PROFILE
    def_file_set = None if def_files is None else {f.replace('\\', '/') for f in def_files}
    cmd = ['git', '-c', 'core.quotepath=off', '-c', 'grep.column=false',
           'grep', '-n', '-z', '-w', '-I', '--no-color']
    if ref is None:
        cmd.append('--untracked')
        real_repo = os.path.realpath(repo)
    else:
        check_ref(ref)
        real_repo = None
    cmd.extend(['-e', symbol])
    if ref is not None:
        cmd.append(ref)
    cmd.append('--')

    proc = rc.run(cmd, cwd=repo, check=False)
    if proc.returncode not in (0, 1):
        raise rc.RgsError(f'git grep failed ({proc.returncode}): {(proc.stderr or "").strip()[:800]}')
    if proc.returncode == 1 or not proc.stdout:
        return []

    ref_prefix = f'{ref}:' if ref is not None else None
    found = []
    for raw_line in proc.stdout.split('\n'):
        line = raw_line.rstrip('\r')
        if not line:
            continue
        parts = line.split('\0', 2)
        if len(parts) != 3:
            continue
        path_part, lineno, raw_text = parts
        if ref_prefix and path_part.startswith(ref_prefix):
            path_part = path_part[len(ref_prefix):]
        path = path_part.replace('\\', '/')
        if _ignored(path, exclude):
            continue
        if ref is None and not _safe_worktree_file(repo, real_repo, path, exclude):
            continue
        is_def = _extract_def_name(raw_text) == symbol
        if is_def and (def_file_set is None or path in def_file_set):
            continue
        stripped = raw_text.strip()
        if secret_scan.scan_text(stripped, profile=profile):
            snippet = '<redacted: possible secret>'
        else:
            snippet = stripped[:160]
        found.append((path, f'{path}:{lineno}: {snippet}'))
    return found


def usages(repo, symbol, exclude=(), ref=None, profile=None, def_files=None):
    """Find whole-word usages of symbol via git grep, excluding exclude paths and definition lines.

    When def_files is None, any line matching a definition of symbol is excluded; when provided,
    only definition lines in those files are excluded.
    """
    return [formatted for _, formatted in _usage_entries(
        repo, symbol, exclude=exclude, ref=ref, profile=profile, def_files=def_files,
    )]


def _changed_file_set(repo, base, head, exclude):
    diff_range = base if head is None else f'{base}...{head}'
    out = rc.run(
        ['git', '-c', 'core.quotepath=off', 'diff', '--name-only', '--no-ext-diff', '--no-renames', '-z', diff_range, '--'],
        cwd=repo,
    ).stdout
    files = {p.replace('\\', '/') for p in out.split('\0') if p}
    if head is None:
        untracked = rc.run(['git', 'ls-files', '-z', '--others', '--exclude-standard'], cwd=repo).stdout
        for p in untracked.split('\0'):
            if p:
                files.add(p.replace('\\', '/'))
    return {f for f in files if not _ignored(f, exclude)}


def build(repo, base, head=None, exclude=(), limits=LIMITS, profile=None):
    """Build the full impact index dictionary for changed definitions and their usages."""
    profile = profile or rc.DEFAULT_PROFILE
    merged_limits = {**LIMITS, **(limits or {})}
    max_symbols = merged_limits['symbols']
    per_symbol = merged_limits['per_symbol']

    defs = changed_definitions(repo, base, head=head, exclude=exclude)
    changed_files = _changed_file_set(repo, base, head, exclude)
    kept_defs = defs[:max_symbols]
    omitted_symbols = max(0, len(defs) - len(kept_defs))

    symbols = []
    external_callers = 0
    for entry in kept_defs:
        all_entries = _usage_entries(
            repo, entry['symbol'], exclude=exclude, ref=head, profile=profile,
            def_files=entry['files'],
        )
        external = sum(1 for path, _ in all_entries if path not in changed_files)
        if entry['kind'] in ('removed', 'changed') and external > 0:
            external_callers += 1
        kept_entries = all_entries[:per_symbol]
        symbols.append({
            'symbol': entry['symbol'],
            'kind': entry['kind'],
            'files': entry['files'],
            'usages': [formatted for _, formatted in kept_entries],
            'usage_paths': [path for path, _ in kept_entries],
            'usages_total': len(all_entries),
            'external': external,
        })

    return {
        'base': base,
        'head': head or 'WORKTREE',
        'symbols': symbols,
        'omitted_symbols': omitted_symbols,
        'external_callers': external_callers,
        'changed_files': sorted(changed_files),
        'limits': merged_limits,
    }


def _code_span(text):
    if '`' not in text:
        return f'`{text}`'
    ticks = '``'
    while ticks in text:
        ticks += '`'
    return f'{ticks} {text} {ticks}'


def render(index):
    """Render an impact index dictionary as Markdown, enforcing the configured byte cap."""
    lines = [
        '# 影響面索引',
        '',
        '這份索引由 `git grep` 產生，只是審查的起點：動態呼叫、反射、字串組出的名稱不會被列出，索引外仍可能有使用處。',
    ]
    symbols = index.get('symbols') or []
    changed_files = set(index.get('changed_files') or [])
    has_changed_files = 'changed_files' in index

    if not symbols:
        lines.extend(['', '沒有偵測到新增、刪除或簽名變更的定義。'])
    else:
        for entry in symbols:
            kind_label = KIND_LABEL.get(entry['kind'], entry['kind'])
            files_str = '、'.join(_code_span(f) for f in entry['files'])
            lines.extend(['', f'### {entry["symbol"]}（{kind_label}；定義在 {files_str}）', ''])
            local_changed = changed_files if has_changed_files else set(entry['files'])
            entry_usages = entry.get('usages') or []
            usage_paths = entry.get('usage_paths')
            if not entry_usages:
                lines.append('- （沒有找到使用處）')
            else:
                for i, u in enumerate(entry_usages):
                    path = usage_paths[i] if usage_paths is not None and i < len(usage_paths) else u.split(':', 1)[0]
                    prefix = '[外部] ' if path not in local_changed else ''
                    lines.append(f'- {prefix}{_code_span(u)}')
            total = entry.get('usages_total', len(entry_usages))
            if total > len(entry_usages):
                lines.append(f'- 另有 {total - len(entry_usages)} 處未列出')

    omitted = index.get('omitted_symbols', 0)
    if omitted > 0:
        lines.extend(['', f'另有 {omitted} 個符號未列出'])

    text = '\n'.join(lines) + '\n'
    max_bytes = (index.get('limits') or {}).get('bytes', LIMITS['bytes'])
    if len(text.encode('utf-8')) <= max_bytes:
        return text

    notice = '（索引超過 6 KB，以下省略）\n'
    notice_bytes = len(notice.encode('utf-8'))
    budget = max(0, max_bytes - notice_bytes)
    kept = []
    used = 0
    for raw_line in text[:-1].split('\n'):
        lb = len((raw_line + '\n').encode('utf-8'))
        if used + lb > budget:
            break
        kept.append(raw_line)
        used += lb
    prefix_text = '\n'.join(kept).rstrip('\n')
    if prefix_text:
        candidate = prefix_text + '\n\n' + notice
        if len(candidate.encode('utf-8')) <= max_bytes:
            return candidate
        return prefix_text + '\n' + notice
    return notice.encode('utf-8')[:max_bytes].decode('utf-8', errors='ignore')


def main():
    rc.setup_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--base', required=True)
    ap.add_argument('--head', default=None)
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    try:
        repo = rc.repo_root('.')
        try:
            main_repo = rc.main_checkout('.')
            profile, _ = rc.load_profile(main_repo)
        except rc.RgsError:
            profile = rc.DEFAULT_PROFILE
        index = build(repo, args.base, head=args.head, exclude=exclude_from(profile), profile=profile)
    except rc.RgsError as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False))
        return e.code
    if args.json:
        rc.emit(index)
    else:
        sys.stdout.write(render(index))
    return rc.EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
