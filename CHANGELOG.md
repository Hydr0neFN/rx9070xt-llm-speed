# Changelog

## 0.1.0 (2026-12-13)

First public release.

- `run`: one OpenCode job on a disposable copy, with a check command, an
  optional verify script, a step cap, a timeout and a write audit.
- `bakeoff`: a batch of jobs with a summary table.
- Shell allowlist in `permissions.json`; scripts that the agent writes are
  flagged when they use risky calls.
- Optional Low integrity level mode on Windows (`lowil_launch.py`).
- Optional site file for machine settings (`local_agent.site.json`).
