# AGENTS.md

The instructions for coding agents are in [CLAUDE.md](CLAUDE.md), whatever your agent. **Read it in full before any change**, starting with its mandatory pull request workflow, then the rules of [.claude/rules/](.claude/rules/) for the files you edit.

If your agent has no slash commands, `/<name>` in these instructions means: read `.claude/skills/<name>/SKILL.md` and follow it. `/code-review` is the exception, as it is built into Claude Code: review the diff of your branch once yourself, for bugs and for the rules of `CLAUDE.md`, and fix what you find.
