[繁體中文](configuration.md) | **English** · [Back to README](../../README.en.md)

# Files that appear in your project

| Location | Contents | In git |
| :-- | :-- | :-- |
| `.rgs/profile.json` | Project settings | Recommended |
| `.rgs/.gitignore` | Excludes the three entries below | Recommended |
| `.rgs/state.json` | Task state, for resuming | No |
| `.rgs/runs/<task>/` | Spec drafts, prompts, raw agy output, test logs, review reports | No |
| `.rgs/metrics.jsonl` | Local telemetry: model, outcome, time and token counts of each delegation (no prompts or paths), summarised by `rgs.py status --metrics` | No |
| `docs/rgs/` | `/rgs-pr` requirements, design, milestone specs, review rulings | Yes |
| `<project>.rgs/` (next to the project) | Worktrees in progress, removed when tasks finish | — |

# Configuration reference: .rgs/profile.json

`doctor.py --init` drafts the file; any field you leave out takes its default. For a full example, see [`templates/profile.example.json`](../../skills/rgs-core/templates/profile.example.json).

| Field | Default | Meaning |
| :-- | :-- | :-- |
| `language.docs` / `commits` | `zh-TW` | Language of the docs and commit messages Claude writes, and of agy's review reports and digests. The prompt templates sent to Gemini are always Traditional Chinese; override them in `.rgs/templates/` |
| `knowledge_base` | `["CLAUDE.md"]` | Knowledge-base files, re-read at the start of every phase |
| `remote` / `base_branch` | `origin` / `main` | Where to push and open PRs |
| `docs_dir` | `docs/rgs` | Where `/rgs-pr` documents go |
| `worktree_root` | `<project>.rgs` next to the project | Where worktrees are created |
| `worktree_copy` | `[]` | Untracked files to copy into each worktree, such as `local.properties`; also treated as secrets |
| `shell` / `env` | `bash` / `{}` | Shell and environment variables for build commands, such as `JAVA_HOME` |
| `secrets.deny_read` | `.env*`, `*.pem`, `*.key`, `*_KEY_*`, `*.keystore`, `*.jks` | Files Gemini may not read and that may never be committed |
| `secrets.patterns` | `[]` | Extra secret regular expressions |
| `commands.quick` / `verify` | detected | Quick checks run every round; full verification before delivery |
| `agy.implementer.models` | `gemini-helium-high`, `gemini-4-hydrogen-high`, `gemini-4-neon-high` | Implementation models. When one runs out of quota or does not exist, the next is used |
| `agy.reviewer.models` / `lenses` | `gemini-4-neon-high`, `gemini-helium-xhigh`, `gemini-4-hydrogen-xhigh` / four lenses | Models and lenses for the merge-gate review |
| `agy.batch` / `agy.digest` | `gemini-helium-low`, `gemini-4-hydrogen-low`; 8 workers / `gemini-helium-high`, `gemini-4-hydrogen-high`; 4 workers | Models and parallelism for delegation |
| `agy.max_fix_rounds` | `4` | Fix-round limit (automatic and manual rounds together) |
| `agy.auto_fix_rounds` | `2` | Maximum automatic fix rounds per `rgs.py autofix` run |
| `review.exclude` | `[]` | Paths left out of the impact index (for example a folder of reference material) |
| `tests.globs` | `test_*.py`, `tests/**`, `*Test.kt`, `*.test.ts` and more | Which files count as tests (the scope of the test-tampering check) |
| `agy.fresh_after_input_tokens` | `400000` | Start a fresh Gemini conversation once a resumed one has used this many input tokens |
| `pr.post_review_comment` | `true` | Whether to post the review report on the PR |
