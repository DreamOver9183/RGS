[繁體中文](rgs-facet.md) | **English** · [Back to README](../../README.en.md)

# Tutorial 3: reviewing plans with /rgs-facet

Best used before starting implementation, when you want another model (Gemini first) to rigorously vet your implementation plan.

> [!IMPORTANT]
> **Submission consent and data privacy**: Running a review sends the full plan text through the Antigravity CLI to Google's Antigravity service, where a model from the fallback list (Gemini or Claude) reviews it. When you explicitly type `/rgs-facet` or ask for a cross-model plan review, that is treated as consent. If Claude automatically loads the skill based on its description, it confirms with you in a single sentence before the first submission: "Will send the full plan text through agy to Google's Antigravity for review, okay?".

**1. Start and draft**

```
/rgs-facet <task to plan>
```

Claude then:
1. Enters Plan mode (if not already in it).
2. Runs a quick environment check: `python -I <core>/scripts/doctor.py --flow facet --models <REVIEWER_MODELS> --quick`.
3. Reads code and docs (reconnaissance), clarifying ambiguities (asks all questions at once using AskUserQuestion).
4. Drafts plan v1 in the Plan mode plan file (covering goals, steps, acceptance criteria, proof commands, risks, and assumption list). Ends with an `<!-- facet:appendix -->` marker (appendix contents are automatically stripped and never sent to the reviewer).

**2. Review loop**

Each round reviews sequentially across three lenses, one at a time (not in parallel):
- `logic`: checks logical contradictions, dependency ordering, and feasibility
- `gaps`: checks missing scenarios, unhandled edge cases, and undefined error handling
- `verifiability`: checks whether steps are verifiable with concrete proof commands

Each lens takes about 1–2 minutes per run, longer for longer plans (measured on agy 1.6.1 on 2026-12-20 with a plan of about 1,400 characters: first choice `gemini-4-neon-high`, 67–106 seconds; second choice `gemini-helium-xhigh`, 61–80 seconds; third choice `gemini-4-hydrogen-xhigh`, 79–119 seconds); the time for the fourth choice, `claude-opus-5-5-high`, has not been measured yet. Each run executes in the background. Starting from round 2, the prior round's disposition JSON for that lens is passed in, allowing the reviewer to verify whether previous issues have been resolved.

**3. Ruling and revision**

After completing all three lenses in a round, Claude arbitrates each reviewer finding:
- **Adopted**: suggestions with solid rationale and actionable improvements are adopted, and the plan is revised.
- **Rejected**: findings lacking basis, citing non-existent content, or contradicting your explicit instructions are rejected with reasons.
- **Major decisions**: key choices that would redirect the plan are escalated to you.

If any findings are adopted, Claude revises the plan and advances to the next round (up to 3 rounds). If all three lenses return `APPROVED` in a round, or if arbitration adopts zero findings (arbitration convergence), the review completes.

**4. Delivery**

Once the review finishes, Claude writes the review summary before the `<!-- facet:appendix -->` marker, records per-round review outcomes and the disposition table in the appendix after the marker, and calls `ExitPlanMode` once to present the final plan.

**Parameter configuration**

Parameters are defined at the top of `skills/rgs-facet/SKILL.md` (`REVIEWER_MODELS`, `MAX_ROUNDS`, `AGY_TIMEOUT`, etc.). `REVIEWER_MODELS` is the fallback list, tried in order. The default:

| Order | Model ID | Notes |
| :-- | :-- | :-- |
| 1 | `gemini-4-neon-high` | Gemini 4 Neon (High), available from agy 1.5.12 |
| 2 | `gemini-helium-xhigh` | Gemini Helium (XHigh), confirmed on agy 1.6.1; shares the "Gemini Models" quota with Neon and Hydrogen, so they are usually exhausted when Neon is |
| 3 | `gemini-4-hydrogen-xhigh` | Gemini 4 Hydrogen (XHigh), available from agy 1.5.9; same quota as above |
| 4 | `claude-opus-5-5-high` | Claude Opus 5.5 (High) built into agy; the same family as the Claude that drafts the plan, so **not a cross-model review**, and the summary says so |

To change the models or their order, edit that one line. Every ID must start with `gemini-` or `claude-` (the script also accepts `gpt-oss-`, but agy 1.5.28 no longer offers GPT-OSS) and appear in `agy models`. agy 1.5.28 removed `gemini-3.8-flash-*`, `gemini-4-argon-*` and `gpt-oss-120b-medium`; when a listed model does not exist, the next one is used automatically (`model_unavailable`). After upgrading or changing models, run:

```bash
python -I <core>/scripts/doctor.py --flow facet --models <REVIEWER_MODELS>
```

**Failures, timeouts, and modifications**

- Any review status other than `ok` does not count as approved.
- **Automatic fallback**: when a model times out (`timeout`; `AGY_TIMEOUT` defaults to 900 seconds per model), hits an agy error (`agy_error`, including exhausted quota, an overloaded server or an interrupted stream), returns no structured output (`empty_output`), or returns output that fails parsing or validation (`parse_error`, `schema_error`), `facet_review.py` moves on to the next model in the list, so the three-lens review keeps going. The review summary names the model each lens actually used and why earlier ones were skipped.
- A model that ran out of quota, does not exist, or timed out is skipped by the later reviews of the same session for 2 hours, so you don't wait for it to fail again; a rerun with a doubled timeout tries the timed-out model again.
- The loop stops only when **every model in the list fails**, with no further automatic retry. If one of them timed out, Claude asks whether to rerun that lens once with a doubled timeout, deliver without cross-model review, or abort.
- If file modifications are detected (`workspace_modified`), the script **never retries or switches models**; it halts immediately and lists the modified files.
- If suspected secrets are found (`secret_suspected`) or the prompt exceeds 30,000 characters (`plan_too_long`), the review is not submitted until you trim or remove the problematic content.
- When the loop halts, Claude asks whether you want to deliver directly without cross-model review (marked as unreviewed in the summary) or abort.

**Raw logs location**

Raw records for each review turn (`prompt.md`, raw agy output, `meta.json`, `guard.log`) are stored in the system temporary directory:
`<temp>/rgs-facet/<session>/r<round>-<lens>/`
The exact path is included in the review summary for inspection.

**Plan mode permissions**

`allowed-tools` only pre-approves commands in the turn that invokes the skill. Each review runs in the background, and every completion notification starts a new turn, so the second and later reviews may each ask for confirmation (not yet tested since the switch to background runs on 2026-10-25). To auto-allow them, add the following rule to `permissions.allow` in your project or global `.claude/settings.json`:

```json
"Bash(python -I C:/Users/<user>/.claude/skills/rgs-facet/scripts/facet_review.py:*)"
```

(`${CLAUDE_SKILL_DIR}` expands to this forward-slash path in testing; replace `<user>` with your username, or use the corresponding home directory path on macOS / Linux. Quote the path if it contains spaces. The rule must match the command Claude actually runs character for character; if you are still prompted, adjust the rule to the command shown in the prompt.)

**Automatic triggering and budget adjustment**

When many skills are installed in your project or global configuration, description truncation due to Claude Code's skill listing budget may prevent natural language auto-triggering; however, explicitly typing `/rgs-facet` is always available. To ensure auto-triggering, configure `skillOverrides` or increase `skillListingBudgetFraction` in `.claude/settings.json` (see official [Skills documentation](https://code.claude.com/docs/en/skills)).
