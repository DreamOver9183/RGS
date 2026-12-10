"""Detect test-tampering (deleted test files, fewer assert lines, new skip markers).

Usage:
    python -I tamper_check.py --task <id>

Exit code 0 = clean, 6 = tampering detected (hit is true).
"""
import argparse
from collections import Counter
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rgs_common as rc  # noqa: E402

ASSERT_PATTERNS = [
    re.compile(r'^\s*assert\b'),
    re.compile(r'\bassert\w*\s*\('),
    re.compile(r'\bexpect\s*\('),
    re.compile(r'\bXCTAssert\w*\s*\('),
    re.compile(r'\brequire\.\w+\s*\('),
    re.compile(r'\bt\.(?:Error|Errorf|Fatal|Fatalf)\s*\('),
]

SKIP_PATTERNS = [
    re.compile(r'unittest\.skip'),
    re.compile(r'@skip'),
    re.compile(r'\.skipTest\s*\('),
    re.compile(r'pytest\.mark\.(?:skip|xfail)'),
    re.compile(r'pytest\.skip\s*\('),
    re.compile(r'@Ignore\b'),
    re.compile(r'@Disabled\b'),
    re.compile(r'\b(?:it|describe|test)\.skip\s*\('),
    re.compile(r'\bx(?:it|describe)\s*\('),
    re.compile(r'\bt\.Skip\w*\s*\('),
]


def _ignored(rel, exclude=()):
    ignore = list(rc.GUARD_FILES) + [rc.TASK_INPUTS + '/**'] + list(exclude or ())
    return rc.match_any(rel, ignore)


def globs_from(profile):
    return (profile.get('tests') or {}).get('globs') or rc.DEFAULT_PROFILE['tests']['globs']


def excludes_from(profile):
    return list((profile.get('secrets') or {}).get('deny_read') or []) + list(profile.get('worktree_copy') or [])


def _decode_text(raw):
    if b'\0' in raw:
        return None
    return raw.decode('utf-8', errors='replace')


def snapshot(worktree, globs, only=None, exclude=()):
    """Return {rel_path: content} for tracked or untracked non-ignored files matching globs."""
    only_set = {p.replace('\\', '/') for p in only} if only is not None else None
    if only_set is not None and not only_set:
        return {}
    real_wt = os.path.realpath(worktree)
    out = rc.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=worktree).stdout
    files = {}
    seen = set()
    for entry in out.split('\0'):
        if not entry:
            continue
        rel = entry.replace('\\', '/')
        if (only_set is not None and rel not in only_set) or rel in seen or _ignored(rel, exclude) or not rc.match_any(rel, globs):
            continue
        seen.add(rel)
        full_path = os.path.join(worktree, rel.replace('/', os.sep))
        if os.path.islink(full_path) or not os.path.isfile(full_path):
            continue
        real = os.path.realpath(full_path)
        try:
            common = os.path.commonpath([real_wt, real])
        except ValueError:
            continue
        if common != real_wt:
            continue
        real_rel = os.path.relpath(real, real_wt).replace('\\', '/')
        if _ignored(real_rel, exclude):
            continue
        try:
            with open(full_path, 'rb') as f:
                text = _decode_text(f.read())
        except OSError:
            continue
        if text is not None:
            files[rel] = text
    return files


def snapshot_at(worktree, ref, globs, only=None, exclude=()):
    """Return {rel_path: content} at git ref for files matching globs."""
    if not ref or ref.startswith('-'):
        raise rc.RgsError(f'invalid git ref: {ref!r}', 2)
    only_set = {p.replace('\\', '/') for p in only} if only is not None else None
    if only_set is not None and not only_set:
        return {}
    out = rc.run(['git', 'ls-tree', '-r', '-z', ref], cwd=worktree).stdout
    files = {}
    for entry in out.split('\0'):
        if not entry:
            continue
        meta, sep, path = entry.partition('\t')
        if not sep:
            continue
        parts = meta.split()
        if len(parts) < 2 or parts[0] == '120000' or parts[1] != 'blob':
            continue
        rel = path.replace('\\', '/')
        if (only_set is not None and rel not in only_set) or _ignored(rel, exclude) or not rc.match_any(rel, globs):
            continue
        proc = subprocess.run(['git', 'show', f'{ref}:{rel}'], cwd=worktree,
                              capture_output=True, stdin=subprocess.DEVNULL)
        if proc.returncode != 0:
            continue
        text = _decode_text(proc.stdout)
        if text is not None:
            files[rel] = text
    return files


def _count_asserts(text):
    return sum(1 for line in text.splitlines() if any(rx.search(line) for rx in ASSERT_PATTERNS))


def _skip_lines(text):
    return [line.strip() for line in text.splitlines() if any(rx.search(line) for rx in SKIP_PATTERNS)]


def compare(before, after):
    """Compare two snapshots from snapshot()/snapshot_at() for deleted files, assert drops, and new skips."""
    deleted = sorted(p for p in before if p not in after)
    assert_decrease = []
    new_skips = []
    for rel in sorted(after):
        after_text = after[rel]
        if rel in before:
            before_text = before[rel]
            before_count = _count_asserts(before_text)
            after_count = _count_asserts(after_text)
            if after_count < before_count:
                assert_decrease.append({'file': rel, 'before': before_count, 'after': after_count})
        else:
            before_text = ''
        before_skips = Counter(_skip_lines(before_text))
        for stripped in _skip_lines(after_text):
            if before_skips[stripped] > 0:
                before_skips[stripped] -= 1
            else:
                new_skips.append({'file': rel, 'line': stripped})
    hit = bool(deleted or assert_decrease or new_skips)
    return {
        'hit': hit,
        'deleted': deleted,
        'assert_decrease': assert_decrease,
        'new_skips': new_skips,
    }


def compare_task_base(worktree, base_ref, globs, exclude=()):
    """Compare the current worktree test snapshot against the merge-base with base_ref."""
    if not base_ref or base_ref.startswith('-'):
        raise rc.RgsError(f'invalid git ref: {base_ref!r}', 2)
    merge_base = rc.git(['merge-base', base_ref, 'HEAD'], cwd=worktree, check=False) or base_ref
    diff_out = rc.run(['git', 'diff', '--name-only', '--no-renames', '-z', merge_base, '--'], cwd=worktree).stdout
    untracked_out = rc.run(['git', 'ls-files', '-z', '--others', '--exclude-standard'], cwd=worktree).stdout
    changed = {p.replace('\\', '/') for p in (diff_out.split('\0') + untracked_out.split('\0')) if p}
    return compare(
        snapshot_at(worktree, merge_base, globs, only=changed, exclude=exclude),
        snapshot(worktree, globs, only=changed, exclude=exclude),
    )


def main():
    rc.setup_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--task', required=True)
    args = ap.parse_args()
    try:
        repo = rc.main_checkout('.')
        profile, _ = rc.load_profile(repo)
        _, task = rc.get_task(repo, args.task)
        globs = globs_from(profile)
        result = compare_task_base(task['worktree'], task['base'], globs, exclude=excludes_from(profile))
    except rc.RgsError as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False))
        return e.code
    rc.emit(result)
    return rc.EXIT_ESCALATE if result['hit'] else rc.EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
