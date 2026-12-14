[繁體中文](development.md) | **English** · [Back to README](../../README.en.md)

# Repository layout and development

```
skills/
  rgs-main/SKILL.md      /rgs-main workflow
  rgs-pr/SKILL.md        /rgs-pr workflow and subcommands
  rgs-facet/             /rgs-facet cross-model plan review
    SKILL.md             /rgs-facet workflow and review loop
    references/          review prompt, summary and appendix format spec, verdict schema
    scripts/             facet_review.py, prompt.py, verdict.py, guard_agy.py
    tests/               unit tests (fake_agy.py stands in for agy)
  rgs-core/              shared core (no SKILL.md, so it is not a command)
    roles.md             roles and hard rules
    references/          gates and review standards, verified agy behaviour, sub-agent briefs, delegation, troubleshooting, script reference
    templates/           spec, requirements, design, fix notes, review note, PR, release notes, knowledge-base skeleton, implementer and reviewer rules, profile example, prompts
    scripts/             rgs.py, rgs_common.py, review.py, guard.py, doctor.py, batch.py, digest.py, scope_check.py,
                         secret_scan.py, tamper_check.py, autofix_notes.py, impact_index.py, metrics.py
    tests/               unit and integration tests (fake_agy.py stands in for agy, fake_gh.py for gh)
docs/origins/            source material the workflow was distilled from (local paths removed)
  facet/                 rgs-facet preflight test records and analysis
install.ps1
```

Run the tests:

```bash
python -m unittest discover -s skills/rgs-core/tests
python -m unittest discover -s skills/rgs-facet/tests
```

The tests never call the real agy or GitHub and use no quota. The integration tests build a temp repo with a bare remote and run the full flows:

- prepare → implement → fix → check → land
- ship, opening PRs, stacked PRs, review comments, and retarget

To adjust the workflow:

- rules and standards live under `skills/rgs-core/`
- instructions for Gemini live in `templates/` and `templates/prompts/`; a project can override any of them with a file of the same name in `<project>/.rgs/templates/`
- rerun the tests after changing a script
