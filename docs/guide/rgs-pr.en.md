[繁體中文](rgs-pr.md) | **English** · [Back to README](../../README.en.md)

# Tutorial 2: several milestones with /rgs-pr

**1. Initialise (once per project)**

```
/rgs-pr init
```

This sets up the environment check, `profile.json`, the knowledge base and the permission rules (see [First use in a project](setup.en.md#first-use-in-a-project)). Claude asks before committing these files to the base branch.

**2. Requirements and design**

```
/rgs-pr plan add a favourites page, a restaurant detail page and sharing; favourites must work offline
```

Claude then:

- asks all open questions at once
- writes `docs/rgs/requirements.md`, where every requirement has an ID (R-1, R-2…) and acceptance criteria
- sends sub-agents to study the code architecture and the tests/CI
- writes `docs/rgs/design.md`: verified facts, decision log, risks, milestones M0…Mn, traceability matrix, status overview

**Your part**: read the design and reply "approved" or ask for changes. No code is written before you approve.

**3. Run a milestone**

```
/rgs-pr run M1
```

1. Claude writes the M1 spec.
2. A sub-agent starts Gemini and runs the quick tests.
3. Claude reviews the diff. If it fails, Claude writes fix notes and Gemini revises.
4. A sub-agent runs full verification, updates the knowledge base and README (including real test counts), saves the spec under `docs/rgs/specs/`, pushes the branch and opens the PR.
5. agy runs the merge-gate review in a fresh, read-only conversation, with one subagent per lens. The input includes an impact index (where the changed definitions are used across the repo), which the correctness and architecture lenses check first. The report is posted as a PR comment.
6. Claude rules on each finding in `docs/rgs/reviews/PR-<N>.md`: adopted, rejected (with a reason), or deferred to a milestone (with a reason). Adopted findings go back to Gemini, followed by a re-review.
7. When no blocker or major finding is open, Claude tells you "PR #N is ready to merge". It includes the verdict, a summary of the rulings, the test counts and anything not yet verified.

**Your part**: look at the PR and the review comment on GitHub, then **merge it yourself**. Claude never runs `gh pr merge`.

**4. Tell Claude after merging**

```
I merged PR #12, please continue with M2
```

Claude then:

- syncs the base branch and removes M1's worktree and branch
- records new decisions, conventions and pitfalls in the knowledge base
- updates the design's status overview and traceability matrix
- starts M2

**Stacked milestones**: if M2 depends on an unmerged M1, Claude stacks M2 on M1's branch (`--stack-on`), so work does not wait for your merge. Once M1 is merged, Claude runs `retarget` to move M2's PR onto the base branch (rebasing first after a squash merge), and only then deletes M1's branch.

**5. Release**

```
/rgs-pr release 1.2.0
```

1. A sub-agent audits docs against code: test counts, version numbers, commands, paths, secrets.
2. The problems it finds are fixed.
3. The version bump goes through the normal PR flow, and you merge it.
4. Artifacts are built from the merged commit, SHA-256 hashes are computed, and release notes are written.
5. **Claude asks you to confirm before creating the GitHub release**, and offers a draft-only release.
