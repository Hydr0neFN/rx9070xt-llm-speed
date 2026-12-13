**English** · [繁體中文](README.zh-TW.md)

# local-agent

local-agent runs the [OpenCode](https://opencode.ai) coding agent with a local LLM on a throwaway
copy of a repository, then checks the result and audits stray writes.

## At a glance

| | |
|---|---|
| Problem | A local model can draft code for free, but an agent run can touch files outside the task, and a cut-off run looks like a failure even when the code is done. |
| What I built | A Python runner around `opencode run`: a disposable git work copy, a shell allowlist, a check command, a write audit, a rescue step for cut runs, and a batch mode (`bakeoff`). |
| Result | 9 of 10 private coding tasks pass (7 full, 2 near) in 2013 s total, with Qwen4-35B-A3B IQ2_XXS on one RX 9070 XT. The same model passed 3 of 10 before the harness fixes below. |
| Stack | Python 3.10+ (standard library), OpenCode CLI, llama.cpp `llama-server` (Vulkan), Windows 11 |
| Status | Active (2026-12). |

## How it works

```
 task.md + --src repo
        |
        v
 [copy] ---> scratch/work  (git baseline, protected files saved)
        |
        v
 [opencode run] <--> llama-server (OpenAI-compatible, local GPU)
        |   shell allowlist, step cap, timeout, stop after first green test
        v
 [check] --check command + optional verify.py
        |
        v
 [audit] files written since start outside scratch
        |
        v
 result.json: status, check tail, denied commands, escapes, patch
```

The work copy is disposable. You review the patch and apply it yourself.
With `LOCAL_AGENT_LOWIL=1` the agent runs at Low integrity level, so
Windows itself blocks writes outside the labelled scratch directory.

## What changed the pass rate

The test set is 10 private coding tasks, each with visible and hidden tests.
A "near" pass ends cleanly, passes all visible tests and at least 90 % of the
hidden tests.

| Step | Change | Pass (full + near) | Wall time |
|---|---|---|---|
| Start | Output cap 3000 tokens | 3 / 10 | |
| 1 | Output cap 16384, context 65536 | 6 / 10 (strict grading) | |
| 2 | Compaction keeps room for the summary; summary written with thinking off | 10 / 10 (6 + 4) | 4123 s |
| 3 | Stop soon after the first green test run (current default) | 9 / 10 (7 + 2) | 2013 s |

The model file did not change between the steps. The first failures came from
responses cut at the output cap and from compaction summaries that ran out
of room. Step 3 trades one near pass for half the wall time.

## Speed

Decode speed of the server that the runner talks to, one stream:

| Setup | Model, quant | tok/s |
|---|---|---|
| This setup: RX 9070 XT 16 GB, Vulkan, draft model on | Qwen4-35B-A3B IQ2_XXS | 218 |
| Radeon AI PRO R9700 (same RDNA4 chip, 32 GB), Vulkan, no draft [1] | Qwen3-30B-A3B Q4_K_M | 183.5 |
| RTX 5090, CUDA, MTP on [2] | Qwen4-35B-A3B UD-IQ4_NL | 198 to 239 |

The rows use different quants and models, so they show the range, not a
ranking. A 2-bit quant reads fewer bytes per token than a 4-bit one.

[1] https://github.com/ggml-org/llama.cpp/discussions/19890
[2] https://akitaonrails.com/en/2026/12/04/llm-open-source-benchmark-qwen-4-35b-the-new-champion/

## Build / run

Requirements: Windows 10 or 11, Python 3.10+, Git, the OpenCode CLI
(`npm install -g opencode-ai`, or set `OPENCODE_BIN`), and an
OpenAI-compatible server such as `llama-server`.

```
python local_agent.py run --no-lq --endpoint http://127.0.0.1:8080/v1 \
    --src path/to/repo --prompt-file task.md --job demo \
    --check "python -m pytest -q"
```

Other `run` options: `--setup`, `--verify`, `--results-dir`,
`--protect` (files the job must not change), `--scratch-root`, `--keep`,
`--timeout` (seconds, default 900). `print-config --port N` prints the
OpenCode config. `bakeoff --jobs DIR --results-dir DIR` runs every
`DIR/*/job.json` and writes `bakeoff.json` and `bakeoff.md`.

Without `--no-lq`, the runner imports optional `lq_common`, `lq_queue` and
`lq_server` modules (from `LQ_BIN` or the script directory) to start and
queue a local server. They are not part of this repository.

Tests:

```
python -m pytest -q -p no:cacheprovider tests
```

## Settings

| Variable | Effect |
|---|---|
| `LOCAL_AGENT_LOWIL=1` | Run the agent at Low integrity level (see `run --help`) |
| `LOCAL_AGENT_MAX_STEPS` | Model steps per job (default 40) |
| `LOCAL_AGENT_OPTS` | JSON object with extra model options |
| `LOCAL_AGENT_OC_FIX=0` | Turn off the compaction settings |
| `LOCAL_AGENT_RESCUE=0` | Turn off the rescue: a run cut by the timeout is not checked again |
| `LOCAL_AGENT_WATCH` | Audit roots, separated by `os.pathsep` (replaces the defaults) |
| `LOCAL_AGENT_AUDIT_EXCLUDE` | More paths the audit skips |
| `LOCAL_AGENT_LOG`, `LOCAL_AGENT_APPROVALS` | Log and approval file paths |
| `OPENCODE_BIN` | Path of the OpenCode executable |

Machine settings go in an optional `local_agent.site.json` next to the
script (see `local_agent.site.example.json`): `scratch_root`,
`watch_roots`, `always_check`, `app_writer_globs`. The runner rejects
unknown keys and bad values. The audit reports a run that changes, deletes
or links the site file.

## Limits and open items

- The shell allowlist and the write audit are defense in depth, not a
  sandbox. A script that the agent writes can run any code. Low integrity
  level mode is the real boundary.
- The audit compares modification times. A junction created under an
  audited path, or a file dated back, can escape it.
- The pass rates come from 10 private tasks. They are not a public
  benchmark and do not compare with SWE-bench or Aider polyglot scores.
- `run` and `bakeoff` work on Windows only.

## License

MIT. See `LICENSE`.
