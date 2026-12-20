# RGS skills: Claude × Gemini pair development

[繁體中文](README.md) | **English**

A collaborative workflow spanning three Claude Code skills that let Claude direct Gemini, through the Antigravity CLI `agy`, to write code and review plans. In `/rgs-main` and `/rgs-pr`, Claude plans and reviews, Gemini implements, and Claude's sub-agents handle chores such as tests, docs and git; `/rgs-facet` runs in Plan mode to have Gemini independently review Claude's implementation plan from three angles. Every step has a quality gate, and work can resume where it stopped.

The workflow comes from two real projects, an Android app and a RimWorld mod. The pitfalls hit along the way are built into the scripts and rules.

## What it is

| Role | Does | Does not |
| :-- | :-- | :-- |
| You | State requirements, approve the design, merge PRs on GitHub, approve releases | — |
| Claude (main conversation) | Clarifies requirements, writes specs and fix notes, reviews Gemini's diff, rules on review findings, maintains the knowledge base | Write product code itself |
| Gemini (agy) | Implements the spec, applies fix notes | Run shell or git, change files outside the spec, read secret files |
| agy reviewer | Fresh, read-only conversation that reviews in parallel along four lenses: security, correctness, architecture, spec | Write any file |
| agy plan reviewer (rgs-facet) | Reviews plans from three lenses (logic, gaps, verifiability) in an empty temporary workspace, returning only structured results (sealed guard); Gemini first, then the fallback models in order when a call fails | Write or read any files |
| Claude sub-agents | Run agy, run tests, update docs, commit, open PRs | Fix code; they stop and report on failure |

Why this split? Gemini is cheap and can write code for a long time, but it cannot build or run tests, and it sometimes gets things wrong or goes out of scope. Claude is good at making requirements precise and holding the quality bar. So Claude writes only specs and reviews. Which files Gemini may change is enforced by a hook, not merely requested in a prompt.

## Which of the three commands to use

| | `/rgs-main` | `/rgs-pr` | `/rgs-facet` |
| :-- | :-- | :-- | :-- |
| For | Small features, bug fixes, solo repos | Several features or screens; needs requirements and design docs; needs human checkpoints | Before starting implementation, having another model thoroughly vet the plan |
| Flow | Spec → Gemini implements → Claude reviews and tests → push to main on pass | Requirements → design (you approve) → milestones → Gemini implements → Claude reviews → PR → independent agy review → **you merge** → knowledge capture → release | Draft in Plan mode → submit to three review lenses → Claude rules on findings, revises, and resubmits (up to 3 rounds) → delivers plan with review summary via a single ExitPlanMode |
| On failure | Claude writes fix notes, Gemini revises, Claude reviews again | Same; every agy finding is ruled on by Claude and recorded | Claude rules to accept or reject findings, revises the plan and re-reviews; or stops the loop and asks you whether to deliver directly |
| Output | One commit on main | One PR per milestone; `docs/rgs/` keeps requirements, design, specs and review rulings | Plan file in Plan mode (with review summary and appendix) |
| Subcommands | `status`, `batch`, `digest` | `init`, `plan`, `run M<n>`, `merged <PR#>`, `release <version>`, `status`, `batch`, `digest` | None |

If unsure, start with `/rgs-main`. When a task needs several milestones, Claude will suggest switching to `/rgs-pr`. rgs-facet reviews only plans and writes no code; once a plan is approved, you can proceed to implement it with `/rgs-main` or `/rgs-pr`.

## Prerequisites

| Requirement | How to check |
| :-- | :-- |
| [Claude Code](https://claude.com/claude-code) (CLI or desktop) | — |
| Antigravity CLI `agy` 1.5.12 or later (Neon, the default reviewer, needs 1.5.12; Gemini Helium, the default implementer, is confirmed on 1.6.1, and Hydrogen is used when it is not listed; verified up to 1.6.1), signed in | `agy --version`; running `agy` once walks you through sign-in |
| Python 3.10+ (standard library only) | `python --version` |
| git with `user.name` / `user.email` set | `git config user.name` |
| A git remote for the project | `git remote -v` |
| For `/rgs-pr`: GitHub CLI, signed in | `gh auth status` |

On Windows, the build and test commands in the profile run in Git Bash by default.

## Installation

```bash
git clone https://github.com/DreamOver9183/RGS.git
powershell -ExecutionPolicy Bypass -File RGS/install.ps1
```

The installer creates four junctions under `~/.claude/skills/` that point into this repository, so a later `git pull` updates the skills too. Then **start a new Claude Code session**; typing `/` should list `/rgs-main`, `/rgs-pr`, and `/rgs-facet`.

To uninstall, or to install by hand on macOS / Linux, see [Setup and first use](docs/guide/setup.en.md).

## First use in a project

Open Claude Code in the project folder. The first time you run either command (for a `/rgs-pr` project, start with `/rgs-pr init`), Claude checks the environment (agy version and models, Gemini quota, git identity, remote), drafts `.rgs/profile.json` for you to confirm, and creates a `CLAUDE.md` from a template if the project has no knowledge base.

Claude also lists suggested permission rules. Add them to `permissions.allow` in the project's `.claude/settings.json` so you are not prompted at every step. Claude cannot change its own settings, so this step is yours. For the full steps, see [First use in a project](docs/guide/setup.en.md#first-use-in-a-project).

## Quick start

**Small tasks: `/rgs-main`**

```
/rgs-main add div(a, b) to calc.py, raise ValueError("division by zero") on zero, and add tests
```

Claude writes a spec, Gemini implements it in a separate worktree next to your project, and Claude reviews the diff and runs the tests. If it fails, Claude writes fix notes and Gemini revises; if it passes, it is pushed to main. For risky changes, ask for an independent agy review first (`--gate`). → [Full tutorial](docs/guide/rgs-main.en.md)

**Several milestones: `/rgs-pr`**

```
/rgs-pr init                                 ← once per project
/rgs-pr plan <requirements>                  ← requirements and design, then wait for your approval
/rgs-pr run M1                               ← implement, review, open the PR, agy merge-gate review
I merged PR #12, please continue with M2     ← tell Claude after you merge on GitHub
/rgs-pr release 1.2.0                        ← audit, artifacts, release notes; asks you before creating it
```

Your part: approve the design; look at the PR and the review comment on GitHub, then **merge it yourself**. Claude never runs `gh pr merge`. → [Full tutorial](docs/guide/rgs-pr.en.md)

**Plan review: `/rgs-facet`**

```
/rgs-facet <task to plan>
```

Claude drafts a plan in Plan mode and has Gemini review it from three lenses (logic, gaps, verifiability), rules on every finding and revises (up to 3 rounds), then delivers the plan with a review summary. Each review sends the full plan text through agy to Google's Antigravity. → [Full guide](docs/guide/rgs-facet.en.md)

**Long documents and bulk data: digest, batch**

```
/rgs-main digest logs/app.log which errors happened before the crash, and why?
/rgs-main batch transliterate the English names in data/names.jsonl into Traditional Chinese
```

agy works read-only in an empty temp folder and cannot reach your project; every digest conclusion is checked against the original file. → [batch and digest](docs/guide/batch-digest.en.md)

## Interruptions and resuming

After Claude hits its usage limit, Gemini runs out of quota, or the computer restarts, run:

```
/rgs-main status
/rgs-pr status
```

Claude reads `.rgs/state.json`, which records each task's worktree, branch, Gemini conversation ID, fix round and current step. For `/rgs-pr` it also reads the design's status table. It then continues from the interrupted step. Saying "my usage is back, please continue" works too.

## When you need to step in

| When | What you do |
| :-- | :-- |
| First use in a project | Confirm the profile's commands and secret list; add the permission rules |
| `/rgs-pr` design is ready | Approve or revise it |
| A `/rgs-pr` PR is ready | Review and merge it on GitHub, then tell Claude |
| More than 4 fix rounds | Decide: switch model, split the task, or let Claude take over |
| Gemini quota exhausted | Decide: switch model, retry later, or let Claude take over |
| Push rejected (branch protection, etc.) | Switch to `/rgs-pr`, or sort out permissions yourself |
| Creating a GitHub release | Confirm the version, artifacts and notes |

Claude never writes product code itself without your consent, and never force-pushes.

## Safety highlights

- **Isolated worktrees**: Gemini works in `<project>.rgs/<task>` next to your project. Your main checkout is untouched.
- **Guard hook**: Gemini may write only the files listed in the spec, may not read secret files, and may run only read-only shell commands. If a run shows the guard did not run, the result is `guard_failed`, never a success.
- **The rgs-facet reviewer cannot read or write files**: it can only return its result from an empty temporary workspace, and snapshots are compared before and after each review.
- **Secret scan**: before every commit, the staged diff is scanned for key patterns and protected file names. A hit stops the commit.
- **No auto-merge, no force push**: you always merge `/rgs-pr` PRs yourself, and `/rgs-main` only fast-forwards.

For the details, see [Safety mechanisms](docs/guide/safety.en.md).

## Detailed docs

| To learn about | Read |
| :-- | :-- |
| Installing, uninstalling, macOS / Linux, first use in a project | [Setup and first use](docs/guide/setup.en.md) |
| The full `/rgs-main` flow (fix rounds, autofix, `--gate`) | [Tutorial: /rgs-main](docs/guide/rgs-main.en.md) |
| The full `/rgs-pr` flow (milestones, stacking, merge gate, releases) | [Tutorial: /rgs-pr](docs/guide/rgs-pr.en.md) |
| `/rgs-facet` parameters, fallback models, failure handling, Plan mode permissions | [Tutorial: /rgs-facet](docs/guide/rgs-facet.en.md) |
| digest and batch in detail | [batch and digest](docs/guide/batch-digest.en.md) |
| `.rgs/profile.json` fields and the files that appear in your project | [Configuration and project files](docs/guide/configuration.en.md) |
| Worktrees, the guard, the rgs-facet four-layer defense | [Safety mechanisms](docs/guide/safety.en.md) |
| Common problems and fixes | [Troubleshooting](docs/guide/troubleshooting.en.md) |
| What each agy version was tested with, and limits | [What has been verified, and limits](docs/guide/verification.en.md) |
| Repository layout, running the tests, adjusting the workflow | [Repository layout and development](docs/guide/development.en.md) |
| Rules for Claude, quality gates, script options and exit codes (Traditional Chinese) | [`skills/rgs-core/references/`](skills/rgs-core/references/) |

## What has been verified

- Tested with real agy on Windows 11, most recently on agy 1.6.1; macOS / Linux are not verified yet.
- agy upgrades can change its behaviour, so run `doctor.py --probe` after an upgrade.
- Gemini's review findings are advice. Claude rules on each one, and you decide what gets merged.

For what each agy version was tested with, and what has not been rerun, see [What has been verified, and limits](docs/guide/verification.en.md).
