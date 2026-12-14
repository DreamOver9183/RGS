[繁體中文](safety.md) | **English** · [Back to README](../../README.en.md)

# Safety mechanisms

- **Isolated worktrees**: Gemini works in `<project>.rgs/<task>` next to your project. The merge-gate review runs in a separate detached worktree. Your main checkout is untouched. Worktrees are deliberately kept out of `%TEMP%`, because Windows Smart App Control blocks test DLLs there, and a run of "0 tests" looks like a pass.
- **Guard hook**: agy's global settings auto-run every tool, and `--mode plan` does not block writes either. So rgs places a PreToolUse hook (`.agents/hooks.json` → `rgs-guard.py`) in the worktree. It:
  - allows writes only to the files listed in the spec
  - allows only read-only listing and search shell commands, with no chaining or redirection
  - blocks reading secret files
  - applies the same limits to subagents
  - denies everything if the guard program itself fails
  - since agy 1.5.25, agy lets a tool call through when the hook **cannot run** (for example a missing interpreter), so rgs self-tests the hook before every call and afterwards checks agy's log and matches agy's transcript against the guard log; if any tool call skipped the guard, the result is `guard_failed`, never a success
- **rgs-facet four-layer defense**:
  1. **Script-enforced parameters**: `facet_review.py` validates and locks arguments, banning flags like `--mode`, `--sandbox`, `--add-dir`, `--continue`, and requiring every reviewer model to be a full ID starting with `gemini-`, `gpt-oss-` or `claude-` (agy's default model may be Claude, so `--model` is never omitted). Models that write code must still start with `gemini-`.
  2. **Sealed temporary workspace**: The reviewer runs in an isolated, empty temporary directory with a sealed PreToolUse hook allowing only `finish` and `wait`, strictly blocking all tools (reading, writing, shell, subagents).
  3. **Snapshot diff comparison**: Pre- and post-call snapshots of both the repo and workspace; any detected modifications immediately trigger `workspace_modified` and halt.
  4. **Claude-side guard**: PreToolUse hook `guard_agy.py` blocks direct execution of raw `agy` by Claude. Limitation: active only when rgs-facet is installed in user scope (`~/.claude/skills/`, the default of `install.ps1`); this serves as a second line of defense, while read-only safety on the agy side is guaranteed by the sealed guard.
  - **Out of scope**: Files ignored by `.gitignore` and files outside the repo are not tracked by snapshots; if you edit project files during review execution, the snapshot detects it and halts.
- **No trust in self-reports**: agy can report SUCCESS on a timeout, a denied tool, or a subagent that never replied. The scripts judge success from the actual output, the git diff, the scope check and the test results.
- **Secret scan**: before every commit, the staged diff is scanned for key patterns and protected file names. A hit stops the commit.
- **No auto-merge, no force push**: you always merge `/rgs-pr` PRs yourself, and `/rgs-main` only fast-forwards.
