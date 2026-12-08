# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

**Notes policy:** this file holds only Claude Code-specific notes (tools, subagents, settings, hooks, slash
commands, container quirks). Everything shared across harnesses goes in `AGENTS.md`, imported above. Non-Claude
agents treat this file as read-only.

## Claude Code config

- Persistent Claude config goes in the repo's `.claude/` (none yet). Shared skills/agents live in `.agents/` with
  relative symlinks from `.claude/`. Never link `~/.claude` into the repo or vice versa; if something must sit at
  user scope, symlink that single item into `~/.claude/`.
- On Claude Code on the web, `~/.claude` (including `~/.claude/plans/`) is lost with the container — archive plans
  to `docs/plans/` before the session ends.
- If the egress proxy injects credentials, set the client's key variable to a placeholder (e.g. `proxy-injected`);
  never request or write a real value.

## Delegation

- Hand long mechanical runs (batch P&R runs, log sweeps) to a cheap subagent that returns a short report.
- 2+ independent problems → `superpowers:dispatching-parallel-agents`; multi-task plans →
  `superpowers:subagent-driven-development`; parallel code edits → separate worktrees
  (`superpowers:using-git-worktrees`). If opencode subagent tools are present, read `delegate-to-opencode` first.
