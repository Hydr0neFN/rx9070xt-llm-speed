# Changelog

## 2026-12-25

- Updated `README.md` and `README.zh-TW.md` to the `2026-12-25` benchmark results (`results/2026-12-25`): rows `S`, `P`, `M` (public DFlash2 `-tap` + n-gram), and `L` (live with private K18).
- Added copy-paste PowerShell server command (row `M`) and new `bench/ladder.py` command.
- Updated `plots/plot_bench.py` to draw `docs/img/speed-ladder.png` (6 loads, `S`/`P`/`M` bars with `L` marker) and `docs/img/long-edit.png` (`edit1`/`edit2` with min-max whiskers), while keeping support for `results/2026-12-17` and sweep folders.
- Moved the 2026-12-17 step table into `docs/sweep.md` and `docs/sweep.zh-TW.md` and added the 2026-12-22/24 paired tests, media load numbers, and rejected ideas.
- Documented `patches/kit6` (`0001`–`0004` on upstream `30b3543c9`) in `patches/README.md`.

## 0.1.0 (2026-12-13)

First public release.

- `run`: one OpenCode job on a disposable copy, with a check command, an
  optional verify script, a step cap, a timeout and a write audit.
- `bakeoff`: a batch of jobs with a summary table.
- Shell allowlist in `permissions.json`; scripts that the agent writes are
  flagged when they use risky calls.
- Optional Low integrity level mode on Windows (`lowil_launch.py`).
- Optional site file for machine settings (`local_agent.site.json`).
