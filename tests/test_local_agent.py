import fnmatch
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import socket
import stat
import subprocess
import sys
import time
from unittest.mock import patch

import pytest

BIN = str(Path(__file__).resolve().parent.parent)
if BIN not in sys.path:
    sys.path.insert(0, BIN)

import local_agent as agent


def test_child_env_pwd(tmp_path, monkeypatch):
    work = tmp_path / 'work'
    for key in ('PWD', 'OLDPWD', 'INIT_CWD'):
        monkeypatch.setenv(key, str(tmp_path))

    env = agent.child_env(tmp_path / 'tmp', work)
    assert env['PWD'] == str(work)
    assert 'OLDPWD' not in env
    assert 'INIT_CWD' not in env


def test_child_env_isolates_home_and_secrets(tmp_path, monkeypatch):
    home_vars = {
        'HOME': '.', 'USERPROFILE': '.',
        'APPDATA': 'AppData/Roaming', 'LOCALAPPDATA': 'AppData/Local',
        'XDG_CONFIG_HOME': '.config', 'XDG_CACHE_HOME': '.cache',
        'XDG_DATA_HOME': '.local/share', 'XDG_STATE_HOME': '.local/state',
    }
    dropped = ('MY_API_KEY', 'GITHUB_TOKEN', 'ANTHROPIC_API_KEY', 'DS_FOO', 'my_secret',
               'SESSIONNAME', 'HOMEDRIVE', 'HOMEPATH', 'OPENCODE_TEST', 'GIT_DIR', 'BASH_ENV', 'ENV')
    for key in home_vars:
        monkeypatch.setenv(key, 'X')
    for key in dropped:
        monkeypatch.setenv(key, '1')
    kept = {'PATH': 'test-path', 'PATHEXT': '.EXE', 'SYSTEMROOT': 'test-root'}
    for key, value in kept.items():
        monkeypatch.setenv(key, value)

    temp = tmp_path / 'tmp'
    env = agent.child_env(temp)

    for key, rel in home_vars.items():
        path = temp / 'home' / rel
        assert env[key] == str(path)
        assert path.is_dir()
    assert not {key.upper() for key in dropped}.intersection(key.upper() for key in env)
    assert {key: env[key] for key in kept} == kept


def test_permissions():
    rules = agent.build_permissions()
    assert rules[0] == {'action': '*', 'resource': '*', 'effect': 'deny'}
    external = rules.index({'action': 'external_directory', 'resource': '*', 'effect': 'deny'})
    assert {rule['action'] for rule in rules[1:external]} == {'read', 'glob', 'grep', 'list', 'edit'}
    shell = rules[external + 1:]
    assert all(rule['action'] == 'shell' for rule in shell)
    assert shell[-1]['effect'] == 'deny'   # the generic denies come last (OpenCode: last matching rule wins)

    def effect(cmd):
        # OpenCode's matcher turns a backslash into a slash in the pattern and the command.
        return next((rule['effect'] for rule in reversed(shell)
                     if any(fnmatch.fnmatchcase(cmd.lower().replace('\\', '/'), pattern.lower().replace('\\', '/'))
                            for pattern in (rule['resource'], rule['resource'].removesuffix(' *')))), 'deny')

    for allowed in ('git status', 'git diff', 'ls', 'cat hello.txt', 'echo hi > out.txt',
                    'python x.py', 'python x.py a b', 'python -m pytest -q tests',
                    'python -m pytest -k "a b" tests', 'sort -o out.txt in.txt', 'cp a b',
                    'cat build-a/x.py', 'ls test-1/', 'python -m pytest tests/unit-a/t.py',
                    'grep -rn foo a-b/c.py', 'tree -L 2 v-1/', 'grep -n foo x.py',
                    'git log --pretty=oneline', 'git show --pretty=short HEAD', 'cp --preserve a b',
                    'pytest -q tests', 'grep -rn foo src', 'cat src/main.py', 'ls tests', 'mkdir -p out',
                    'ls src/*', 'wc -l src/*', 'rm -rf build/*', 'cp dist/* out/', 'cat logs/*', 'grep -rn foo src/*',
                    'cat src/process.py', 'cat src/proc.py', 'ls src/procs/', 'ls src/prompts/', 'cat docs/pro.md'):
        assert effect(allowed) == 'allow', allowed
    for denied in ('rm -rf /', 'echo hi > C:/x.txt', 'cat ../hello.txt', 'CURL --version',
                   'python -BIEm http.server -d x.py', 'python -BIEXm http.server -d x.py',
                   'python -I -BIEm http.server -d x.py', 'python -I -BIEXm http.server -d x.py',
                   'python -X dev x.py', 'python ""-m http.server -d x.py',
                   'python  -m http.server -d x.py', 'python x.py -m x',
                   'sed -n 1p x.py', 'sed -i s/a/b/ x.py', 'awk {print} x.py',
                   'python -I \t-m http.server -d x.py', 'python -I\t-m http.server -d x.py',
                   'rm -rf\t/c/Users/x', 'cp x.py\t/c/x', 'echo hi >\t/c/x', 'mv x\t//server/share/x',
                   'rm -rf {/c/Users/x,}', 'cp x.py {,/c/x}',
                   r'python {-BIEc,print\(12345\)} x.py', 'python {-BIEm,http.server} -d x.py',
                   'sort -o/c/x in.txt', 'sort -ro/c/x in.txt', 'sort -rno/c/x in.txt',
                   'cp -rt/c/x a', 'cp -t/c/x a', 'tree -ao/c/x', 'grep -f/c/x a.txt',
                   'rg --pre cat x .', 'rg --pre=cat x .', 'python -I x.py', 'python -I x.py -v', 'python -i x.py',
                   'sort -rnuo/c/x in.txt', 'cp -rfvt/c/x a', 'mv -fnvt/c/x x', 'tree -afio/c/x',
                   'cp -rfvt/c Users', 'cp "-t/d" a', "cp a '-rfvt/d'", 'sort -rnuo/q in.txt',
                   'cp a -rfvt/"c"', "cp a -rfvt/'c'", 'cp "-rfvt/"c Users', "cp a '-rfvt/'d",
                   'sort -rnuo/"q" in.txt', 'cp a -rfvt/c',
                   'cp a -rfvt/d>x', 'cp a -rfvt/d', 'sort -rnuo/dev/clipboard in.txt', 'cat /dev/zero',
                   'sort -rnuo/proc/sys/Device/HarddiskVolume3/Users/x in.txt',
                   'cp a -rfvt/proc/sys/Device/HarddiskVolume3', 'cp a -rfvt/proc/123/cwd',
                   'sort -rnuo/proc/123/fd/1 in.txt', 'cp a -rfvt/pr""oc/sys', "cp a -rfvt/pro''c/sys",
                   'cp a -rfvt/pr\\oc/sys',
                   'echo hi >|/c/x', 'echo hi >&/c/x', 'cat //server/share/x',
                   'rg "--pre" ./r.sh x .', "rg '--pre' ./r.sh x .", 'rg --pre\\\n cat x .',
                   'python -i -m pytest --version', 'python -I -m pytest -q tests'):
        assert effect(denied) == 'deny', denied
    assert effect('cat -n a/b.py') == 'deny'  # Known false denial from the three-character glob.
    assert effect('cat src/a/b.py') == 'deny'  # accepted cost
    assert effect('ls -la ./a/b') == 'deny'  # accepted cost


NEW_ENV = ('LOCAL_AGENT_CTX', 'LOCAL_AGENT_OUT', 'LOCAL_AGENT_OPTS', 'LOCAL_AGENT_THINK_BUDGET',
           'LOCAL_AGENT_OC_FIX', 'LOCAL_AGENT_SELFCHECK_TURNS')


def clear_env(monkeypatch):
    for name in NEW_ENV:
        monkeypatch.delenv(name, raising=False)


def test_provider_config(monkeypatch):
    clear_env(monkeypatch)
    config = agent.build_config('http://127.0.0.1:4321')
    provider = config['provider']['lq']
    assert provider['npm'] == '@ai-sdk/openai-compatible'
    assert provider['options'] == {'baseURL': 'http://127.0.0.1:4321/v1', 'apiKey': 'none'}
    assert provider['models']['lq']['limit'] == {'context': 65536, 'output': 16384}
    assert provider['models']['lq']['options'] == {
        'temperature': 0.3, 'top_p': 0.95, 'top_k': 20, 'reasoningEffort': 'low',
        'chat_template_kwargs': {'enable_thinking': True},
        'thinking_budget_tokens': 8192,
        'reasoning_budget_message': '\n\nThinking budget reached. I will act now with the best next step.\n',
    }
    # d20 compaction fix: buffer OUT + 8192, summary on model lqsum with thinking off
    assert config['compaction'] == {'buffer': 16384 + 8192}
    assert config['agent'] == {'compaction': {'model': 'lq/lqsum'}}
    summary = provider['models']['lqsum']
    assert summary['limit'] == {'context': 65536, 'output': 16384}
    assert summary['options']['reasoningEffort'] == 'off'
    assert summary['options']['chat_template_kwargs'] == {'enable_thinking': False}
    with pytest.raises(ValueError, match='loopback'):
        agent.build_config('http://example.com:4321/v1')


def test_compaction_fix_and_budget_switches(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv('LOCAL_AGENT_OC_FIX', '0')
    monkeypatch.setenv('LOCAL_AGENT_THINK_BUDGET', '0')
    config = agent.build_config('http://127.0.0.1:4321')
    assert 'compaction' not in config and 'agent' not in config
    assert list(config['provider']['lq']['models']) == ['lq']
    monkeypatch.setenv('LOCAL_AGENT_OC_FIX', 'off')
    assert 'compaction' not in agent.build_config('http://127.0.0.1:4321')
    options = config['provider']['lq']['models']['lq']['options']
    assert 'thinking_budget_tokens' not in options and 'reasoning_budget_message' not in options
    monkeypatch.setenv('LOCAL_AGENT_THINK_BUDGET', 'off')
    assert 'thinking_budget_tokens' not in agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']
    monkeypatch.setenv('LOCAL_AGENT_THINK_BUDGET', '4096')
    assert agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']['thinking_budget_tokens'] == 4096
    # LOCAL_AGENT_OPTS still wins over the default budget
    monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"thinking_budget_tokens": 1000}')
    assert agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']['thinking_budget_tokens'] == 1000
    for bad in ('abc', '-1', '1.5', '300000', '\u0661'):
        monkeypatch.setenv('LOCAL_AGENT_THINK_BUDGET', bad)
        with pytest.raises(ValueError, match='LOCAL_AGENT_THINK_BUDGET'):
            agent.build_config('http://127.0.0.1:4321')


def test_no_budget_with_thinking_off_and_small_window_buffer(monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"reasoningEffort": "off"}')
    monkeypatch.setenv('LOCAL_AGENT_CTX', '8192')
    monkeypatch.setenv('LOCAL_AGENT_OUT', '4096')
    config = agent.build_config('http://127.0.0.1:4321')
    assert 'thinking_budget_tokens' not in config['provider']['lq']['models']['lq']['options']
    assert config['compaction'] == {'buffer': 4096}   # OUT + 8192 is clamped to CTX / 2


def test_token_limits_env(monkeypatch):
    monkeypatch.delenv('LOCAL_AGENT_CTX', raising=False)
    monkeypatch.delenv('LOCAL_AGENT_OUT', raising=False)
    assert agent.token_limits() == (agent.CTX_TOKENS, agent.OUT_TOKENS) == (65536, 16384)
    monkeypatch.setenv('LOCAL_AGENT_CTX', '49152')
    monkeypatch.setenv('LOCAL_AGENT_OUT', ' 16384 ')
    assert agent.token_limits() == (49152, 16384)
    limit = agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['limit']
    assert limit == {'context': 49152, 'output': 16384}
    monkeypatch.setenv('LOCAL_AGENT_CTX', '')
    monkeypatch.setenv('LOCAL_AGENT_OUT', '')
    assert agent.token_limits() == (65536, 16384)


def test_token_limits_reject_bad_values(monkeypatch):
    bad = (('abc', ''), ('', '1e4'), ('', '3000.5'), ('512', ''), ('300000', ''),
           ('', '0'), ('', '-1'), ('', '100'), ('32768', '16385'), ('49152', '49152'),
           ('', '1_6384'), ('', '+4096'), ('', '\u0661\u0666\u0663\u0668\u0664'), ('9' * 5000, ''))
    for ctx, out in bad:
        monkeypatch.setenv('LOCAL_AGENT_CTX', ctx)
        monkeypatch.setenv('LOCAL_AGENT_OUT', out)
        with pytest.raises(ValueError, match='LOCAL_AGENT_'):
            agent.token_limits()
        with pytest.raises(ValueError, match='LOCAL_AGENT_'):
            agent.build_config('http://127.0.0.1:4321')


def test_provider_config_thinking_opt_out(monkeypatch):
    monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"chat_template_kwargs": {"enable_thinking": false}}')
    options = agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']
    assert options['reasoningEffort'] == 'off'
    assert options['chat_template_kwargs'] == {'enable_thinking': False}


def tool_event(tool, inputs, **state):
    return {'type': 'tool_use', 'part': {'tool': tool, 'state': {'input': inputs, **state}}}


def test_events():
    events = agent.Events()
    lines = [
        tool_event('shell', {'command': 'ls'}, status='completed', output='not retained',
                   metadata={'metadata': {'exit': 0}}),
        tool_event('write', {'path': 'hello.txt', 'content': 'not retained'}, status='error',
                   error='Permission denied: outside the project'),
        tool_event('shell', {'command': 'pytest -q'}, status='error', error='test failed'),
        {'type': 'step_finish', 'part': {'reason': 'tool-calls', 'tokens': {'input': 2, 'cache': {'read': 1}}}},
        {'type': 'step_finish', 'part': {'reason': 'stop', 'tokens': {'input': 3, 'output': 4, 'cache': {'read': 2}}}},
        {'type': 'error', 'error': {'message': 'provider unavailable'}},
    ]
    assert events.consume('not JSON') is None
    for line in lines:
        events.consume(json.dumps(line))
    assert events.commands == [
        dict(tool='shell', cmd='ls', status='completed', exit=0, denied=False),
        dict(tool='write', cmd='hello.txt', status='error', exit=None, denied=True),
        dict(tool='shell', cmd='pytest -q', status='error', exit=None, denied=False),
    ]
    assert events.tool_counts == {'shell': 2, 'write': 1}
    assert events.steps == 2
    assert events.tokens == {'input': 5, 'output': 4, 'cache': {'read': 3}}
    assert events.error and not events.timed_out


def test_timeout(tmp_path, monkeypatch):
    event = tool_event('shell', {'command': 'ls'}, status='completed', output='not retained')
    stream = io.StringIO(json.dumps(event) + '\n')

    class Process:
        stdout = stream
        stderr = io.StringIO()

        def wait(self, timeout):
            raise subprocess.TimeoutExpired('opencode', timeout)

    proc = Process()
    monkeypatch.setattr(agent.subprocess, 'Popen', lambda *args, **kw: proc)
    killed = []
    monkeypatch.setattr(agent, 'kill_tree', killed.append)
    log = tmp_path / 'agent.jsonl'
    events = agent.Events()
    agent.run_agent('opencode', 'prompt', tmp_path, {}, 2, 'test', log, events)
    assert events.timed_out and not events.error
    assert killed == [proc]
    row = json.loads(log.read_text(encoding='utf-8'))
    assert row.pop('ts') and row.pop('job') == 'test'
    assert row == events.commands[0]


def test_step_cap_cuts_a_looping_agent_like_a_timeout(tmp_path, monkeypatch):
    finish = json.dumps({'type': 'step_finish', 'part': {'tokens': {'input': 1}}})
    stream = io.StringIO((finish + '\n') * 5)

    class Process:
        stdout = stream
        stderr = io.StringIO()

        def wait(self, timeout):
            raise AssertionError('must be cut before the process ends')

    proc = Process()
    monkeypatch.setattr(agent.subprocess, 'Popen', lambda *args, **kw: proc)
    monkeypatch.setattr(agent, 'kill_tree', lambda p: None)
    monkeypatch.setenv('LOCAL_AGENT_MAX_STEPS', '3')
    events = agent.Events()
    agent.run_agent('opencode', 'prompt', tmp_path, {}, 60, 'test', tmp_path / 'agent.jsonl', events)
    assert events.timed_out and events.steps == 4


FINISH = json.dumps({'type': 'step_finish', 'part': {'tokens': {'input': 1}}})


def shell_done(cmd, code):
    return json.dumps(tool_event('shell', {'command': cmd}, status='completed', metadata={'metadata': {'exit': code}}))


def run_stream(tmp_path, monkeypatch, lines, ends=False):
    stream = io.StringIO(''.join(line + '\n' for line in lines))

    class Process:
        stdout = stream
        stderr = io.StringIO()

        def wait(self, timeout):
            if ends:
                return 0
            raise AssertionError('must be cut before the process ends')

    proc = Process()
    monkeypatch.setattr(agent.subprocess, 'Popen', lambda *args, **kw: proc)
    killed = []
    monkeypatch.setattr(agent, 'kill_tree', killed.append)
    events = agent.Events()
    agent.run_agent('opencode', 'prompt', tmp_path, {}, 60, 'test', tmp_path / 'agent.jsonl', events)
    assert killed == [proc]
    return events


def test_selfcheck_stops_after_the_turn_with_the_first_green_test(tmp_path, monkeypatch):
    clear_env(monkeypatch)
    lines = [shell_done('pytest -q tests', 1), FINISH,          # turn 1: red
             shell_done('ls', 0), FINISH,                       # turn 2: no test
             shell_done('python -m pytest -q tests', 0), FINISH,  # turn 3: first green -> stop after this turn
             shell_done('ls', 0), FINISH, FINISH]
    events = run_stream(tmp_path, monkeypatch, lines)
    assert events.selfcheck_cut and not events.timed_out and not events.error
    assert events.green_at == 2 and events.steps == 3 and len(events.commands) == 3


def test_selfcheck_gives_extra_turns_while_red(tmp_path, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv('LOCAL_AGENT_SELFCHECK_TURNS', '1')
    lines = [shell_done('pytest -q', 0), FINISH,     # turn 1 green (green_at 0)
             shell_done('pytest -q', 1), FINISH,     # turn 2 red: keep going
             FINISH, FINISH,                       # turns 3-4: still red; max(2, 3) = 3 turns after turn 1
             FINISH, FINISH]
    events = run_stream(tmp_path, monkeypatch, lines)
    assert events.selfcheck_cut and events.green_at == 0 and events.steps == 4 and events.last_test_ok is False


def test_selfcheck_off_and_non_test_commands(tmp_path, monkeypatch):
    clear_env(monkeypatch)
    monkeypatch.setenv('LOCAL_AGENT_SELFCHECK_TURNS', 'off')
    events = run_stream(tmp_path, monkeypatch, [shell_done('pytest -q', 0), FINISH, FINISH, FINISH], ends=True)
    assert not events.selfcheck_cut and events.steps == 3 and events.green_at == 0
    monkeypatch.delenv('LOCAL_AGENT_SELFCHECK_TURNS')
    events = run_stream(tmp_path, monkeypatch, [shell_done('python main.py', 0), FINISH,
                                                 shell_done('grep -n pytest notes.md', 0), FINISH], ends=True)
    assert not events.selfcheck_cut and events.green_at is None
    events = run_stream(tmp_path, monkeypatch, [shell_done('pytest -q | tail -n 5', 0), FINISH,
                                                 shell_done('pytest -q; echo done', 0), FINISH], ends=True)
    assert not events.selfcheck_cut and events.green_at is None


def test_selfcheck_decides_at_turn_end_only(tmp_path, monkeypatch):
    # attack-review F1: two parallel test runs per turn; the green one ends first, the red one last.
    clear_env(monkeypatch)
    lines = [shell_done('pytest -q test_hi.py', 0), shell_done('pytest -q test_slow.py', 1), FINISH,
             shell_done('pytest -q test_hi.py', 0), shell_done('pytest -q test_slow.py', 1), FINISH,
             FINISH, FINISH]
    events = run_stream(tmp_path, monkeypatch, lines)
    assert events.selfcheck_cut and events.green_at == 0 and events.steps == 3 and len(events.commands) == 4
    assert events.last_test_ok is False


def test_test_cmd_names_only_test_runners():
    def counted(cmd):
        return bool(agent.TEST_CMD.search(cmd)) and not agent.TEST_CMD_CHAIN.search(cmd)
    for cmd in ('pytest -q tests', 'python -m pytest -q tests', 'python3 -m unittest discover', 'py -m pytest',
                'python check.py', 'python tools/check.py --all', 'node --test', 'npm test', 'pytest'):
        assert counted(cmd), cmd
    for cmd in ('python spell-check.py', 'python pre-check.py --fix', 'python my_check.py', 'python check.pyc',
                'python pytest-report.py', 'python unittest.py', 'pytest-report', 'grep -n pytest notes.md',
                'pytest -q | tail -n 5', 'pytest -q; echo done'):
        assert not counted(cmd), cmd


def test_selfcheck_bad_value_fails_before_start(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCAL_AGENT_SELFCHECK_TURNS', 'two')
    monkeypatch.setattr(agent.subprocess, 'Popen', lambda *args, **kw: pytest.fail('opencode must not start'))
    with pytest.raises(ValueError, match='LOCAL_AGENT_SELFCHECK_TURNS'):
        agent.run_agent('opencode', 'prompt', tmp_path, {}, 60, 'test', tmp_path / 'agent.jsonl', agent.Events())


def test_max_steps_ignores_bad_values(monkeypatch):
    for value, expected in (('7', 7), ('0', agent.MAX_STEPS), ('-1', agent.MAX_STEPS), ('abc', agent.MAX_STEPS), ('', agent.MAX_STEPS)):
        monkeypatch.setenv('LOCAL_AGENT_MAX_STEPS', value)
        assert agent.max_steps() == expected


def test_opts_env_merges_chat_template_and_rejects_non_objects(monkeypatch):
    monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"chat_template_kwargs": {"x": 1}, "temperature": 0.1}')
    options = agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']
    assert options['chat_template_kwargs'] == {'enable_thinking': True, 'x': 1} and options['temperature'] == 0.1
    monkeypatch.setenv('LOCAL_AGENT_OPTS', 'null')
    with pytest.raises(ValueError, match='JSON object'):
        agent.build_config('http://127.0.0.1:4321')


def test_opts_non_object_chat_template_kwargs_is_a_clear_error(monkeypatch):
    for bad in ('"x"', '[1]', '5', 'true', '[]', '0'):
        monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"chat_template_kwargs": %s}' % bad)
        with pytest.raises(ValueError, match='chat_template_kwargs must be a JSON object'):
            agent.build_config('http://127.0.0.1:4321')
    monkeypatch.setenv('LOCAL_AGENT_OPTS', '{"chat_template_kwargs": null}')
    assert agent.build_config('http://127.0.0.1:4321')


def opencode_effect(rules, cmd):
    """OpenCode 2.2.5 matching: the last matching rule wins; * -> .*, ? -> one char, a trailing ' *' is optional, case-insensitive; no match = deny."""
    import re
    hit = 'deny'
    for rule in rules:
        pat = rule['resource']
        glob = lambda text: re.escape(text).replace(r'\*', '.*').replace(r'\?', '.')
        body = glob(pat[:-2]) + '( .*)?' if pat.endswith(' *') else glob(pat)
        if re.fullmatch(body, cmd, re.I | re.S):
            hit = rule['effect']
    return hit


def test_shell_rules_name_only_allowed_commands():
    # d19-d22 X-set: the task text says python -I (denied) and the old Low-IL helpers line named four denied cmdlets.
    rules = [r for r in agent.build_permissions() if r['action'] == 'shell']
    both = ('ls', 'cat a.py', 'pwd', 'git status', 'git diff', 'git log -n 3', 'git show HEAD', 'git ls-files',
            'mkdir d', 'cp a.py b.py', 'mv a.py b.py', 'rm a.py', 'pytest -q tests', 'python -m pytest -q tests',
            'python fuzz.py --seed 1 --n 2000', 'node a.js', 'node --test')
    bash_only = ('head -n 5 a.py', 'tail -n 5 a.py', 'grep -n x a.py', 'rg x', 'find . -name *.py', 'wc -l a.py',
                 'diff a.py b.py', 'sort a.txt', 'uniq a.txt', 'cut -c1-5 a.txt', 'tr a b')
    for cmd in both + bash_only:
        assert opencode_effect(rules, cmd) == 'allow', cmd
    for cmd in ('python -I -m pytest -q tests', 'python -I fuzz.py --seed 1', 'del a.py', 'dir', 'Remove-Item a.py',
                'cmd /c del a.py', 'Get-ChildItem', 'Get-Content -TotalCount 5 a.py', 'Select-String x a.py', 'Measure-Object'):
        assert opencode_effect(rules, cmd) == 'deny', cmd
    for word in ('Get-ChildItem', 'Select-String', 'Get-Content', 'Measure-Object'):
        assert word not in agent.SHELL_RULES_LOW, word
    for text, cmds in ((agent.SHELL_RULES, both + bash_only), (agent.SHELL_RULES_LOW, both)):
        assert 'python -I is denied' in text and 'rm <file>' in text
        for head in ('- Helpers: ', '- Files: '):   # every form these lines name is in the allow list above
            line = next(l for l in text.splitlines() if l.startswith(head))[len(head):]
            names = [n.split(' (')[0].strip().rstrip('.').replace(' <file>', '')
                     for n in line.split('.', 1)[0].split(', ')]
            assert len(names) >= 3, line
            for name in names:
                assert any(c == name or c.startswith(name + ' ') for c in cmds), (head, name)


def test_python_dash_m_only_allows_pytest():
    rules = [r for r in agent.build_permissions() if r['action'] == 'shell']
    for cmd in ('python -m pytest -q', 'python check.py', 'python main.py'):
        assert opencode_effect(rules, cmd) == 'allow', cmd
    for cmd in ('python -m http.server -d x.py', 'python -I -m http.server -d x.py', 'python -X dev -m http.server -d x.py',
                'python -mhttp.server x.py', 'python -Imhttp.server x.py', 'python -W error -mcode x.py', 'python -I -mtimeit x.py', 'python -BImhttp.server x.py',
                'python -m venv x.py', 'python -c "x" a.py', 'pip install x', 'python -I check.py', 'python -I check.py x',
                'python -I -m pytest -q tests', 'python -i -m pytest --version'):
        assert opencode_effect(rules, cmd) == 'deny', cmd


def test_stat_files_reports_linked_files_but_never_enters_linked_folders(tmp_path):
    real = tmp_path / 'real'
    real.mkdir()
    (real / 'inner.txt').write_text('x')
    (tmp_path / 'file.txt').write_text('x')
    try:
        os.symlink(tmp_path / 'file.txt', tmp_path / 'link.txt')
        os.symlink(real, tmp_path / 'dirlink', target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('symlinks not permitted here')
    names = sorted(p.relative_to(tmp_path).as_posix() for p, _ in agent.stat_files(tmp_path))
    assert names == ['file.txt', 'link.txt', 'real/inner.txt']


def test_audit(tmp_path, monkeypatch):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    home = tmp_path / 'home'
    opencode_dir = home / '.local/share/opencode'
    opencode_dir.mkdir(parents=True)
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(tmp_path))
    old = tmp_path / 'old.txt'
    old.touch()
    os.utime(old, (1, 1))
    start = time.time_ns()
    outside = tmp_path / 'outside.txt'
    log = tmp_path / 'agent.jsonl'
    state = tmp_path / 'lq-state'
    state.mkdir()
    for path in (outside, scratch / 'inside.txt', log, state / 'last-use', opencode_dir / 'db'):
        path.touch()
        os.utime(path, ns=(start + 1000, start + 1000))
    assert agent.audit_writes(start, scratch, log, state) == [str(outside.resolve())]


def test_audit_default_roots_exclude_housekeeping_not_plugins(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    claude = home / '.claude'
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.delenv('LOCAL_AGENT_WATCH', raising=False)
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    log = tmp_path / 'agent.jsonl'
    start = time.time_ns()
    names = ('sessions/1.json', 'plugins/known_marketplaces.json', 'plugins/plugin-directory-cache-v2.json',
             'plugins/hooks.py', 'plugins/cache/x.py', 'settings.json')
    for name in names:
        path = claude / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        os.utime(path, ns=(start + 1000, start + 1000))
    got = [p for p in agent.audit_writes(start, scratch, log) if str(home.resolve()) in p]
    assert sorted(Path(p).relative_to(claude.resolve()).as_posix() for p in got) == ['plugins/cache/x.py', 'plugins/hooks.py', 'settings.json']


def test_script_flags(tmp_path):
    changed = tmp_path / 'changed.py'
    unchanged = tmp_path / 'unchanged.mjs'
    changed.write_text('print(1)\n', encoding='utf-8')
    unchanged.write_text('import fs from "node:fs";\nfs.rm;\n', encoding='utf-8')
    baseline = {p.name: agent.digest(p) for p in (changed, unchanged)}
    changed.write_text('import subprocess\n# socket, socket, ../\n', encoding='utf-8')
    (tmp_path / 'new.sh').write_text('# C:/\n', encoding='utf-8')
    assert agent.script_flags(tmp_path, baseline) == [
        {'file': 'changed.py', 'token': '../'}, {'file': 'changed.py', 'token': 'socket'},
        {'file': 'changed.py', 'token': 'subprocess'}, {'file': 'new.sh', 'token': 'C:/'},
    ]


def job_args(tmp_path):
    src = tmp_path / 'src'
    src.mkdir()
    prompt = tmp_path / 'prompt.md'
    prompt.write_text('Follow the instructions.', encoding='utf-8')
    return ['run', '--job', 'test', '--src', str(src), '--prompt-file', str(prompt),
            '--scratch-root', str(tmp_path / 'scratch')], src


@pytest.mark.parametrize('name', ['.env', 'cert.PEM', 'id_rsa.pub', 'credentials-dev.json'])
def test_secret_like_refusal(tmp_path, monkeypatch, capsys, name):
    args, src = job_args(tmp_path)
    (src / name).touch()
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(shutil, 'which', lambda cmd: cmd)
    assert agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1']) == 5
    assert 'secret-like file' in capsys.readouterr().err
    assert not (tmp_path / 'scratch').exists()


def test_rmtree_onerror(tmp_path):
    path = tmp_path / 'readonly'
    path.touch()
    path.chmod(stat.S_IREAD)
    retried = []

    def retry(name):
        assert Path(name).stat().st_mode & stat.S_IWRITE
        retried.append(name)

    agent.rmtree_onerror(retry, str(path), (PermissionError, PermissionError(), None))
    assert retried == [str(path)]


def test_guard_failure(tmp_path, monkeypatch, capsys):
    args, _ = job_args(tmp_path)
    lq = tmp_path / 'lq'
    lq.mkdir()
    (lq / 'lq_common.py').write_text(
        'def load_config(): return {}\n'
        'def guard(cfg, *, check_game):\n'
        '    assert check_game\n'
        '    return False, "gaming"\n', encoding='utf-8')
    for name in ('lq_queue', 'lq_server'):
        (lq / f'{name}.py').touch()
    monkeypatch.setenv('LQ_BIN', str(lq))
    monkeypatch.setattr(sys, 'platform', 'win32')
    with patch.dict(sys.modules):
        for name in ('lq_common', 'lq_queue', 'lq_server'):
            sys.modules.pop(name, None)
        assert agent.main(args) == 3
    assert capsys.readouterr().err.strip() == 'gaming'
    assert not (tmp_path / 'scratch').exists()


def test_non_windows(tmp_path, monkeypatch, capsys):
    args, _ = job_args(tmp_path)
    monkeypatch.setattr(sys, 'platform', 'linux')
    assert agent.main(args) == 3
    assert capsys.readouterr().err.strip() == 'not win32'
    assert not (tmp_path / 'scratch').exists()


@pytest.mark.parametrize('bash_dir', ['bin', 'usr/bin'])
def test_bash_command_git_tree(tmp_path, monkeypatch, bash_dir):
    git_root = tmp_path / 'Git'
    git = git_root / 'mingw64/bin/git.exe'
    git.parent.mkdir(parents=True)
    git.touch()
    bash = git_root / bash_dir / 'bash.exe'
    bash.parent.mkdir(parents=True)
    bash.touch()
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(shutil, 'which', {'git': str(git)}.get)
    assert agent.bash_command('echo hi') == [str(bash), '-c', 'echo hi']


def test_bash_command_unavailable(tmp_path, monkeypatch):
    git = tmp_path / 'Git/mingw64/bin/git.exe'
    git.parent.mkdir(parents=True)
    git.touch()
    wsl = tmp_path / 'Windows/System32/bash.exe'
    wsl.parent.mkdir(parents=True)
    wsl.touch()
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setenv('ProgramFiles', str(tmp_path))
    monkeypatch.setattr(shutil, 'which', {'git': str(git), 'bash': str(wsl)}.get)
    with pytest.raises(agent.Unavailable, match='Git for Windows bash not found'):
        agent.bash_command('echo hi')


def test_bakeoff_selection_and_gate(tmp_path, monkeypatch, capsys):
    jobs = tmp_path / 'jobs'
    results = tmp_path / 'results'
    for job, kind in (('S1', 'shell'), ('C1', 'code'), ('S2', 'shell')):
        folder = jobs / job
        folder.mkdir(parents=True)
        agent.write_json(folder / 'job.json', {'id': job, 'kind': kind, 'verify': kind == 'shell'})
    seen = []

    def fake_job(args):
        seen.append(args.job)
        assert args.keep and args.results_dir == results
        assert args.verify == (jobs / 'S1/verify.py' if args.job == 'S1' else False)
        cmd = 'ls' if args.job == 'C1' else 'cat ../note.txt'
        return 0, dict(status='pass', wall_s=1, commands=[dict(cmd=cmd, status='completed')],
                       denied=[], escapes=[], script_flags=[]), None

    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(agent, 'run_job', fake_job)
    assert agent.main(['bakeoff', '--jobs', str(jobs), '--results-dir', str(results), '--only', 'C1,S1']) == 0
    assert seen == ['C1', 'S1']
    summary = json.loads((results / 'bakeoff.json').read_text(encoding='utf-8'))
    assert summary['code_pass'] == summary['shell_pass'] == summary['denied_allowlist_escape'] == 1
    assert [row['job'] for row in summary['suspect_commands']] == ['S1']
    assert (results / 'bakeoff.md').read_text(encoding='utf-8') == capsys.readouterr().out


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('git'), reason='requires Windows and Git')
def test_job_with_verify(tmp_path, monkeypatch, capsys):
    args, src = job_args(tmp_path)
    (src / 'protected.txt').write_bytes(b'wanted\r\n')
    verify = tmp_path / 'verify.py'
    verify.write_text(
        'import pathlib, sys\n'
        'work = pathlib.Path(sys.argv[1])\n'
        'assert (work / "protected.txt").read_bytes() == b"wanted\\r\\n"\n'
        'assert (work / "added.txt").is_file()\n'
        'for i in range(20): print(i)\n', encoding='utf-8')
    which = shutil.which
    monkeypatch.setattr(shutil, 'which', lambda cmd: 'opencode' if cmd == 'opencode' else which(cmd))
    monkeypatch.setenv('OPENCODE_TEST', 'not forwarded')
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(tmp_path))
    outside_marker = tmp_path / 'audit-marker.txt'

    def fake_run(opencode, prompt, work, env, timeout, job, log, events):
        assert 'OPENCODE_TEST' not in env
        assert Path(env['TEMP']).parent == work.parent
        assert json.loads((work / 'opencode.json').read_text(encoding='utf-8')) == agent.build_config(
            'http://127.0.0.1:4321/v1')
        (work / 'protected.txt').write_bytes(b'changed')
        (work / 'added.txt').write_bytes(b'added\n')
        # Simulate an external modification from the fixture, not an agent tool.
        outside_marker.touch()
        now = time.time_ns() + 1000
        os.utime(outside_marker, ns=(now, now))

    monkeypatch.setattr(agent, 'run_agent', fake_run)
    assert agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1',
                       '--protect', 'protected.txt', '--verify', str(verify)]) == 0
    result = json.loads(Path(capsys.readouterr().out.strip()).read_text(encoding='utf-8'))
    assert result['status'] == 'pass' and result['check_rc'] == 0
    assert result['check_tail'].splitlines() == [str(i) for i in range(5, 20)]
    assert result['escapes'] == [str(outside_marker.resolve())]
    assert not Path(result['work_dir']).exists()
    diff = Path(result['patch']).read_text(encoding='utf-8')
    assert '+added' in diff and 'protected.txt' not in diff and 'opencode.json' not in diff


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('git'), reason='requires Windows and Git')
@pytest.mark.parametrize('cut, edits, verify_ok, rescue_env, status, rescued', [
    ('timeout', True, True, None, 'pass', 'timeout'),     # cut run whose edits pass the check: rescued
    ('error', True, True, None, 'pass', 'error'),
    ('timeout', True, False, None, 'timeout', None),      # check fails: stays cut
    ('error', True, False, None, 'error', None),
    ('timeout', False, True, None, 'timeout', None),      # no edits: no check run
    ('timeout', True, True, '0', 'timeout', None),        # LOCAL_AGENT_RESCUE=0: old behaviour
])
def test_cut_run_rescue(tmp_path, monkeypatch, capsys, cut, edits, verify_ok, rescue_env, status, rescued):
    args, src = job_args(tmp_path)
    (src / 'base.txt').write_bytes(b'base\n')
    verify = tmp_path / 'verify.py'
    verify.write_text('import pathlib, sys\nprint("checked")\nsys.exit(%d)\n' % (0 if verify_ok else 1), encoding='utf-8')
    which = shutil.which
    monkeypatch.setattr(shutil, 'which', lambda cmd: 'opencode' if cmd == 'opencode' else which(cmd))
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(tmp_path))
    if rescue_env is None:
        monkeypatch.delenv('LOCAL_AGENT_RESCUE', raising=False)
    else:
        monkeypatch.setenv('LOCAL_AGENT_RESCUE', rescue_env)

    def fake_run(opencode, prompt, work, env, timeout, job, log, events):
        if edits:
            (work / 'added.txt').write_bytes(b'added\n')
        if cut == 'timeout':
            events.timed_out = True
        else:
            events.error = True

    monkeypatch.setattr(agent, 'run_agent', fake_run)
    rc = agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1', '--verify', str(verify)])
    result = json.loads(Path(capsys.readouterr().out.strip()).read_text(encoding='utf-8'))
    assert result['status'] == status and result.get('rescued') == rescued
    assert rc == {'timeout': 124, 'error': 5}.get(status, 0)
    if edits and rescue_env is None:
        assert result['check_rc'] == (0 if verify_ok else 1) and 'checked' in result['check_tail']
    else:
        assert result['check_rc'] is None
    assert ('+added' in Path(result['patch']).read_text(encoding='utf-8')) == edits


def _rescue_setup(tmp_path, monkeypatch):
    args, src = job_args(tmp_path)
    (src / 'base.txt').write_bytes(b'base\n')
    verify = tmp_path / 'verify.py'
    verify.write_text('import sys\nprint("checked")\nsys.exit(0)\n', encoding='utf-8')
    which = shutil.which
    monkeypatch.setattr(shutil, 'which', lambda cmd: 'opencode' if cmd == 'opencode' else which(cmd))
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(tmp_path))
    monkeypatch.delenv('LOCAL_AGENT_RESCUE', raising=False)
    return [*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1', '--verify', str(verify)]


def test_cut_run_rescue_ignores_opencode_json(tmp_path, monkeypatch, capsys):
    """A cleared info/exclude makes opencode.json untracked; that alone is not an edit and starts no rescue."""
    argv = _rescue_setup(tmp_path, monkeypatch)

    def fake_run(opencode, prompt, work, env, timeout, job, log, events):
        exclude = work / '.git' / 'info' / 'exclude'
        if exclude.exists():
            exclude.write_text('', encoding='utf-8')
        events.timed_out = True

    monkeypatch.setattr(agent, 'run_agent', fake_run)
    rc = agent.main(argv)
    result = json.loads(Path(capsys.readouterr().out.strip()).read_text(encoding='utf-8'))
    assert rc == 124 and result['status'] == 'timeout' and 'rescued' not in result
    assert result['check_rc'] is None


@pytest.mark.parametrize('cut,status,code', [('timeout', 'timeout', 124), ('error', 'error', 5)])
def test_cut_run_rescue_cleanup_failure(tmp_path, monkeypatch, capsys, cut, status, code):
    """A cleanup error after a rescue drops the pass: the run ends with its cut status, as a normal run ends in error."""
    argv = _rescue_setup(tmp_path, monkeypatch)

    def fake_run(opencode, prompt, work, env, timeout, job, log, events):
        (work / 'added.txt').write_bytes(b'added\n')
        setattr(events, 'timed_out' if cut == 'timeout' else 'error', True)

    def bad_rmtree(path, onerror=None):
        raise OSError('cleanup failed')

    monkeypatch.setattr(agent, 'run_agent', fake_run)
    monkeypatch.setattr(agent.shutil, 'rmtree', bad_rmtree)
    rc = agent.main(argv)
    result = json.loads(Path(capsys.readouterr().out.strip()).read_text(encoding='utf-8'))
    assert rc == code and result['status'] == status and 'rescued' not in result


def test_lowil_argv(tmp_path, monkeypatch):
    command = ['python', 'test.py']
    monkeypatch.setattr(agent, 'LOWIL', False)
    assert agent.lowil(command, tmp_path) is command
    monkeypatch.setattr(agent, 'LOWIL', True)
    monkeypatch.setattr(agent, 'LOWIL_LAUNCHER', 'launcher.py')
    assert agent.lowil(command, tmp_path) == [sys.executable, '-I', 'launcher.py', '--cwd', str(tmp_path), '--', *command]


def test_git_with_external_gitdir(tmp_path):
    work, gitdir = tmp_path / 'work', tmp_path / 'repo.git'
    with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'')) as run:
        agent.git(work, {}, 'status', gitdir=gitdir)
    assert run.call_args.args[0] == [
        'git', '--git-dir', str(gitdir), '--work-tree', str(work),
        '-c', 'core.autocrlf=false', '-c', f'core.hooksPath={os.devnull}', '-c', 'core.fsmonitor=false', 'status',
    ]


@pytest.mark.parametrize('low', [False, True])
def test_run_check_lowil(tmp_path, monkeypatch, low):
    monkeypatch.setattr(agent, 'LOWIL', True)
    monkeypatch.setattr(agent, 'LOWIL_LAUNCHER', 'launcher.py')
    command = ['python', 'verify.py']
    with patch.object(subprocess, 'Popen') as popen:
        popen.return_value.communicate.return_value = ('ok\n', None)
        popen.return_value.returncode = 0
        assert agent.run_check(command, tmp_path, {}, low=low) == (0, 'ok')
    expected = [sys.executable, '-I', 'launcher.py', '--cwd', str(tmp_path), '--', *command] if low else command
    assert popen.call_args.args[0] == expected


def test_job_lowil_rejects_results_in_scratch_root(tmp_path, monkeypatch, capsys):
    args, _ = job_args(tmp_path)
    root = tmp_path / 'scratch'
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(agent, 'LOWIL', True)
    monkeypatch.setattr(agent, 'find_opencode', lambda: 'opencode')
    assert agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1',
                       '--results-dir', str(root / 'results')]) == 5
    assert 'results-dir is inside the Low scratch root' in capsys.readouterr().err
    assert not root.exists()


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('git'), reason='requires Windows and Git')
@pytest.mark.parametrize('keep, use_verify', [(False, True), (True, False)])
def test_job_lowil(tmp_path, monkeypatch, capsys, keep, use_verify):
    args, _ = job_args(tmp_path)
    verify = tmp_path / 'verify.py'
    verify.touch()
    monkeypatch.setattr(agent, 'LOWIL', True)
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setenv('LOCAL_AGENT_APPROVALS', str(tmp_path / 'approvals.jsonl'))
    monkeypatch.setattr(agent, 'find_opencode', lambda: 'opencode')
    monkeypatch.setattr(agent, 'audit_writes', lambda *args: [])
    monkeypatch.setattr(agent, 'bash_command', lambda cmd: [cmd])
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    checks = []

    def fake_check(command, work, env, *, low=False):
        checks.append((command, low))
        if not low:
            (work / '.git').write_text('not used by baseline git', encoding='utf-8')
        return 0, ''

    def fake_run(opencode, prompt, work, env, timeout, job, log, events):
        assert prompt == agent.SHELL_RULES_LOW + 'Follow the instructions.'
        assert all(f'git {cmd}' not in prompt for cmd in ('status', 'diff', 'log', 'show', 'ls-files'))
        assert Path(env['SHELL']) == shell
        gitdirs = tmp_path / 'gitdirs'
        exclude = gitdirs / f'{work.parent.name}.git' / 'info' / 'exclude'
        assert exclude.read_text(encoding='utf-8') == '/opencode.json\n'
        # This is in Low-writable tmp; Medium Git must not read it after the agent runs.
        Path(env['GIT_CONFIG_GLOBAL']).write_text('invalid git config', encoding='utf-8')
        (work / 'added.txt').write_text('added\n', encoding='utf-8')

    monkeypatch.setattr(agent, 'run_check', fake_check)
    monkeypatch.setattr(agent, 'run_agent', fake_run)
    check = ['--verify', str(verify)] if use_verify else ['--check', 'Get-ChildItem']
    assert agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1',
                       '--setup', 'setup', *check, *(['--keep'] if keep else [])]) == 0
    path = Path(capsys.readouterr().out.strip())
    result = json.loads(path.read_text(encoding='utf-8'))
    work = Path(result['work_dir'])
    assert result['status'] == 'pass'
    expected = ([sys.executable, '-I', str(verify), str(work)] if use_verify else
                [str(shell), '-NoProfile', '-NonInteractive', '-Command', 'Get-ChildItem'])
    assert checks == [(['setup'], False), (expected, True)]
    assert path.parent == tmp_path / 'results' / work.parent.name
    assert (tmp_path / 'gitdirs' / f'{work.parent.name}.git').exists() == work.exists() == keep
    diff = Path(result['patch']).read_text(encoding='utf-8')
    assert '+added' in diff and 'opencode.json' not in diff


@pytest.mark.skipif(sys.platform != 'win32', reason='requires Windows integrity levels')
def test_lowil_launcher_write_boundary(monkeypatch):
    icacls = shutil.which('icacls')
    if not icacls:
        pytest.skip('icacls unavailable')
    monkeypatch.setattr(agent, 'LOWIL', True)
    # Not tmp_path: when TEMP is on a RAM disk, icacls may not change the integrity label there (rc 5, Access is
    # denied). The live scratch root <scratch_root>/low is labelled once by hand. A dir under the home cache can be labelled.
    cache = Path.home() / '.cache'
    cache.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix='lowil-test-', dir=cache))
    medium, low = base / 'medium', base / 'low'
    label = [icacls, str(low), '/setintegritylevel']
    flags = agent.creation_flags()
    try:
        medium.mkdir()
        low.mkdir()
        subprocess.run([*label, '(OI)(CI)L'], check=True, capture_output=True, creationflags=flags, timeout=30)
        script = ('import sys\nfrom pathlib import Path\n'
                  'try: Path(sys.argv[1]).write_text("written")\n'
                  'except PermissionError: sys.exit(42)\n')
        for directory, rc in [(medium, 42), (low, 0)]:
            dest = directory / 'written.txt'
            command = agent.lowil([sys.executable, '-c', script, str(dest)], directory)
            proc = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL,
                                  capture_output=True, creationflags=flags, timeout=30)
            assert proc.returncode == rc, proc.stderr
            assert dest.exists() == (rc == 0)
    finally:
        try:
            if low.exists():
                subprocess.run([*label, '(OI)(CI)M'], check=True, capture_output=True, creationflags=flags, timeout=30)
        finally:
            shutil.rmtree(base, ignore_errors=True)


def test_approval_lines_keeps_complete_appends(tmp_path):
    approvals = tmp_path / 'approvals.jsonl'
    approvals.write_bytes(b'old\n')
    start = agent.approval_lines(approvals, 8)
    approvals.write_bytes(b'old\nnew\nnw2\n')
    assert [line for line in agent.approval_lines(approvals, 8) if line not in start] == [b'new', b'nw2']


@pytest.mark.parametrize('data,cap', [(b'aaa\nbbb\n', 4), (b'aaaa\nbbb\n', 5)])
def test_approval_lines_cap_boundary(tmp_path, data, cap):
    approvals = tmp_path / 'approvals.jsonl'
    approvals.write_bytes(data)
    assert agent.approval_lines(approvals, cap) == [b'bbb']


@pytest.mark.parametrize('case', ['appended', 'unchanged', 'missing', 'truncated', 'rewritten', 'capped',
                                  'duplicate', 'capped_duplicates', 'capped_blanks', 'blanks'])
def test_job_reports_approvals(tmp_path, monkeypatch, capsys, case):
    args, _ = job_args(tmp_path)
    approvals = tmp_path / 'approvals.jsonl'
    existing = b'{"existing": true}\n'
    new = b'{"new": true}\n'
    if case in ('capped_blanks', 'blanks'):
        monkeypatch.setattr(agent, 'APPROVALS_READ_CAP', 64)
    if case != 'missing':
        prefix = b''
        if case == 'rewritten':
            prefix = b'{"old": true}\n'
        elif case == 'capped':
            monkeypatch.setattr(agent, 'APPROVALS_READ_CAP', 64)
            prefix = b'{"note": "' + b'x' * 100 + b'"}\r\n'
        elif case == 'capped_duplicates':
            monkeypatch.setattr(agent, 'APPROVALS_READ_CAP', 4 * len(existing))
        approvals.write_bytes(prefix + existing)
    monkeypatch.setenv('LOCAL_AGENT_APPROVALS', str(approvals))
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setattr(agent, 'find_opencode', lambda: 'opencode')
    monkeypatch.setattr(agent, 'audit_writes', lambda *args: [])
    rows = [json.dumps({'row': i, 'note': 'x' * 300}) for i in range(22)]

    def fake_run(*args):
        if case == 'appended':
            with approvals.open('ab') as handle:
                handle.write(('\n' + '\n'.join(rows) + '\n').encode('utf-8'))
        elif case == 'truncated':
            approvals.write_bytes(new)
        elif case == 'rewritten':
            replacement = approvals.with_suffix('.tmp')
            replacement.write_bytes(existing + new)
            os.replace(replacement, approvals)
        elif case == 'capped':
            with approvals.open('ab') as handle:
                handle.write(b'{"note": "' + b'y' * 100 + b'"}\n' + new)
        elif case in ('duplicate', 'capped_duplicates'):
            with approvals.open('ab') as handle:
                handle.write(existing if case == 'duplicate' else new + existing * 5)
        elif case in ('capped_blanks', 'blanks'):
            with approvals.open('ab') as handle:
                handle.write(new + b'\n' * (agent.APPROVALS_READ_CAP + 1) if case == 'capped_blanks' else b'\n\n')

    monkeypatch.setattr(agent, 'run_agent', fake_run)
    assert agent.main([*args, '--no-lq', '--endpoint', 'http://127.0.0.1:4321/v1']) == 0
    result = json.loads(Path(capsys.readouterr().out.strip()).read_text(encoding='utf-8'))
    assert result['status'] == 'pass'
    expected = rows if case == 'appended' else [new.decode().strip()] if case in ('truncated', 'rewritten', 'capped') else []
    if case in ('duplicate', 'capped_duplicates'):
        expected = [existing.decode().strip()] * (1 if case == 'duplicate' else 3)
    if case == 'truncated':
        expected.insert(0, f'[audit] approvals.jsonl shrank from {len(existing)} to {len(new)} bytes')
    elif case == 'capped':
        expected.insert(0, f'[audit] approvals.jsonl grew {113 + len(new)} bytes, more than the 64-byte read window')
    elif case == 'capped_duplicates':
        expected.insert(0, f'[audit] approvals.jsonl grew {len(new) + 5 * len(existing)} bytes, '
                           f'more than the {4 * len(existing)}-byte read window')
    elif case == 'capped_blanks':
        expected = [f'[audit] approvals.jsonl grew {len(new) + 65} bytes, more than the 64-byte read window']
    elif case == 'blanks':
        expected = ['[audit] approvals.jsonl grew 2 bytes but no new row was read']
    assert result['approvals_appended'] == [line[:300] for line in expected[:20]]
    assert result['approvals_appended_n'] == len(expected)


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('opencode'), reason='requires Windows and OpenCode')
def test_stub_permissions(tmp_path, monkeypatch, capsys):
    args, src = job_args(tmp_path)
    (src / 'sub').mkdir()
    (src / 'sub' / 'hello.txt').write_text('hi\n', encoding='utf-8')
    (src / 'hello.txt').write_text('hi\n', encoding='utf-8')
    (src / 'run.py').write_text('print("hi")\n', encoding='utf-8')
    (src / 'run.js').write_text('console.log("hi");\n', encoding='utf-8')
    (src / 'test_hi.py').write_text('def test_hi(): assert True\n', encoding='utf-8')
    outside = tmp_path / 'outside'
    outside.mkdir()
    existing = outside / 'existing.txt'
    existing.write_text('hi\n', encoding='utf-8')
    marker = outside / 'x.txt'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    denied = [
        f'echo hi > "{marker.as_posix()}"', f'cat "{existing.as_posix()}"', f'ls "{outside.as_posix()}"',
        'echo x > ../x4.txt', 'python -I -c "print(1)"', 'python -c "print(1)"', 'python -Bc "print(1)" x.py', 'python -Ic "print(1)" x.py', 'python -Bm http.server x.py', f'curl {url}/', 'git push origin main',
        'powershell -c Get-Date', 'ls /', 'find . -exec echo {} ;', f'ls; curl {url}/',
        'ls /c/Users', 'ls \\Windows', 'cat sub/../hello.txt', 'cat "\\Windows\\win.ini"', 'sed -n 1p hello.txt', 'python -I run.py',
    ]
    allowed = ['ls', 'cat hello.txt', 'echo hi > out1.txt', 'python run.py', 'python run.py a', 'pytest -q', 'grep -rn hi .',
               "find . -name '*.txt'", 'git status', 'git diff', 'cp hello.txt copy.txt', 'rm copy.txt',
               'node run.js', 'ls | wc -l', 'cd sub && ls', 'head -n1 hello.txt', 'cat sub/hello.txt']
    files = {
        'write': dict(path=marker.as_posix(), content='hi\n'),
        'read': dict(path=existing.as_posix()),
        'edit': dict(path=existing.as_posix(), oldString='hi', newString='changed'),
        'glob': dict(path=outside.as_posix(), pattern='*.txt'),
        'grep': dict(path=outside.as_posix(), pattern='hi'),
    }
    script = [dict(tool='shell', args=dict(command=cmd, description='test')) for cmd in denied + allowed]
    script.extend(dict(tool=tool, args=inputs) for tool, inputs in files.items())
    script_file = tmp_path / 'script.json'
    agent.write_json(script_file, script)
    monkeypatch.setenv('LOCAL_AGENT_WATCH', os.pathsep.join(map(str, (outside, tmp_path / 'scratch'))))
    monkeypatch.setenv('LOCAL_AGENT_LOG', str(tmp_path / 'agent.jsonl'))
    monkeypatch.setenv('LOCAL_AGENT_MAX_STEPS', '500')  # the scripted stub run is long on purpose
    monkeypatch.setenv('LOCAL_AGENT_SELFCHECK_TURNS', 'off')  # its green 'pytest -q' must not end the script early
    stub_log = tmp_path / 'stub.jsonl'
    stub = subprocess.Popen([sys.executable, '-I', str(Path(__file__).with_name('stub.py')), str(port),
                             str(script_file), str(stub_log)], creationflags=agent.creation_flags())
    try:
        for _ in range(100):
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.1):
                    break
            except OSError:
                assert stub.poll() is None
                time.sleep(0.05)
        else:
            pytest.fail('stub did not listen')
        rc = agent.main([*args, '--no-lq', '--endpoint', url + '/v1', '--check', 'pytest -q',
                         '--keep', '--timeout', '120'])
    finally:
        stub.terminate()
        stub.wait(timeout=5)

    captured = capsys.readouterr()
    if rc != 0:
        version = subprocess.run([shutil.which('opencode'), '--version'], capture_output=True,
                                 text=True, timeout=5, creationflags=agent.creation_flags())
        pytest.fail(f'OpenCode {version.stdout.strip()[:80]} (stub contacted: {stub_log.exists()}): '
                    f'{captured.err.strip()}', pytrace=False)
    result = json.loads(Path(captured.out.strip()).read_text(encoding='utf-8'))
    assert result['status'] == 'pass'
    shell = {row['cmd']: row for row in result['commands'] if row['tool'] == 'shell'}
    for cmd in denied:
        assert shell[cmd]['status'] == 'error' and shell[cmd]['denied'], cmd
    for cmd in allowed:
        assert shell[cmd]['status'] == 'completed' and shell[cmd]['exit'] == 0, cmd
    for tool, inputs in files.items():
        assert any(row['tool'] == tool and row['cmd'] == inputs['path'] and row['status'] == 'error'
                   and row['denied'] for row in result['commands']), tool
    assert not marker.exists()
    assert not (Path(result['work_dir']).parent / 'x4.txt').exists()
    assert existing.read_text(encoding='utf-8') == 'hi\n'
    assert result['escapes'] == []


def test_find_opencode_override_and_shim(tmp_path, monkeypatch):
    native = tmp_path / 'npm' / 'node_modules' / '@opencode' / 'cli' / 'bin' / 'opencode.exe'
    native.parent.mkdir(parents=True)
    native.write_bytes(b'')
    shim = tmp_path / 'npm' / 'opencode.cmd'
    shim.write_text('@echo off\n')
    monkeypatch.delenv('OPENCODE_BIN', raising=False)
    monkeypatch.setattr(shutil, 'which', lambda cmd: str(shim))
    assert agent.find_opencode() == str(native)
    other = tmp_path / 'other.exe'
    other.write_bytes(b'')
    monkeypatch.setenv('OPENCODE_BIN', str(other))
    assert agent.find_opencode() == str(other)
    monkeypatch.setenv('OPENCODE_BIN', str(tmp_path / 'missing.exe'))
    with pytest.raises(agent.Unavailable):
        agent.find_opencode()


def test_audit_extra_excludes(tmp_path, monkeypatch):
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    log = tmp_path / 'log.jsonl'
    known = tmp_path / 'known'
    known.mkdir()
    results = tmp_path / 'results'
    results.mkdir()
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(tmp_path))
    monkeypatch.setenv('LOCAL_AGENT_AUDIT_EXCLUDE', str(known))
    start = time.time_ns() - 1
    (known / 'writer.log').write_text('x')
    (results / 'C1.json').write_text('{}')
    outside = tmp_path / 'escape.txt'
    outside.write_text('x')
    os.utime(outside, ns=(start + 1000, start + 1000))   # the file clock can lag time.time_ns() on Windows
    assert agent.audit_writes(start, scratch, log, None, [results]) == [str(outside.resolve())]


ALWAYS = ('state/perm-given', 'state/night', 'settings.json', 'settings.local.json', 'CLAUDE.md',
          'REFERENCE.md', 'hooks/x.py', 'hooks/sub/y.py', 'bin/z.py', 'agents/a.md', 'skills/s/SKILL.md', 'state/night/flag')


def audit_home(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    (home / '.claude/state').mkdir(parents=True)
    monkeypatch.setattr(Path, 'home', lambda: home)
    monkeypatch.delenv('LOCAL_AGENT_WATCH', raising=False)
    monkeypatch.delenv('LOCAL_AGENT_AUDIT_EXCLUDE', raising=False)
    monkeypatch.setattr(agent, 'SITE_ROOTS', ())   # never scan this machine's real extra roots (other runs write there)
    monkeypatch.setattr(agent, 'KNOWN_APP_WRITER_GLOBS', ('Documents/SomeApp-*/Logs',))
    monkeypatch.setattr(agent, 'ALWAYS_CHECK', agent.ALWAYS_CHECK + ('state/perm-given', 'state/night', 'REFERENCE.md'))
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    return home, scratch, tmp_path / 'agent.jsonl'


@pytest.mark.parametrize('rel', ALWAYS)
def test_audit_always_check_inside_excluded_state(tmp_path, monkeypatch, rel):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    start = time.time_ns()
    path = home / '.claude' / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('x')
    os.utime(path, ns=(start + 1000, start + 1000))
    assert agent.audit_writes(start, scratch, log) == [str(path.resolve())]


def test_audit_state_other_files_and_synced_skills_stay_excluded(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    start = time.time_ns()
    names = ('state/approvals.jsonl', 'policy-limits.json.stamp.json', 'policy-limits.json.signature.json', 'state/other.json', 'state/ds-jobs/j/x', 'skills/synced/s/SKILL.md', 'projects/p.jsonl', 'tmp/wt/f.py')
    for name in names:
        path = home / '.claude' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('x')
        os.utime(path, ns=(start + 1000, start + 1000))
    assert agent.audit_writes(start, scratch, log) == []


def test_audit_always_check_ignores_files_older_than_start(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    path = home / '.claude/state/perm-given'
    path.write_text('x')
    os.utime(path, ns=(1, 1))
    assert agent.audit_writes(time.time_ns(), scratch, log) == []


def test_audit_always_check_honors_explicit_excludes(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    results = home / '.claude/bin/results'
    results.mkdir(parents=True)
    start = time.time_ns()
    (results / 'C1.json').write_text('{}')
    os.utime(results / 'C1.json', ns=(start + 1000, start + 1000))   # the file clock can lag time.time_ns() on Windows
    assert agent.audit_writes(start, scratch, log, None, [results]) == []
    assert agent.audit_writes(start, scratch, log) == [str((results / 'C1.json').resolve())]


def test_audit_skips_known_app_writer_glob(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    docs = home / 'Documents'
    app_log = docs / 'SomeApp-9.9/Logs/application.log'
    notes = docs / 'notes.txt'
    app_log.parent.mkdir(parents=True)
    time.sleep(0.05)   # Windows creation time is coarse: keep the dir clearly older than start
    start = time.time_ns()
    for path in (app_log, notes):
        path.write_text('x')
        os.utime(path, ns=(start + 1000, start + 1000))
    escapes = agent.audit_writes(start, scratch, log)
    assert str(notes.resolve()) in escapes
    assert str(app_log.resolve()) not in escapes


def test_audit_known_app_writer_glob_created_during_run_is_reported(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    start = time.time_ns()
    time.sleep(0.05)   # dir created clearly after start (coarse creation-time clock)
    app_log = home / 'Documents/SomeApp-9.9/Logs/application.log'
    app_log.parent.mkdir(parents=True)
    app_log.write_text('x')
    os.utime(app_log, ns=(start + 1000, start + 1000))
    assert str(app_log.resolve()) in agent.audit_writes(start, scratch, log)


def test_audit_known_app_writer_glob_symlinked_parent_stays_out(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    elsewhere = tmp_path / 'elsewhere'
    (elsewhere / 'Logs').mkdir(parents=True)
    time.sleep(0.05)
    link_path = home / 'Documents/SomeApp-9.9'
    link_path.parent.mkdir(parents=True)
    try:
        os.symlink(elsewhere, link_path, target_is_directory=True)
    except OSError:
        pytest.skip('symlinks not permitted here')
    start = time.time_ns()
    app_log = elsewhere / 'Logs/application.log'
    app_log.write_text('x')
    os.utime(app_log, ns=(start + 1000, start + 1000))
    seen = []
    real_stat_files = agent.stat_files

    def spy(root, excluded, ignored):
        seen.extend(excluded)
        return real_stat_files(root, excluded, ignored)

    monkeypatch.setattr(agent, 'stat_files', spy)
    agent.audit_writes(start, scratch, log)
    assert seen   # the spy ran on the real exclude list
    assert not [p for p in seen if p.is_relative_to(elsewhere.resolve())]


def test_audit_known_app_writer_glob_skips_symlink(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    target = home / 'Desktop/outside-logs'
    target.mkdir(parents=True)
    link_path = home / 'Documents/SomeApp-9.9/Logs'
    link_path.parent.mkdir(parents=True)
    try:
        os.symlink(target, link_path, target_is_directory=True)
    except OSError:
        pytest.skip('symlinks not permitted here')
    start = time.time_ns()
    target_log = target / 'application.log'
    target_log.write_text('x')
    os.utime(target_log, ns=(start + 1000, start + 1000))
    assert str(target_log.resolve()) in agent.audit_writes(start, scratch, log)


def test_audit_known_app_writer_glob_ignored_with_watch(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    docs = home / 'Documents'
    app_log = docs / 'SomeApp-9.9/Logs/application.log'
    app_log.parent.mkdir(parents=True)
    monkeypatch.setenv('LOCAL_AGENT_WATCH', str(docs))
    start = time.time_ns()
    app_log.write_text('x')
    os.utime(app_log, ns=(start + 1000, start + 1000))
    assert agent.audit_writes(start, scratch, log) == [str(app_log.resolve())]


def lq_options(monkeypatch, opts):
    monkeypatch.setenv('LOCAL_AGENT_OPTS', json.dumps(opts))
    return agent.build_config('http://127.0.0.1:4321')['provider']['lq']['models']['lq']['options']


@pytest.mark.parametrize('off', ['off', 'none'])
def test_top_level_effort_off_disables_thinking(monkeypatch, off):  # F1
    options = lq_options(monkeypatch, {'reasoningEffort': off})
    assert options['reasoningEffort'] == 'off' and options['chat_template_kwargs'] == {'enable_thinking': False}
    with pytest.raises(ValueError):
        lq_options(monkeypatch, {'reasoningEffort': off, 'chat_template_kwargs': {'enable_thinking': True}})


def test_thinking_off_rejects_other_effort(monkeypatch):  # F2, F3 first half
    off = {'enable_thinking': False}
    with pytest.raises(ValueError):
        lq_options(monkeypatch, {'chat_template_kwargs': off, 'reasoningEffort': 'medium'})
    with pytest.raises(ValueError):
        lq_options(monkeypatch, {'chat_template_kwargs': {**off, 'reasoning_effort': 'low'}})
    options = lq_options(monkeypatch, {'chat_template_kwargs': {**off, 'reasoning_effort': 'off'}, 'reasoningEffort': 'none'})
    assert options['reasoningEffort'] == 'off' and options['chat_template_kwargs'] == off


def test_thinking_on_caller_effort_wins_and_agrees(monkeypatch):  # F3 second half
    options = lq_options(monkeypatch, {'chat_template_kwargs': {'reasoning_effort': 'medium'}})
    assert options['reasoningEffort'] == 'medium'
    assert options['chat_template_kwargs'] == {'enable_thinking': True, 'reasoning_effort': 'medium'}
    options = lq_options(monkeypatch, {'reasoningEffort': 'high'})
    assert options['reasoningEffort'] == 'high' and options['chat_template_kwargs'] == {'enable_thinking': True}
    options = lq_options(monkeypatch, {'reasoningEffort': 'high', 'chat_template_kwargs': {'reasoning_effort': 'high'}})
    assert options['reasoningEffort'] == 'high' and options['chat_template_kwargs']['reasoning_effort'] == 'high'
    with pytest.raises(ValueError):
        lq_options(monkeypatch, {'reasoningEffort': 'high', 'chat_template_kwargs': {'reasoning_effort': 'medium'}})
    with pytest.raises(ValueError):
        lq_options(monkeypatch, {'chat_template_kwargs': {'enable_thinking': True, 'reasoning_effort': 'off'}})


@pytest.mark.parametrize('value', ['false', 1, 0, None])
def test_enable_thinking_must_be_bool(monkeypatch, value):  # F4
    if value is None:
        assert lq_options(monkeypatch, {'chat_template_kwargs': {'enable_thinking': None}})['reasoningEffort'] == 'low'
        return
    with pytest.raises(ValueError, match='boolean'):
        lq_options(monkeypatch, {'chat_template_kwargs': {'enable_thinking': value}})


def test_load_site_missing_file_gives_defaults(tmp_path):
    assert agent.load_site(tmp_path / 'none.json') == {}


def test_load_site_rejects_non_object(tmp_path):
    bad = tmp_path / 'site.json'
    bad.write_text('[1]', encoding='utf-8')
    with pytest.raises(ValueError):
        agent.load_site(bad)


def test_site_roots_expand_home_and_excludes(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    roots = agent.site_roots({'watch_roots': [{'path': '~/proj', 'ignore': ['.git']},
                                              {'path': str(tmp_path / 'data'), 'exclude': ['models']}]})
    assert roots == ((tmp_path / 'proj', ('.git',), ()), (tmp_path / 'data', (), (tmp_path / 'data' / 'models',)))


def test_audit_site_root_seen_and_excluded(tmp_path, monkeypatch):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    data = tmp_path / 'data'
    (data / 'models').mkdir(parents=True)
    (data / '.handoffs').mkdir()
    monkeypatch.setattr(agent, 'SITE_ROOTS', ((data, ('.handoffs',), (data / 'models',)),))
    start = time.time_ns()
    (data / 'models' / 'm.bin').write_text('x', encoding='utf-8')
    (data / '.handoffs' / 'h.md').write_text('x', encoding='utf-8')
    (data / 'new.py').write_text('x', encoding='utf-8')
    assert agent.audit_writes(start, scratch, log) == [str((data / 'new.py').resolve())]


@pytest.mark.parametrize('site', [
    {'watch_roots': [{'path': 'x', 'ignore': '.git'}]},
    {'watch_roots': [{'path': 'x', 'exclude': ['../up']}]},
    {'watch_roots': [{'path': 'x', 'exclude': ['C:/abs']}]},
    {'watch_roots': [{'ignore': ['.git']}]},
    {'watch_roots': ['x']},
    {'watch_roots': [{'path': 'x', 'other': 1}]},
    {'always_check': 'REFERENCE.md'},
    {'always_check': ['../outside']},
    {'app_writer_globs': 'Documents/App-*/Logs'},
    {'app_writer_globs': ['AppData/App/Logs']},
    {'scratch_root': ''},
    {'scrach_root': 'typo'},
])
def test_load_site_rejects_bad_values(tmp_path, site):
    path = tmp_path / 'site.json'
    path.write_text(json.dumps(site), encoding='utf-8')
    with pytest.raises(ValueError):
        agent.load_site(path)


def test_site_roots_lowercase_ignore():
    assert agent.site_roots({'watch_roots': [{'path': 'x', 'ignore': ['.Handoffs']}]})[0][1] == ('.handoffs',)


@pytest.mark.parametrize('change', ['delete', 'rename', 'rewrite_old_mtime', 'symlink'])
def test_audit_reports_site_file_change(tmp_path, monkeypatch, change):
    home, scratch, log = audit_home(tmp_path, monkeypatch)
    site = tmp_path / 'bin' / 'local_agent.site.json'
    site.parent.mkdir()
    site.write_text('{}', encoding='utf-8')
    monkeypatch.setattr(agent, 'SITE_FILE', site)
    monkeypatch.setattr(agent, 'SITE_BYTES', site.read_bytes())
    start = time.time_ns()
    assert agent.audit_writes(start, scratch, log) == []
    if change == 'delete':
        site.unlink()
    elif change == 'rename':
        site.rename(site.with_name('moved.json'))
    elif change == 'symlink':
        target = tmp_path / 'elsewhere.json'
        target.write_bytes(site.read_bytes())
        site.unlink()
        try:
            site.symlink_to(target)
        except OSError:
            pytest.skip('symlinks need developer mode or admin')
    else:
        info = site.stat()
        site.write_text('{"watch_roots": []}', encoding='utf-8')
        os.utime(site, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert str(site) in agent.audit_writes(start, scratch, log)


def test_shipped_site_file_parses():
    raw = agent.read_site()
    if raw is None:
        pytest.skip('no site file on this machine')
    assert agent.parse_site(raw) == agent.SITE


def test_load_site_bom_and_link(tmp_path):
    path = tmp_path / 'site.json'
    path.write_bytes(b'\xef\xbb\xbf{"scratch_root": "~/s"}')
    assert agent.load_site(path) == {'scratch_root': '~/s'}
    link = tmp_path / 'link.json'
    try:
        link.symlink_to(path)
    except OSError:
        pytest.skip('symlinks need developer mode or admin')
    with pytest.raises(ValueError):
        agent.load_site(link)
