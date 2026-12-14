[繁體中文](setup.md) | **English** · [Back to README](../../README.en.md)

# Installation

1. Get this repository:

   ```bash
   git clone https://github.com/DreamOver9183/RGS.git
   ```

2. Run the installer:

   ```bash
   powershell -ExecutionPolicy Bypass -File RGS/install.ps1
   ```

   It creates four junctions under `~/.claude/skills/`: `rgs-core`, `rgs-main`, `rgs-pr`, and `rgs-facet` (three skill folders plus rgs-core), all pointing into this repository. A later `git pull` therefore updates the skills too. Install all folders, because `rgs-main`, `rgs-pr`, and `rgs-facet` use their sibling `rgs-core`. If a legacy `~/.claude/commands/rgs-facet.md` already exists, the installer will warn of a conflict; please resolve it manually.

3. **Start a new Claude Code session.** Skills are loaded only when a session starts. Typing `/` should now list `/rgs-main`, `/rgs-pr`, and `/rgs-facet`.

To uninstall, run `powershell -ExecutionPolicy Bypass -File RGS/install.ps1 -Uninstall`. It removes only the junctions, never the repository.

macOS / Linux have no installer yet. You can create symlinks by hand; this is not yet verified on those platforms:

```bash
ln -s "$PWD/RGS/skills/rgs-core" "$PWD/RGS/skills/rgs-main" "$PWD/RGS/skills/rgs-pr" "$PWD/RGS/skills/rgs-facet" ~/.claude/skills/
```

# First use in a project

Open Claude Code in the project folder. The first time you run either command, Claude checks the environment:

```
/rgs-pr init          ← for a /rgs-pr project
/rgs-main <task>      ← /rgs-main runs a shorter version automatically
```

What happens:

1. **Environment check**: agy version and models, Gemini quota, git identity, remote, clean working tree; plus `gh` sign-in for `/rgs-pr`.
2. **`.rgs/profile.json` is drafted**: build and test commands are detected (Gradle, npm, dotnet, cargo, go, pytest/unittest), along with the knowledge-base file (`CLAUDE.md` / `AGENTS.md`) and secret files. Claude shows you the draft to confirm, for example "Is `./gradlew testDebugUnitTest` the right quick check?"
3. **Knowledge base**: if the project has no `CLAUDE.md` or `AGENTS.md`, Claude creates one from a template. It covers architecture rules, secret rules, common commands, conventions and pitfalls.
4. **Permission rules**: Claude lists suggested rules such as:

   ```
   Bash(python -I "D:/My Tools/RGS/skills/rgs-core/scripts/rgs.py":*)
   ```

   Add them to `permissions.allow` in the project's `.claude/settings.json` so you are not prompted at every step. Claude cannot change its own settings, so this step is yours.
