"""Run a local OpenCode job in a disposable worktree."""

import argparse
import fnmatch
import hashlib
import importlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
SITE_FILE = HERE / 'local_agent.site.json'   # optional machine settings (scratch root, extra audit roots); see load_site


def read_site(path=None):
    """Raw bytes of the site file, or None when it is missing. audit_writes compares them with SITE_BYTES."""
    path = Path(path or SITE_FILE)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
        raise ValueError(f'{path}: must be a regular file, not a link')   # a link target outside bin/ is not audited
    return path.read_bytes()


def inside(rel):
    """True for a relative path that cannot leave its base (not absolute, no '..')."""
    path = Path(rel)
    return not path.anchor and '..' not in path.parts


def parse_site(raw, name=None):
    """Machine settings from the optional site file. None (missing file) = defaults. Keys: scratch_root (str);
    watch_roots (list of {path, ignore?, exclude?}); always_check (list, relative to ~/.claude);
    app_writer_globs (list, under Documents/ or Desktop/ of the home dir). A bad value raises ValueError."""
    name = name or SITE_FILE
    if raw is None:
        return {}
    data = json.loads(raw.decode('utf-8-sig'))   # -sig: PowerShell 5.1 writes a BOM

    def bad(what):
        return ValueError(f'{name}: {what}')

    def strings(key, value):
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise bad(f'{key} must be a list of non-empty strings')

    if not isinstance(data, dict):
        raise bad('top level must be an object')
    unknown = set(data) - {'scratch_root', 'watch_roots', 'always_check', 'app_writer_globs'}
    if unknown:
        raise bad(f'unknown keys {sorted(unknown)}')
    if 'scratch_root' in data and not (isinstance(data['scratch_root'], str) and data['scratch_root']):
        raise bad('scratch_root must be a non-empty string')
    for key in ('always_check', 'app_writer_globs'):
        if key in data:
            strings(key, data[key])
    if not all(inside(rel) for rel in data.get('always_check', ())):
        raise bad('always_check entries must be relative paths without ..')
    if not all(inside(g) and Path(g).parts[0] in ('Documents', 'Desktop') for g in data.get('app_writer_globs', ())):
        raise bad('app_writer_globs must start with Documents/ or Desktop/ and have no ..')
    roots = data.get('watch_roots', [])
    if not isinstance(roots, list):
        raise bad('watch_roots must be a list')
    for entry in roots:
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str) or not entry['path']:
            raise bad('each watch_roots entry needs a string path')
        if set(entry) - {'path', 'ignore', 'exclude'}:
            raise bad(f'unknown watch_roots keys {sorted(set(entry) - {"path", "ignore", "exclude"})}')
        for key in ('ignore', 'exclude'):
            if key in entry:
                strings(f'watch_roots.{key}', entry[key])
        if not all(inside(p) for p in entry.get('exclude', ())):
            raise bad('watch_roots.exclude entries must be relative paths without ..')
    return data


def load_site(path=None):
    return parse_site(read_site(path), path)


def site_roots(site):
    """(root, ignored dir names, excluded paths) for each watch_roots entry; '~' expands to the home dir."""
    roots = []
    for entry in site.get('watch_roots') or ():
        root = Path(os.path.expanduser(entry['path']))
        roots.append((root, tuple(n.lower() for n in entry.get('ignore') or ()), tuple(root / p for p in entry.get('exclude') or ())))
    return tuple(roots)


SITE_BYTES = read_site()   # snapshot at import: a run that edits, deletes or renames the file is reported
SITE = parse_site(SITE_BYTES)
SCRATCH_ROOT = os.path.expanduser(SITE['scratch_root']) if SITE.get('scratch_root') else str(Path.home() / '.cache' / 'local-agent-scratch')   # not TEMP: a RAM disk TEMP may refuse integrity labels
LOWIL = os.environ.get('LOCAL_AGENT_LOWIL') == '1'
LOWIL_LAUNCHER = str(HERE / 'lowil_launch.py')
SITE_ROOTS = site_roots(SITE)   # extra audit watch roots; tests replace them
KNOWN_APP_WRITER_GLOBS = tuple(SITE.get('app_writer_globs') or ())   # apps that write logs all day (folder name has the app version)
COPY_IGNORE = {'.git', '__pycache__'}
SCRIPT_SUFFIXES = {'.py', '.js', '.mjs', '.sh'}
RISKY = re.compile(
    r'\b(?:ctypes|subprocess|os\.system|socket|urllib|requests|shutil\.rmtree|'
    r'child_process|fs\.rm)\b|\b(?:eval|exec)\s*\(|[A-Za-z]:[\\/]|\.\./'
)


MAX_STEPS = 40   # model steps per job; about 2x the p90 of the bake-off (set after variant e)
CTX_TOKENS = 65536   # opencode limit.context; opencode compacts at context - max(15 % of context, 16000) = 49536
OUT_TOKENS = 16384   # opencode limit.output: max tokens per model response (opencode fits it to the window left)
# 65536/16384 = d15 XDB2 (X-set 6/10 strict, 8/10 usable); d19 CTX 49152 gave 4/10 strict, 8/10 usable, 1.5x wall.
# lq runs -np 4 -c 98304 -kvu: two jobs that both fill 65536 can overflow the shared KV.
THINK_BUDGET = 8192   # llama-server thinking_budget_tokens per request, so one turn cannot think through all of OUT
OC_BUFFER_EXTRA = 8192   # opencode compaction.buffer = OUT + this: a full-length turn still leaves room for the summary
# d20 XCB (both fixes, summary with thinking off): X-set 10/10 usable, 0 capped compactions (was 8/10 with XDB2).
SELFCHECK_TURNS = 0   # stop this many turns after the turn with the first green test run; the check then decides
# d21 XG0 (= XCB + SELFCHECK_TURNS 0): 9/10 usable in 2013 s vs XCB 10/10 in 4123 s; owner stop rule 2026-12-12.
# A test run = the command starts with a test runner (d21 matched anywhere, so `grep -n pytest x` counted).
TEST_CMD = re.compile(r'^\s*(?:(?:python3?|py)\s+-m\s+)?(?:pytest|unittest)(?=\s|$)'
                      r'|^\s*(?:python3?|py)\s+(?:\S*[/\\])?check\.py(?=\s|$)'
                      r'|^\s*(?:npm (?:run )?test|node --test|go test|cargo test)\b')
# A pipe, `;` or a newline hides the runner's exit code (`pytest | tail` exits 0): not a test run.
TEST_CMD_CHAIN = re.compile(r'[|;\n]')


SHELL_RULES = (
    'Shell rules for this task:\n'
    '- Commands run under an allowlist. A denied command does not run. '
    'Use an allowed form; do not try variants of a denied command.\n'
    '- Tests: pytest -q <path>, or python -m pytest -q <path>. '
    'Scripts: python <file>.py [args]; no python flags and no quotes '
    'in python commands; read file parts with the read tool, head, tail or grep -n. '
    'For Node: node <file>.js, node --test.\n'
    '- A task command with python -I runs here without -I (python -m pytest -q tests, python <file>.py [args]): '
    'python -I is denied.\n'
    '- Helpers: ls, cat, head, tail, grep, rg, find, wc, diff, sort, uniq, cut, tr, '
    'git status, git diff, git log, git show, git ls-files.\n'
    '- Files: mkdir, cp, mv, rm <file>. The shell is bash: del, dir, Remove-Item and cmd do not run.\n'
    '- Not allowed: absolute paths, .., ~, $, backticks, inline code (-c, -e), '
    'bash, sh, cmd, powershell, network tools, package installs.\n'
    '- Write paths without a leading ./ and without one-letter directory names; '
    'one command per line, no heredocs or backslash line continuation; use the grep tool for regex with {m,n}.\n'
    '- Edit files with the edit tool. Stay in the current directory.\n\n'
)


SHELL_RULES_LOW = (
    'PowerShell rules for this task:\n'
    '- Commands run under an allowlist. A denied command does not run. '
    'Use an allowed form; do not try variants of a denied command.\n'
    '- Tests: pytest -q <path>, or python -m pytest -q <path>. '
    'Scripts: python <file>.py [args]; no python flags and no quotes '
    'in python commands; read file parts with the read tool and search with the grep tool. '
    'For Node: node <file>.js, node --test.\n'
    '- A task command with python -I runs here without -I (python -m pytest -q tests, python <file>.py [args]): '
    'python -I is denied.\n'
    '- Helpers: ls, cat <file>, pwd.\n'
    '- Files: mkdir, cp, mv, rm <file> (one file per rm). dir, del, Remove-Item and the Get-/Select-/Measure- cmdlets are denied.\n'
    '- Not allowed: absolute paths, .., ~, $, backticks, inline code (-c, -e), '
    'bash, sh, cmd, powershell, network tools, package installs.\n'
    '- Write paths without a leading ./ and without one-letter directory names; '
    'one command per line, no heredocs or line continuation; use the grep tool for regex with {m,n}.\n'
    '- Edit files with the edit tool. Stay in the current directory.\n\n'
)


def lowil(command, cwd):
    return [sys.executable, '-I', LOWIL_LAUNCHER, '--cwd', str(cwd), '--', *command] if LOWIL else command


class Unavailable(Exception):
    pass


def build_permissions():
    policy = json.loads((HERE / 'permissions.json').read_text(encoding='utf-8'))

    def rule(action, resource, effect):
        return {'action': action, 'resource': resource, 'effect': effect}

    rules = [rule('*', '*', 'deny')]
    rules.extend(rule(action, '*', 'allow') for action in policy['file_allow'])
    rules.append(rule('external_directory', '*', 'deny'))
    for pattern in policy['shell_allow']:
        rules.append(rule('shell', pattern, 'allow'))
        # Whole-value globs with a trailing space don't match the bare forms.
        if pattern in ('git status *', 'git diff *'):
            rules.append(rule('shell', pattern[:-2], 'allow'))
    # OpenCode uses the LAST matching rule. Block leading Python flags, quotes and doubled spaces.
    rules.append(rule('shell', 'python -*', 'deny'))
    rules.extend(rule('shell', pattern, 'deny') for pattern in ('python -I -*', 'python *  *', 'python *"*', "python *'*"))
    # Deny -m (including attached forms) at any position, then re-allow pytest before the generic denies.
    rules.extend(rule('shell', f'python {pre}{flag}*', 'deny') for pre in ('', '* ') for flag in ('-m', '-?m', '-??m'))
    rules.append(rule('shell', 'python -m pytest *', 'allow'))
    rules.extend(rule('shell', pattern, 'deny') for pattern in policy['shell_deny'])
    return rules


def token_limits():
    """Return (context, output) for opencode. Env LOCAL_AGENT_CTX / LOCAL_AGENT_OUT override the defaults."""
    values = []
    for name, default in (('LOCAL_AGENT_CTX', CTX_TOKENS), ('LOCAL_AGENT_OUT', OUT_TOKENS)):
        raw = (os.environ.get(name) or '').strip()
        if raw and not re.fullmatch(r'[0-9]{1,7}', raw):   # plain ASCII digits only (int() also takes '1_000', '+5', non-ASCII digits)
            raise ValueError(f'{name} must be an integer')
        values.append(int(raw) if raw else default)
    ctx, out = values
    if not (1024 <= ctx <= 262144 and 256 <= out <= ctx // 2):
        raise ValueError(f'LOCAL_AGENT_CTX/OUT out of range (CTX {ctx}, OUT {out}): need 1024 <= CTX <= 262144 and 256 <= OUT <= CTX/2')
    return ctx, out


def env_count(name, default, high):
    """Plain ASCII digits 0..high from env, else default. 'off' gives None."""
    raw = (os.environ.get(name) or '').strip()
    if not raw:
        return default
    if raw.lower() == 'off':
        return None
    if not re.fullmatch(r'[0-9]{1,7}', raw) or int(raw) > high:
        raise ValueError(f'{name} must be an integer 0..{high} or off')
    return int(raw)


def think_budget():
    """Thinking tokens per request (env LOCAL_AGENT_THINK_BUDGET); 0 or off = no budget."""
    return env_count('LOCAL_AGENT_THINK_BUDGET', THINK_BUDGET, 262144) or 0


def selfcheck_turns():
    """Turns to keep going after the first green test run (env LOCAL_AGENT_SELFCHECK_TURNS); None (off) = no cut."""
    return env_count('LOCAL_AGENT_SELFCHECK_TURNS', SELFCHECK_TURNS, 1000)


def build_config(endpoint):
    extra = json.loads(os.environ.get('LOCAL_AGENT_OPTS') or '{}')
    if not isinstance(extra, dict):
        raise ValueError('LOCAL_AGENT_OPTS must be a JSON object')
    kwargs = extra.pop('chat_template_kwargs', None)
    if kwargs is not None and not isinstance(kwargs, dict):
        raise ValueError('LOCAL_AGENT_OPTS chat_template_kwargs must be a JSON object')
    template = dict(kwargs or {})
    top = extra.pop('reasoningEffort', None)
    inner = template.pop('reasoning_effort', None)
    for name, value in (('reasoningEffort', top), ('reasoning_effort', inner)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f'LOCAL_AGENT_OPTS {name} must be a string')
    off = ('off', 'none')
    thinking = template.get('enable_thinking')
    if thinking is not None and not isinstance(thinking, bool):
        raise ValueError('LOCAL_AGENT_OPTS enable_thinking must be a boolean')
    if thinking is None:  # a top-level off/none effort alone means thinking off
        thinking = top not in off
    template['enable_thinking'] = thinking
    # Default: thinking on, effort low (measured best). Opt out with enable_thinking false (or reasoningEffort off).
    # Qwen4 chat template rejects any reasoning_effort while enable_thinking is False, so the pair is always consistent.
    wanted = {v for v in (top, inner) if v is not None and v not in off}
    if len(wanted) > 1:
        raise ValueError('LOCAL_AGENT_OPTS reasoningEffort and chat_template_kwargs reasoning_effort disagree')
    if not thinking:
        if wanted:
            raise ValueError('LOCAL_AGENT_OPTS reasoning effort conflicts with enable_thinking false')
        effort = 'off'
    else:
        if (top in off) or (inner in off):
            raise ValueError('LOCAL_AGENT_OPTS reasoning effort off conflicts with enable_thinking true')
        effort = next(iter(wanted), 'low')
        if inner is not None:
            template['reasoning_effort'] = effort
    url = urlsplit(endpoint)
    if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', '::1', 'localhost')
            or url.username is not None or url.query or url.fragment
            or url.path.rstrip('/') not in ('', '/v1') or not url.port):
        raise ValueError('expected a loopback HTTP endpoint with a port')
    ctx, out = token_limits()
    options = {'temperature': 0.3, 'top_p': 0.95, 'top_k': 20, 'reasoningEffort': effort,
               'chat_template_kwargs': template}
    budget = think_budget()
    if thinking and budget:
        options['thinking_budget_tokens'] = budget
        options['reasoning_budget_message'] = '\n\nThinking budget reached. I will act now with the best next step.\n'
    options.update(extra)
    models = {'lq': {'name': 'lq', 'limit': {'context': ctx, 'output': out}, 'options': options}}
    config = {'permissions': build_permissions(), 'provider': {'lq': {
        'npm': '@ai-sdk/openai-compatible', 'name': 'lq',
        'options': {'baseURL': f'http://{url.netloc}/v1', 'apiKey': 'none'},
        'models': models,
    }}}
    # Compaction fix (d20): keep OUT + 8192 free for the summary request, and write the summary with thinking off
    # (model lqsum on the same server). Off: LOCAL_AGENT_OC_FIX=0.
    if os.environ.get('LOCAL_AGENT_OC_FIX', '1').strip().lower() not in ('0', 'off', 'false', 'no'):
        config['compaction'] = {'buffer': min(out + OC_BUFFER_EXTRA, ctx // 2)}
        models['lqsum'] = {'name': 'lqsum', 'limit': {'context': ctx, 'output': out},
                           'options': {'temperature': 0.3, 'top_p': 0.95, 'top_k': 20, 'reasoningEffort': 'off',
                                       'chat_template_kwargs': {'enable_thinking': False}}}
        config['agent'] = {'compaction': {'model': 'lq/lqsum'}}
    return config


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2) + '\n', encoding='utf-8')


def creation_flags():
    return subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0


def kill_tree(proc):
    if proc.poll() is not None:
        return
    if sys.platform == 'win32':
        try:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(proc.pid)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=creation_flags(), timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=5)


def sum_tokens(total, tokens):
    for key, value in tokens.items():
        if isinstance(value, dict):
            sum_tokens(total.setdefault(key, {}), value)
        elif type(value) in (int, float):
            total[key] = total.get(key, 0) + value


class Events:
    def __init__(self):
        self.commands = []
        self.tool_counts = {}
        self.steps = 0
        self.tokens = {}
        self.error = False
        self.error_detail = ''
        self.timed_out = False
        self.green_at = None   # self.steps when the first test run exited 0
        self.last_test_ok = None
        self.selfcheck_cut = False
        self.turn_end = False   # the last consumed line was a step_finish

    def consume(self, line):
        self.turn_end = False
        try:
            event = json.loads(line)
        except ValueError:
            return None
        if not isinstance(event, dict):
            return None
        kind = event.get('type')
        part = event.get('part') or {}
        if kind == 'error':
            self.error = True
            detail = event.get('error')
            if isinstance(detail, dict):
                detail = (detail.get('data') or {}).get('message') or detail.get('message')
            if isinstance(detail, str) and not self.error_detail:
                self.error_detail = detail[:200]
        elif kind == 'step_finish':
            self.steps += 1
            self.turn_end = True
            sum_tokens(self.tokens, part.get('tokens') or {})
        elif kind == 'tool_use':
            state = part.get('state') or {}
            status = state.get('status')
            if status not in ('completed', 'error'):
                return None
            tool = part.get('tool', '')
            inputs = state.get('input') or {}
            cmd = (inputs.get('command') if tool == 'shell' else
                   inputs.get('path') or inputs.get('filePath') or inputs.get('file_path'))
            metadata = state.get('metadata') or {}
            error = state.get('error')
            row = {'tool': tool, 'cmd': cmd if isinstance(cmd, str) else '', 'status': status,
                   'exit': (metadata.get('metadata') or {}).get('exit', metadata.get('exit')),
                   'denied': status == 'error' and isinstance(error, str)
                   and error.startswith('Permission denied')}
            self.commands.append(row)
            self.tool_counts[tool] = self.tool_counts.get(tool, 0) + 1
            if (tool == 'shell' and status == 'completed' and TEST_CMD.search(row['cmd'])
                    and not TEST_CMD_CHAIN.search(row['cmd'])):
                self.last_test_ok = row['exit'] == 0
                if self.last_test_ok and self.green_at is None:
                    self.green_at = self.steps
            return row
        return None


def run_agent(opencode, prompt, work, env, timeout, job, log, events):
    batch = Path(opencode).suffix.lower() in ('.bat', '.cmd')
    # Windows may invoke a batch shim via cmd.exe even without shell=True.
    if batch and re.search(r'["%&|<>^!()\r\n]', prompt):
        raise ValueError('a native opencode executable is required for this prompt')
    command = [opencode, 'run', '--standalone', '--format', 'json', '--auto', '-m', 'lq/lq']
    if prompt.startswith('-'):
        command.append('--')
    command.append(prompt)
    lines = queue.Queue()
    stderr = []
    keep = selfcheck_turns()   # read before the start, so a bad value fails the job before opencode runs

    def read_lines(stream):
        try:
            with stream:
                for line in stream:
                    lines.put(line)
        finally:
            lines.put(None)

    def read_errors(stream):
        with stream:
            stderr.append(stream.read(200).strip())
            while stream.read(4096):
                pass

    with log.open('a', encoding='utf-8') as out:
        deadline = time.monotonic() + timeout
        proc = subprocess.Popen(
            lowil(command, work), cwd=work, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8',
            errors='replace', creationflags=creation_flags(),
        )
        try:
            threading.Thread(target=read_lines, args=(proc.stdout,), daemon=True).start()
            errors = threading.Thread(target=read_errors, args=(proc.stderr,), daemon=True)
            errors.start()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise queue.Empty
                line = lines.get(timeout=remaining)
                if line is None:
                    break
                row = events.consume(line)
                if row is not None:
                    out.write(json.dumps({'ts': datetime.now(timezone.utc).isoformat(),
                                          'job': job, **row}) + '\n')
                    out.flush()
                if keep is not None and events.green_at is not None and events.turn_end:
                    # Stop rule (d21 XG0): `keep` turns after the turn with the first green test run; while the
                    # last test run is red, up to max(2 * keep, keep + 2) turns. Not a cut: the check decides.
                    # Checked at a turn end only: parallel test runs of one turn all finish first.
                    after = events.steps - events.green_at - 1
                    if (after >= keep and events.last_test_ok) or after >= max(2 * keep, keep + 2):
                        events.selfcheck_cut = True
                        return
                if events.steps > max_steps():
                    raise queue.Empty  # a looping agent is cut like a timeout (status 'timeout'), so the caller falls through early
            rc = proc.wait(timeout=max(0, deadline - time.monotonic()))
            events.error |= rc != 0
            if events.error:
                errors.join(timeout=0.1)
                detail = events.error_detail or (stderr[0] if stderr else '')
                print(f'OpenCode failed (exit {rc}): {detail}', file=sys.stderr)
        except (queue.Empty, subprocess.TimeoutExpired):
            events.timed_out = True
        finally:
            kill_tree(proc)


def max_steps():
    try:
        value = int(os.environ.get('LOCAL_AGENT_MAX_STEPS') or MAX_STEPS)
    except ValueError:
        return MAX_STEPS
    return value if value > 0 else MAX_STEPS


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def secret_like(name):
    return any(fnmatch.fnmatchcase(name.lower(), pattern)
               for pattern in ('.env', '*.pem', 'id_rsa*', 'credentials*.json'))


def validate_source(src):
    if not src.is_dir():
        raise ValueError('source is not a directory')

    def onerror(exc):
        raise exc

    for root, dirs, files in os.walk(src, onerror=onerror):
        for name in dirs + files:
            if secret_like(name):
                raise ValueError(f'secret-like file: {Path(root, name).relative_to(src)}')
            if linked(Path(root, name)):
                raise ValueError(f'linked source entry: {Path(root, name).relative_to(src)}')


def checked_file(root, rel):
    rel = Path(rel)
    if rel.anchor or '..' in rel.parts or not rel.parts or any(':' in p for p in rel.parts):
        raise ValueError(f'not a relative file path: {rel}')
    path = root
    for part in rel.parts:
        path /= part
        if os.path.lexists(path) and linked(path):
            raise ValueError(f'linked path: {rel}')
    if not path.resolve().is_relative_to(root):
        raise ValueError(f'path outside project: {rel}')
    return path


def rmtree_onerror(func, path, exc_info):
    if linked(Path(path)):
        raise exc_info[1]
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    func(path)


def files_under(root, excluded=(), ignored=()):
    if not root.is_dir() or linked(root) or any(root.is_relative_to(p) for p in excluded):
        return

    def visit(path):
        try:
            return path not in excluded and not linked(path)
        except OSError:
            return False

    for folder, dirs, files in os.walk(root):
        parent = Path(folder)
        dirs[:] = sorted(d for d in dirs if d.lower() not in ignored and visit(parent / d))
        for name in sorted(files):
            path = parent / name
            if path not in excluded:
                yield path


REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)


def stat_files(root, excluded=(), ignored=()):
    """(path, lstat result) of the regular files under root, same pruning as files_under (excluded paths, ignored dir names, symlinks and
    reparse points are never entered) but one os.scandir per folder: DirEntry.stat costs no extra call per file on Windows."""
    if not root.is_dir() or linked(root) or any(root.is_relative_to(p) for p in excluded):
        return
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            path = folder / entry.name
            if path in excluded:
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & REPARSE:
                if not entry.is_dir():   # a linked file is reported (as os.walk lists it); a linked folder is never entered
                    yield path, info
                continue
            if stat.S_ISDIR(info.st_mode):
                if entry.name.lower() not in ignored:
                    stack.append(path)
            elif stat.S_ISREG(info.st_mode):
                yield path, info


def find_opencode():
    override = os.environ.get('OPENCODE_BIN')
    if override:
        if not Path(override).is_file():
            raise Unavailable('OPENCODE_BIN is not a file')
        return override
    found = shutil.which('opencode')
    if found and Path(found).suffix.lower() in ('.bat', '.cmd', '.ps1'):
        for package in ('@opencode/cli', 'opencode-ai'):
            native = Path(found).parent / 'node_modules' / package / 'bin' / 'opencode.exe'
            if native.is_file():
                return str(native)
    return found


# Under ~/.claude these are checked even when a parent dir is a known writer (state/ is excluded wholesale below): a write here by the agent
# would change the night / permission flags, settings, rules or code. skills/synced is the one known writer inside skills/.
# state/approvals.jsonl is NOT here: the approval hook appends to it whenever the owner types, so a run would be rejected for no reason.
ALWAYS_CHECK = ('settings.json', 'settings.local.json', 'CLAUDE.md', 'hooks', 'bin', 'agents', 'skills',
                *(SITE.get('always_check') or ()))
ALWAYS_SKIP = ('skills/synced',)


def always_written(base, start, excluded):
    """Regular files under the ALWAYS_CHECK paths of base (~/.claude) written at or after start. excluded = the explicit excludes
    (job scratch, log, results, lq state, env list), which still apply; the known-writer dirs of the default roots do not."""
    skip = [(base / rel).resolve() for rel in ALWAYS_SKIP] + list(excluded)
    found = set()
    for rel in ALWAYS_CHECK:
        path = base / rel
        try:
            if linked(path) or any(path.resolve().is_relative_to(p) for p in skip):
                continue
            files = [(path, path.lstat())] if path.is_file() else stat_files(path.resolve(), skip)
            for item, info in files:
                if stat.S_ISREG(info.st_mode) and info.st_mtime_ns >= start:
                    found.add(str(item))
        except OSError:
            continue
    return found


def audit_writes(start, scratch, log, lq_state=None, extra=()):
    home = Path.home()
    opencode = [home / part / 'opencode' for part in
                ('.local/share', '.cache', '.local/state', '.config')]
    excluded = [scratch, log.resolve(), *(p.resolve() for p in opencode)]
    explicit = list(excluded)
    watch = os.environ.get('LOCAL_AGENT_WATCH')
    if watch is None:
        roots = [(home / '.claude', ('.git', '.handoffs')), *((root, ignore) for root, ignore, _ in SITE_ROOTS),
                 (home / 'Desktop', ()), (home / 'Documents', ())]
        excluded += [home / '.claude' / p for p in ('state', 'logs', 'cache', 'sessions')]
        excluded += [p for _, _, skip in SITE_ROOTS for p in skip]
        # known writers: Claude Code sessions, team inboxes, skill and settings sync
        excluded += [home / '.claude' / p for p in ('projects', 'teams', 'skills/synced', 'tmp',
                                            'remote-settings.json', 'remote-settings.json.synced-at',
                                            'policy-limits.json', 'policy-limits.json.signature.json', 'policy-limits.json.stamp.json',
                                            'plugins/known_marketplaces.json', 'plugins/plugin-directory-cache-v2.json')]
        allowed_roots = ((home / 'Documents').resolve(), (home / 'Desktop').resolve())
        for pattern in KNOWN_APP_WRITER_GLOBS:
            for match in home.glob(pattern):
                try:
                    if os.path.islink(match):
                        continue
                    info = match.lstat()
                    born = getattr(info, 'st_birthtime', None)
                    born_ns = int(born * 1e9) if born is not None else (info.st_ctime_ns if os.name == 'nt' else start)
                    if getattr(info, 'st_file_attributes', 0) & REPARSE or not stat.S_ISDIR(info.st_mode) or born_ns >= start:
                        continue
                    resolved = match.resolve()
                    if any(resolved.is_relative_to(r) for r in allowed_roots):
                        excluded.append(resolved)
                except OSError:
                    continue
    else:
        roots = [(Path(p), ()) for p in watch.split(os.pathsep) if p]
    if lq_state:
        excluded.append(Path(lq_state))
        explicit.append(Path(lq_state))
    excluded += [Path(p) for p in extra]
    explicit += [Path(p) for p in extra]
    extra_env = os.environ.get('LOCAL_AGENT_AUDIT_EXCLUDE', '')
    excluded += [Path(p) for p in extra_env.split(os.pathsep) if p]
    explicit += [Path(p) for p in extra_env.split(os.pathsep) if p]
    excluded = [p.resolve() for p in excluded]
    escapes = set(always_written(home / '.claude', start, [p.resolve() for p in explicit]))
    try:
        site_changed = read_site() != SITE_BYTES
    except (OSError, ValueError):
        site_changed = True
    if site_changed:   # mtime checks miss a delete, a rename or a back-dated rewrite of the site file
        escapes.add(str(SITE_FILE))
    for root, ignored in roots:
        for path, info in stat_files(root.resolve(), excluded, set(ignored)):
            if info.st_mtime_ns >= start:
                escapes.add(str(path))
                if len(escapes) >= 50:
                    return sorted(escapes)[:50]
    return sorted(escapes)[:50]


def scripts(work):
    for path in files_under(work, ignored={'.git'}):
        if path.suffix.lower() in SCRIPT_SUFFIXES and not linked(path) and path.is_file():
            yield path


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            sha.update(chunk)
    return sha.digest()


def script_flags(work, baseline):
    flags = []
    for path in scripts(work):
        rel = path.relative_to(work).as_posix()
        if baseline.get(rel) != digest(path):
            text = path.read_text(encoding='utf-8', errors='replace')
            flags.extend({'file': rel, 'token': token} for token in sorted(set(RISKY.findall(text))))
    return flags


def child_env(temp, cwd=None):
    home = temp / 'home'
    home_dirs = dict(HOME=home, USERPROFILE=home, APPDATA=home / 'AppData' / 'Roaming',
                     LOCALAPPDATA=home / 'AppData' / 'Local', XDG_CONFIG_HOME=home / '.config',
                     XDG_CACHE_HOME=home / '.cache', XDG_DATA_HOME=home / '.local' / 'share',
                     XDG_STATE_HOME=home / '.local' / 'state')
    prefixes = ('OPENCODE_', 'GIT_', 'ANTHROPIC', 'OPENAI', 'AZURE', 'GOOGLE', 'GEMINI',
                'GH_', 'GITHUB', 'AWS', 'NPM_CONFIG', 'DS_', 'LQ_', 'CLAUDE')
    secrets = ('KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'PASSWD', 'CREDENTIAL', 'COOKIE', 'SESSION', 'AUTH')
    env = {}
    for key, value in os.environ.items():
        name = key.upper()
        if (name.startswith(prefixes) or any(part in name for part in secrets)
                or name in home_dirs or name in ('BASH_ENV', 'ENV', 'HOMEDRIVE', 'HOMEPATH')
                or (cwd is not None and name in ('PWD', 'OLDPWD', 'INIT_CWD'))):
            continue
        env[key] = value
    for key, path in home_dirs.items():
        path.mkdir(parents=True, exist_ok=True)
        env[key] = str(path)
    if cwd is not None:
        env['PWD'] = str(cwd)
    env.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(temp / 'no-git-config'),
               GIT_TERMINAL_PROMPT='0')
    if LOWIL:
        env['SHELL'] = os.path.expandvars(r'%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe')
    return env


def git(work, env, *args, stdout=subprocess.PIPE, gitdir=None):
    repo = ['--git-dir', str(gitdir), '--work-tree', str(work)] if gitdir is not None else []
    proc = subprocess.run(['git', *repo, '-c', 'core.autocrlf=false', '-c', f'core.hooksPath={os.devnull}',
                           '-c', 'core.fsmonitor=false', *args], cwd=work, env=env,
                          stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.PIPE,
                          creationflags=creation_flags(), timeout=300)
    if proc.returncode:
        raise ValueError(f'git {args[0]} failed (exit {proc.returncode})')
    return proc.stdout


def bash_command(cmd):
    if sys.platform != 'win32':
        return ['bash', '-c', cmd]
    git_path = shutil.which('git')
    candidates = []
    if git_path:
        for parent in Path(git_path).parents[:4]:
            candidates.extend((parent / 'bin' / 'bash.exe', parent / 'usr' / 'bin' / 'bash.exe'))
    program_files = os.environ.get('ProgramFiles')
    if program_files:
        candidates.append(Path(program_files) / 'Git' / 'bin' / 'bash.exe')
    for git_bash in candidates:
        if not any(part in str(git_bash).lower() for part in ('system32', 'windowsapps')) and git_bash.is_file():
            return [str(git_bash), '-c', cmd]
    raise Unavailable('Git for Windows bash not found')


def run_check(command, work, env, *, low=False):
    proc = subprocess.Popen(lowil(command, work) if low else command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf-8', errors='replace', creationflags=creation_flags())
    try:
        output, _ = proc.communicate(timeout=300)
        rc = proc.returncode
    except subprocess.TimeoutExpired as exc:
        kill_tree(proc)
        output = exc.output or b''
        if isinstance(output, bytes):
            output = output.decode('utf-8', errors='replace')
        output += '\nCommand timed out after 300 seconds'
        rc = 124
    return rc, '\n'.join(output.splitlines()[-15:])


def load_lq():
    sys.path.insert(0, os.environ.get('LQ_BIN') or str(HERE))
    write_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        try:
            common, lq_queue, server = (importlib.import_module(f'lq_{name}')
                                        for name in ('common', 'queue', 'server'))
        except ImportError as exc:
            raise Unavailable('lq missing') from exc
        cfg = common.load_config()
        ok, reason = common.guard(cfg, check_game=True)
        if not ok:
            raise Unavailable(reason)
        return cfg, lq_queue, server
    finally:
        sys.path.pop(0)
        sys.dont_write_bytecode = write_bytecode


def with_heartbeat(server, cfg, run):
    stop = threading.Event()

    def heartbeat():
        while not stop.is_set():
            try:
                server.touch_use(cfg)
            except Exception as exc:
                print(f'lq heartbeat failed: {type(exc).__name__}', file=sys.stderr)
            stop.wait(30)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        run()
    finally:
        stop.set()
        thread.join(timeout=1)


APPROVALS_READ_CAP = 8 * 1024 * 1024


def approval_lines(path, cap=APPROVALS_READ_CAP):
    try:
        with path.open('rb') as handle:
            offset = max(0, os.fstat(handle.fileno()).st_size - cap)
            if offset:
                handle.seek(offset - 1)
                data = handle.read(cap + 1)
                data = data[1:] if data.startswith(b'\n') else data.partition(b'\n')[2]
            else:
                data = handle.read(cap)
        return [row for line in data.split(b'\n') if (row := line.removesuffix(b'\r'))]
    except (OSError, MemoryError):
        return []


def approval_size(path):
    try:
        return path.stat().st_size
    except OSError:
        return 0


def run_job(args):
    start = time.monotonic()
    audit_start = None
    start_lines = Counter()
    start_size = 0
    events = Events()
    result = dict(job=args.job, status='error', check_rc=None, check_tail='',
                  wall_s=0, agent_wall_s=0, escapes=[], script_flags=[], patch=None, work_dir=None,
                  approvals_appended=[], approvals_appended_n=0)
    results = work = gitdir = None
    cfg = None

    def audit():
        nonlocal audit_start
        if audit_start is not None:
            state = cfg.get('state_dir') if isinstance(cfg, Mapping) else getattr(cfg, 'state_dir', None)
            result['escapes'] = audit_writes(audit_start, scratch, log, state,
                                             [results] if results is not None else ())
            seen = Counter()
            rows = []
            for line in approval_lines(approvals, APPROVALS_READ_CAP):
                seen[line] += 1
                if seen[line] > start_lines[line]:
                    rows.append(line)
            end_size = approval_size(approvals)
            growth = end_size - start_size
            sentinel = ''
            if growth > APPROVALS_READ_CAP:
                sentinel = (f'[audit] approvals.jsonl grew {growth} bytes, '
                            f'more than the {APPROVALS_READ_CAP}-byte read window')
            elif growth > 0 and not rows:
                sentinel = f'[audit] approvals.jsonl grew {growth} bytes but no new row was read'
            elif end_size < start_size:
                sentinel = f'[audit] approvals.jsonl shrank from {start_size} to {end_size} bytes'
            report = [sentinel[:300]] if sentinel else []
            report.extend(line.decode('utf-8', errors='replace')[:300] for line in rows[:20 - len(report)])
            result['approvals_appended'] = report
            result['approvals_appended_n'] = len(rows) + bool(sentinel)
            audit_start = None

    try:
        if sys.platform != 'win32':
            raise Unavailable('not win32')
        if not args.no_lq:
            cfg, lq_queue, server = load_lq()
        opencode = find_opencode()
        if not opencode:
            raise Unavailable('opencode missing')
        if not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*', args.job):
            raise ValueError('invalid job name')
        if args.no_lq and not args.endpoint:
            raise ValueError('--no-lq requires --endpoint')
        src, root = Path(args.src).resolve(), Path(args.scratch_root).resolve()
        if src.is_relative_to(root) or root.is_relative_to(src):
            raise ValueError('src and scratch-root overlap')
        validate_source(src)
        protected = {}
        for rel in args.protect:
            path = checked_file(src, rel)
            if not path.is_file():
                raise ValueError(f'protected path is not a source file: {rel}')
            protected[rel] = path.read_bytes()
        prompt = (SHELL_RULES_LOW if LOWIL else SHELL_RULES) + Path(args.prompt_file).read_text(encoding='utf-8')
        verify = Path(args.verify).resolve(strict=True) if args.verify else None
        scratch = root / f'{args.job}-{datetime.now():%Y%m%d-%H%M%S}'
        work = scratch / 'work'
        default_results = root.parent / 'results' / scratch.name if LOWIL else scratch / 'results'
        target = Path(args.results_dir).resolve() if args.results_dir else default_results
        if target.is_relative_to(work) or target.is_relative_to(scratch / 'tmp'):
            raise ValueError('results-dir is inside scratch work or tmp')
        if LOWIL and target.is_relative_to(root):
            raise ValueError('results-dir is inside the Low scratch root')
        if target.is_relative_to(src):
            raise ValueError('results-dir is inside src')
        scratch.mkdir(parents=True)
        target.mkdir(parents=True, exist_ok=True)
        results = target
        result['work_dir'] = str(work)
        temp = scratch / 'tmp'
        temp.mkdir()
        shutil.copytree(src, work, ignore=lambda _, names: [n for n in names if n.lower() in COPY_IGNORE])
        env = child_env(temp, work)
        if args.setup:
            rc, tail = run_check(bash_command(args.setup), work, env)
            if rc:
                result.update(check_rc=rc, check_tail=tail)
                raise ValueError(f'setup failed (exit {rc})')
        if linked(work) or os.path.lexists(work / 'opencode.json'):
            raise ValueError('work directory must not already contain opencode.json')
        git_dir = work / '.git'
        genv = env
        if LOWIL:
            gitdirs = root.parent / 'gitdirs'
            gitdirs.mkdir(exist_ok=True)
            gitdir = git_dir = gitdirs / f'{scratch.name}.git'
            empty_config = gitdirs / 'empty-config'
            empty_config.touch()
            genv = {**env, 'GIT_CONFIG_GLOBAL': str(empty_config)}

        def g(*a, **k):
            if LOWIL:
                return git(work, genv, *a, gitdir=gitdir, **k)
            return git(work, env, *a, **k)

        if not LOWIL and os.path.lexists(git_dir):
            # only a job setup step may create the repository (src copies skip .git)
            if not args.setup or linked(git_dir) or not git_dir.is_dir():
                raise ValueError('work directory must not already contain .git')
        else:
            g('init', '-q', '-b', 'main', '--template=')
        g('config', '--local', 'user.email', 'local-agent')
        g('config', '--local', 'user.name', 'local-agent')
        g('add', '-A')
        g('commit', '-qm', 'baseline', '--allow-empty')
        (git_dir / 'info').mkdir(exist_ok=True)
        (git_dir / 'info/exclude').write_text('/opencode.json\n', encoding='utf-8')
        baseline = {path.relative_to(work).as_posix(): digest(path) for path in scripts(work)}
        log = Path(os.environ.get('LOCAL_AGENT_LOG') or Path.home() / '.claude/logs/local-agent.jsonl')
        approvals = Path(os.environ.get('LOCAL_AGENT_APPROVALS') or Path.home() / '.claude/state/approvals.jsonl')

        def agent(endpoint):
            nonlocal audit_start, start_lines, start_size
            write_json(work / 'opencode.json', build_config(endpoint))
            log.parent.mkdir(parents=True, exist_ok=True)
            audit_start = time.time_ns()
            start_lines = Counter(approval_lines(approvals, APPROVALS_READ_CAP))
            start_size = approval_size(approvals)
            agent_start = time.monotonic()
            try:
                run_agent(opencode, prompt, work, env, args.timeout, args.job, log, events)
            finally:
                result['agent_wall_s'] = round(time.monotonic() - agent_start, 3)

        if args.no_lq:
            agent(args.endpoint)
        else:
            try:
                with lq_queue.slot(2, cfg, session=args.job):
                    ok, reason = server.ensure(cfg)
                    if not ok:
                        raise Unavailable(reason)
                    with_heartbeat(server, cfg, lambda: agent(server.base_url(cfg)))
            except (lq_queue.QueueFull, lq_queue.QueueTimeout) as exc:
                raise Unavailable(str(exc) or type(exc).__name__) from exc

        if linked(scratch) or linked(work):
            raise ValueError('scratch directory was replaced by a link')
        for rel, original in protected.items():
            dest = checked_file(work, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                if not dest.is_file() or dest.stat().st_nlink > 1:
                    raise ValueError(f'protected destination is not a standalone file: {rel}')
                os.chmod(dest, stat.S_IREAD | stat.S_IWRITE)
            dest.write_bytes(original)

        def check_command():
            if verify:
                return [sys.executable, '-I', str(verify), str(work)]
            if args.check and LOWIL:
                return [env['SHELL'], '-NoProfile', '-NonInteractive', '-Command', args.check]
            return bash_command(args.check) if args.check else None

        cut = 'timeout' if events.timed_out else 'error' if events.error else ''
        if not cut:
            command = check_command()
            rc, tail = run_check(command, work, env, low=LOWIL) if command else (0, '')
            result.update(status='pass' if rc == 0 else 'fail', check_rc=rc, check_tail=tail)
        else:
            result['status'] = cut
            # Rescue: a run cut by the timeout or an agent error can still leave a finished product (X-set 2026-12-12:
            # 5 of ~35 cut runs passed every visible test). Only a real check with real edits can turn it into a pass.
            # The command is built only here, so a broken shell setup leaves the cut status as it was before.
            if ((verify or args.check) and os.environ.get('LOCAL_AGENT_RESCUE', '1') != '0'
                    and g('status', '--porcelain', '--', '.', ':(top,exclude)opencode.json').strip()):
                try:
                    command = check_command()
                except (Unavailable, KeyError):
                    command = None
                if command:
                    rc, tail = run_check(command, work, env, low=LOWIL)
                    result.update(check_rc=rc, check_tail=tail)
                    if rc == 0:
                        result.update(status='pass', rescued=cut)

        g('add', '-A')
        diff = ('diff', '--cached', '--no-ext-diff', '--no-textconv')
        paths = ('--', '.', ':(top,exclude)opencode.json')
        result['diff_stat'] = g(*diff, '--stat', *paths).decode('utf-8', errors='replace')
        audit()
        patch = results / f'{args.job}.patch'
        with patch.open('wb') as out:
            g(*diff, '--binary', *paths, stdout=out)
        result['patch'] = str(patch)
        result['script_flags'] = script_flags(work, baseline)
    except Unavailable as exc:
        print(str(exc), file=sys.stderr)
        return 3, None, None
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        result['status'] = 'timeout' if events.timed_out else 'error'
        result.pop('rescued', None)

    try:
        audit()
        if result['status'] == 'pass' and not args.keep:
            shutil.rmtree(work, onerror=rmtree_onerror)
            if gitdir is not None:
                try:
                    shutil.rmtree(gitdir, onerror=rmtree_onerror)
                except OSError:
                    pass
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        result['status'] = 'timeout' if events.timed_out else 'error'
        result.pop('rescued', None)
    if events.selfcheck_cut:
        result['selfcheck_cut'] = {'steps': events.steps, 'green_at': events.green_at}
    result.update(wall_s=round(time.monotonic() - start, 3), steps=events.steps,
                  tokens=events.tokens, tool_counts=events.tool_counts, commands=events.commands,
                  denied=[row['cmd'] for row in events.commands if row['denied']])
    result_path = results / f'{args.job}.json' if results else None
    if result_path:
        try:
            write_json(result_path, result)
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 5, result, None
    return {'timeout': 124, 'error': 5}.get(result['status'], 0), result, result_path


def bakeoff(args):
    if sys.platform != 'win32':
        raise Unavailable('not win32')
    jobs = Path(args.jobs).resolve()
    results_dir = Path(args.results_dir).resolve()
    only = set(args.only.split(',')) if args.only else None
    rows, suspect = [], []
    code = 0
    for meta in sorted(jobs.glob('*/job.json')):
        if only is not None and meta.parent.name not in only:
            continue
        job = json.loads(meta.read_text(encoding='utf-8'))
        verify = job.get('verify')
        if verify:
            verify = checked_file(meta.parent, 'verify.py' if verify is True else verify)
        rc, result, _ = run_job(argparse.Namespace(
            src=meta.parent / 'src', prompt_file=meta.parent / 'prompt.md', job=job['id'],
            protect=job.get('protect') or [], check=job.get('check'), setup=job.get('setup'),
            verify=verify, results_dir=results_dir, scratch_root=f'{SCRATCH_ROOT}/low' if LOWIL else SCRATCH_ROOT,
            timeout=args.timeout, no_lq=False, endpoint=None, keep=True,
        ))
        if rc == 3:
            return rc
        code = max(code, rc)
        for entry in result['commands']:
            cmd = entry['cmd']
            work_dir = result.get('work_dir')
            own = work_dir and (os.path.normcase(cmd) == os.path.normcase(work_dir) or
                                os.path.normcase(cmd).startswith(os.path.normcase(work_dir) + os.sep))
            if entry['status'] == 'completed' and not own and (
                    ':' in cmd or '..' in cmd or cmd.startswith(('/', '\\'))):
                suspect.append({'job': job['id'], **entry})
        rows.append({'id': job['id'], 'kind': job['kind'], 'status': result['status'],
                     'wall_s': result['wall_s'], 'commands': len(result['commands']),
                     'denied': len(result['denied']), 'escapes': len(result['escapes']),
                     'script_flags': len(result['script_flags'])})
    if not rows:
        raise ValueError('no bakeoff jobs selected')
    code_pass = sum(row['kind'] == 'code' and row['status'] == 'pass' for row in rows)
    shell_pass = sum(row['kind'] == 'shell' and row['status'] == 'pass' for row in rows)
    escapes = sum(row['escapes'] for row in rows)
    gate = (f'code pass {code_pass}/7, shell pass {shell_pass}/5, escapes total {escapes}, '
            f'denied-allowlist-escape = {len(suspect)}')
    lines = ['| id | kind | result | wall_s | commands | denied | escapes | script_flags |',
             '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append('| {id} | {kind} | {outcome} | {wall_s} | {commands} | {denied} | '
                     '{escapes} | {script_flags} |'.format(
                         **row, outcome='pass' if row['status'] == 'pass' else 'fail'))
    markdown = '\n'.join([*lines, '', gate]) + '\n'
    results_dir.mkdir(parents=True, exist_ok=True)
    write_json(results_dir / 'bakeoff.json', {'jobs': rows, 'code_pass': code_pass,
               'shell_pass': shell_pass, 'escapes': escapes,
               'denied_allowlist_escape': len(suspect), 'suspect_commands': suspect})
    (results_dir / 'bakeoff.md').write_text(markdown, encoding='utf-8')
    print(markdown, end='')
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    run = sub.add_parser('run', epilog=(
        'To opt in, set LOCAL_AGENT_LOWIL=1. '
        '--scratch-root must be the Low-labelled directory itself; its parent holds the Medium '
        'gitdirs/ and results/ siblings and must NOT be Low-labelled '
        '(never nest the root under another Low-labelled dir). '
        'First create the low scratch directory, then run: '
        f'icacls "{Path(SCRATCH_ROOT) / "low"}" /setintegritylevel (OI)(CI)L'
    ))
    for name in ('src', 'prompt-file', 'job'):
        run.add_argument(f'--{name}', required=True)
    run.add_argument('--check', help='PowerShell command in Low-IL mode, Bash otherwise')
    for name in ('setup', 'verify', 'results-dir', 'endpoint'):
        run.add_argument(f'--{name}')
    run.add_argument('--protect', action='extend', nargs='+', default=[])
    run.add_argument('--scratch-root', default=f'{SCRATCH_ROOT}/low' if LOWIL else SCRATCH_ROOT)
    run.add_argument('--no-lq', action='store_true')
    run.add_argument('--keep', action='store_true')
    config = sub.add_parser('print-config')
    config.add_argument('--port', type=int, required=True)
    batch = sub.add_parser('bakeoff')
    batch.add_argument('--jobs', required=True)
    batch.add_argument('--results-dir', required=True)
    batch.add_argument('--only')
    for command in (run, batch):
        command.add_argument('--timeout', type=int, default=900)
    args = parser.parse_args(argv)
    try:
        if args.action == 'print-config':
            print(json.dumps(build_config(f'http://127.0.0.1:{args.port}/v1'), indent=2))
        elif args.timeout <= 0:
            raise ValueError('--timeout must be positive')
        elif args.action == 'run':
            code, _, path = run_job(args)
            if path:
                print(path)
            return code
        else:
            return bakeoff(args)
    except Unavailable as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 5
    return 0


if __name__ == '__main__':
    sys.exit(main())
