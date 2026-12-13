# local-agent

local-agent runs an [OpenCode](https://opencode.ai) job with a local LLM on a
disposable copy of a repository. It checks the result and records the files
that the job wrote outside its copy.

Use it to let a small local model draft a change, then review the draft
before you apply it.

## How a run works

1. The tool copies the source directory into a new scratch work directory
   and makes a git baseline there.
2. It writes an OpenCode config: an OpenAI-compatible provider (for example
   `llama-server`) and a shell allowlist from `permissions.json`.
3. It runs `opencode run` with your prompt, a step cap and a timeout.
4. It runs your check command (`--check`) and an optional verify script.
5. It audits writes outside the scratch directory: `~/.claude`,
   `~/Desktop`, `~/Documents` and the extra roots in the site file.
6. It writes a result JSON with the status (`pass`, `fail`, `timeout`
   or `error`), the check output, the denied commands, the audit escapes
   and the patch.

## Requirements

- Windows 10 or 11 (`run` and `bakeoff` stop on other systems)
- Python 3.10 or later (standard library only; `pytest` for the tests)
- Git
- OpenCode CLI (`npm install -g opencode-ai`), or set `OPENCODE_BIN`
- An OpenAI-compatible chat server, for example `llama-server` from
  llama.cpp

## Usage

```
python local_agent.py run --no-lq --endpoint http://127.0.0.1:8080/v1 \
    --src path/to/repo --prompt-file task.md --job demo \
    --check "python -m pytest -q"
```

Other options of `run`: `--setup`, `--verify`, `--results-dir`,
`--protect` (files the job must not change), `--scratch-root`, `--keep`,
`--timeout` (seconds, default 900).

`print-config --port N` prints the OpenCode config that a run uses.
`bakeoff --jobs DIR --results-dir DIR` runs every `DIR/*/job.json` and
writes `bakeoff.json` and `bakeoff.md`.

Without `--no-lq`, the tool imports optional `lq_common`, `lq_queue` and
`lq_server` modules (from `LQ_BIN` or the script directory) to start and
queue a local server. These modules are not part of this repository.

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
script. See `local_agent.site.example.json`. Keys: `scratch_root`,
`watch_roots`, `always_check`, `app_writer_globs`. The tool rejects
unknown keys and bad values. The audit reports a run that changes, deletes
or links the site file.

## Security limits

The shell allowlist and the write audit are defense in depth. They are not
a sandbox: a script that the agent writes can run any code. The audit uses
file modification times, so it does not see every change. For a real
boundary, use the Low integrity level mode (`LOCAL_AGENT_LOWIL=1`).

## Tests

```
python -m pytest -q -p no:cacheprovider tests
```

## License

MIT. See `LICENSE`.
