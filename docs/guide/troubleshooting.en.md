[繁體中文](troubleshooting.md) | **English** · [Back to README](../../README.en.md)

# Troubleshooting

| Situation | Cause and fix |
| :-- | :-- |
| The commands don't appear under `/` | Start a new session after installing; check that `~/.claude/skills/` has the four folders (`rgs-core`, `rgs-main`, `rgs-pr`, `rgs-facet`) |
| A permission prompt at every step | Add the rules from `doctor.py --init` to `.claude/settings.json`. The path in the rule must match the command exactly, including quotes and slashes |
| ⚠️ agy quota exhausted | Use `status` to resume once quota is back, or add fallback models to `models` in the profile |
| Gemini keeps getting blocked by the guard | Look at `guard_denials` in the report. To change a file outside the list, Claude decides whether to widen the list; to run a command, Claude runs it instead |
| `land` rejected (branch protection) | The repo does not allow direct pushes to main; use `/rgs-pr` |
| Garbled Chinese output | The Windows console uses cp950; the scripts handle it. In your own scripts, pass `encoding='utf-8'` |

See [`references/troubleshooting.md`](../../skills/rgs-core/references/troubleshooting.md) for more. The reference documents are written in Traditional Chinese.
