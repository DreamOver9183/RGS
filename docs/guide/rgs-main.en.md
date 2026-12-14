[繁體中文](rgs-main.md) | **English** · [Back to README](../../README.en.md)

# Tutorial 1: a small task with /rgs-main

Example: add division to `calc.py`.

**1. Hand over the task**

```
/rgs-main add div(a, b) to calc.py, raise ValueError("division by zero") on zero, and add tests
```

**2. Claude writes the spec.** Claude first reads the relevant code and the knowledge base. It then writes `.rgs/runs/add-div/spec.md`, which covers:

- the goal
- the **files that may change** (for example only `calc.py` and `tests/test_calc.py`); Gemini can write only to the files on this list
- implementation notes
- acceptance criteria
- required tests
- relevant past pitfalls

**3. Gemini implements.** Claude creates a separate worktree next to your project, `<project>.rgs/add-div`, on branch `rgs/add-div`, and starts Gemini in the background. A small task takes about 1–3 minutes; a milestone takes about 5–20 minutes. Your main checkout is never touched, so you can keep working.

**4. Claude reviews.** When Gemini finishes, Claude:

- checks that Gemini changed only allowed files, and looks at anything the guard blocked
- reads the whole diff for correctness, compile risks, spec and tests, and project conventions
- runs the profile's quick and verify commands

**5. If it fails, Gemini fixes it.** For example, if the tests miss negative numbers and `0.0`, Claude writes concrete fix notes: the file, the location, and what to change. Gemini applies them in the same conversation, and Claude reviews again. After 4 rounds Claude stops and asks you. When only the tests fail, `rgs.py autofix` can hand the failure output to Gemini automatically (up to 2 rounds; it stops if a fix deletes tests, removes asserts or adds skips), and Claude reviews the diff once the checks pass.

**6. If it passes, it goes to main.** Claude writes the commit message, then:

- runs a secret scan
- commits
- if origin/main moved meanwhile, rebases and reruns the tests
- fast-forward pushes to `origin/main`
- syncs your local main
- removes the worktree and branch

**7. Report.** Claude reports the commit hash, the files changed, how many fix rounds there were, the test results, and anything not yet verified. A badge at the start of the report says who did the work: 🧩 Gemini did it and it passed checks, ⚡ Claude did it, ⚠️ something went wrong or fell back.

For risky changes such as security or data migrations, ask for an independent agy review before the push (`--gate`).
