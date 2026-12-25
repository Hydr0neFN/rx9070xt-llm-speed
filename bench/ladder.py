"""Speed ladder: start llama-server with each config, send the same prompts at 1..4 parallel requests, record tok/s.

usage: python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model GGUF --draft GGUF --out DIR
  DIR = folder with llama-server.exe / llama-bench.exe. Windows only as written.
  Optional guard (off with --no-guard): LADDER_PAUSE_FILE = a text file; while it reads ON the run waits and redoes
  the current cell. LADDER_BUSY_PORT + LADDER_STOP_CMD = a port that another server must not hold, and the command
  that stops that server.
Cells (same model, same prompts from bench/prompts.json, 512 tokens, temp 0, no prompt cache):
 S stock, plain flags, KV f16, no draft | K + KV q5_0, embed table on CPU, unified KV | D K + DFlash2 draft (n-max 3)
 N our build, no draft | B specbusy build + --spec-busy-max 2 | P our build (per-lane draft switch) + --spec-busy-max 2
 Q P with --spec-draft-n-max 4 --spec-busy-max 4. Pick cells with --cells (for example --cells PQ).
 Draft sweep cells (n = --spec-draft-n-max, b = --spec-busy-max, p = --spec-draft-p-min): R n3 b4, A n2 b4, E n4 b2,
 F n3 b3, G n3 b4 p0.5, H n3 b2 p0.5, I n5 b2, J n2 b2 (results/2026-12-17-sweep).
 M kit build (--kit) + draft n-max 3 busy 2 + n-gram draft (match 48, min 16, max 64), 163840 context | L M with --draft2.
Loads edit1 / edit2: return bench/edit_source.txt with one function renamed, up to 1600 tokens, 1 and 2 requests.
Passes: the chosen cells (default SKDNBPQ), then reversed; 2 reps of 8 loads per pass. Then llama-bench on stock and our build, KV f16 and q5_0.
Writes raw.jsonl (renamed ladder.jsonl in results/), bench.jsonl, meta.json, summary.txt, DONE."""
import argparse
import sys, os, json, time, subprocess, socket, statistics, threading, hashlib, urllib.request, ast, traceback
AP = argparse.ArgumentParser()
for a in ('--stock', '--ours', '--specbusy', '--model', '--draft', '--out'): AP.add_argument(a, required=True)
AP.add_argument('--kit', default='', help='folder of the kit build, for cells M and L')
AP.add_argument('--kit-draft', default='', help='draft model for cell M (default: --draft); newer llama.cpp needs a GGUF that names its feature layers')
AP.add_argument('--draft2', default='', help='second draft model, for cell L')
AP.add_argument('--no-guard', action='store_true')
AP.add_argument('--cells', default='SKDNBPQ', help='cells to run, in pass order (default: all)')
AP.add_argument('--skip-bench', action='store_true', help='do not run llama-bench at the end')
A = AP.parse_args()
HERE = A.out.rstrip('/\\') + '/'
PY = sys.executable
GSTATE = os.environ.get('LADDER_PAUSE_FILE', '')   # absent = never ON
BUSY_PORT = int(os.environ.get('LADDER_BUSY_PORT', '0') or 0)
STOP_CMD = os.environ.get('LADDER_STOP_CMD', '')
MODEL, DRAFT = A.model, A.draft
STOCK, OURS, SPECBUSY = (d.rstrip('/\\') + '/' for d in (A.stock, A.ours, A.specbusy))
PORT = 18299
ENVV = {'GGML_VK_SUBALLOCATION_BLOCK_SIZE': '268435456'}
BASE = ['-m', MODEL, '-ngl', '99', '-np', '4', '-c', '98304', '-fa', 'on', '--jinja', '--no-webui', '--reasoning', 'auto', '--host', '127.0.0.1', '--port', str(PORT)]
KV = ['-ctk', 'q5_0', '-ctv', 'q5_0', '-ot', 'per_layer_token_embd=CPU', '-kvu']
LIVEX = ['--lazy-mode', 'on', '--load-mode', 'none']
SPEC = ['--spec-type', 'draft-dflash2', '-md', DRAFT, '--spec-draft-n-max', '3']
CELLS = {
 'S': (STOCK + 'llama-server.exe', BASE, {}),
 'K': (STOCK + 'llama-server.exe', BASE + KV + LIVEX, ENVV),
 'D': (STOCK + 'llama-server.exe', BASE + KV + LIVEX + SPEC, ENVV),
 'N': (OURS + 'llama-server.exe', BASE + KV + LIVEX, ENVV),
 'B': (SPECBUSY + 'llama-server.exe', BASE + KV + LIVEX + SPEC + ['--spec-busy-max', '2'], ENVV),
 'P': (OURS + 'llama-server.exe', BASE + KV + LIVEX + SPEC + ['--spec-busy-max', '2'], ENVV),
 'Q': (OURS + 'llama-server.exe', BASE + KV + LIVEX + SPEC[:-1] + ['4', '--spec-busy-max', '4'], ENVV),
 'R': (OURS + 'llama-server.exe', BASE + KV + LIVEX + SPEC + ['--spec-busy-max', '4'], ENVV),
}
def _sp(n, b, pmin=None):
    x = SPEC[:-1] + [str(n), '--spec-busy-max', str(b)]
    return (OURS + 'llama-server.exe', BASE + KV + LIVEX + x + (['--spec-draft-p-min', str(pmin)] if pmin else []), ENVV)
CELLS.update({'A': _sp(2, 4), 'E': _sp(4, 2), 'F': _sp(3, 3), 'G': _sp(3, 4, 0.5), 'H': _sp(3, 2, 0.5), 'I': _sp(5, 2), 'J': _sp(2, 2)})
def _kit(md):
    b = list(BASE); b[b.index('-c') + 1] = '163840'
    x = ['--spec-type', 'draft-dflash2,ngram-mod', '-md', md, '--spec-draft-n-max', '3', '--spec-busy-max', '2', '--spec-ngram-busy-max', '2',
         '--spec-ngram-mod-n-match', '48', '--spec-ngram-mod-n-min', '16', '--spec-ngram-mod-n-max', '64']
    return (A.kit.rstrip('/\\') + '/llama-server.exe', b + KV + LIVEX + x, dict(ENVV, GGML_VK_DISABLE_CODEGEN='1'))
if A.kit: CELLS['M'] = _kit(A.kit_draft or DRAFT)
if A.kit and A.draft2: CELLS['L'] = _kit(A.draft2)
BAD = [c for c in A.cells.upper() if c not in CELLS]
if BAD: AP.error('unknown cells or missing folder: %s (M needs --kit, L needs --kit and --draft2)' % ' '.join(BAD))
ORD = list(A.cells.upper())
PASSES = [ORD, ORD[::-1]]
REPS = 2
G = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'prompts.json'), encoding='utf8'))
CODE, PROSE = G['CODE'], G['PROSE']
LOADS = [('c1', [CODE[0]]), ('c3', [CODE[2]]), ('p1', [PROSE[0]]), ('p2', [PROSE[1]]),
         ('n2mix', [CODE[0], PROSE[0]]), ('n3mix', [CODE[0], CODE[1], PROSE[0]]),
         ('n4code', CODE[:4]), ('n4mix', [CODE[0], CODE[1], PROSE[0], PROSE[1]])]
N = 512
N_EDIT = 1600
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'edit_source.txt'), encoding='utf8').read()
EDIT = ['Rename the function `%s` to `%s` in this Python code, also where it is called. Return the complete code in one code block, with no other change.\n\n```python\n%s```' % (a, b, SRC)
        for a, b in (('ask', 'send_request'), ('kill', 'stop_server'))]
LOADS += [('edit1', EDIT[:1]), ('edit2', EDIT)]
NOWIN = 0x08000000

def log(*a):
    s = time.strftime('%m-%d %H:%M:%S ') + ' '.join(str(x) for x in a)
    print(s, flush=True)
    open(HERE + 'driver.log', 'a', encoding='utf8').write(s + '\n')

class Preempt(Exception): pass
def stop_req(): return os.path.exists(HERE + 'STOP')
def game_on():
    if A.no_guard or not GSTATE: return False
    try: return open(GSTATE, encoding='utf8', errors='ignore').read().strip().upper().startswith('ON')
    except OSError: return False
def listening(port):
    s = socket.socket(); s.settimeout(0.5)
    try: return s.connect_ex(('127.0.0.1', port)) == 0
    finally: s.close()

def wait_clear():
    """block until the pause file has read OFF for 5 min; stop the server on BUSY_PORT"""
    off_since = None; said = False
    while True:
        if stop_req(): raise SystemExit('STOP file')
        if game_on():
            off_since = None
            if not said: log('game-state ON: waiting'); said = True
        else:
            off_since = off_since or time.time()
            if said and time.time() - off_since < 300: pass
            else: break
        time.sleep(15)
    if said: log('game-state OFF 5 min: resuming')
    for _ in range(0 if (A.no_guard or not BUSY_PORT or not STOP_CMD) else 5):
        if not listening(BUSY_PORT): break
        r = subprocess.run(STOP_CMD, shell=True, capture_output=True, text=True, creationflags=NOWIN)
        log('stop cmd ->', r.returncode, (r.stdout or r.stderr)[:80].replace('\n', ' ')); time.sleep(8)

def chk():
    if stop_req(): raise SystemExit('STOP file')
    if game_on(): raise Preempt('game-state ON')
    if not A.no_guard and BUSY_PORT and listening(BUSY_PORT): raise Preempt('port %d busy' % BUSY_PORT)

def ask(prompt, out, k):
    body = {'messages': [{'role': 'user', 'content': prompt}], 'max_tokens': N_EDIT if prompt in EDIT else N, 'temperature': 0, 'stream': False,
            'chat_template_kwargs': {'enable_thinking': False}, 'cache_prompt': False}
    t0 = time.time()
    try:
        r = urllib.request.Request('http://127.0.0.1:%d/v1/chat/completions' % PORT, json.dumps(body).encode(), {'Content-Type': 'application/json'})
        j = json.load(urllib.request.urlopen(r, timeout=900)); w = time.time() - t0
        tm = j.get('timings') or {}; m = j['choices'][0]['message']
        n = tm.get('predicted_n') or j.get('usage', {}).get('completion_tokens') or 0
        tps = tm.get('predicted_per_second') or (n / w)
        txt = (m.get('reasoning_content') or '') + '\x00' + (m.get('content') or '')
        out[k] = {'n': n, 'tps': round(tps, 1), 'wall': round(w, 2), 'sha': hashlib.md5(txt.encode()).hexdigest()[:8],
                  'fin': j['choices'][0].get('finish_reason'), 'draft_n': tm.get('draft_n'), 'draft_acc': tm.get('draft_n_accepted'),
                  'pp_n': tm.get('prompt_n'), 'pp_tps': tm.get('prompt_per_second')}
    except Exception as e:
        out[k] = {'n': 0, 'err': repr(e)[:200], 'wall': round(time.time() - t0, 2)}

def run(prompts):
    out = [None] * len(prompts); t0 = time.time()
    th = [threading.Thread(target=ask, args=(p, out, k)) for k, p in enumerate(prompts)]
    for t in th: t.start()
    for t in th: t.join()
    s = time.time() - t0; tok = sum(o.get('n', 0) for o in out)
    return {'agg': round(tok / s, 1), 'tok': tok, 's': round(s, 2), 'lanes': out}

def version(exe):
    r = subprocess.run([exe, '--version'], capture_output=True, text=True, creationflags=NOWIN)
    return ' | '.join(l.strip() for l in (r.stdout + r.stderr).splitlines() if 'version' in l or 'built with' in l)

def start(cell):
    exe, args, env = CELLS[cell]
    e = dict(os.environ); e.update(env)
    lf = open(HERE + 'srv-%s.log' % cell, 'w', encoding='utf8')
    p = subprocess.Popen([exe] + args, stdout=lf, stderr=subprocess.STDOUT, env=e, creationflags=NOWIN)
    t0 = time.time()
    while time.time() - t0 < 240:
        if p.poll() is not None: raise RuntimeError('server %s exited rc=%s' % (cell, p.returncode))
        try:
            if json.load(urllib.request.urlopen('http://127.0.0.1:%d/health' % PORT, timeout=2)).get('status') == 'ok':
                return p, round(time.time() - t0, 1)
        except Exception: pass
        time.sleep(1)
    p.kill(); raise RuntimeError('server %s no health in 240 s' % cell)

def kill(p):
    if p and p.poll() is None:
        p.terminate()
        try: p.wait(20)
        except Exception: p.kill(); p.wait(10)
    time.sleep(3)

def do_pass(pi, order, raw):
    for cell in order:
        while True:
            wait_clear(); p = None
            try:
                p, up = start(cell); log('pass', pi, cell, 'up', up, 's')
                run([CODE[0][:40]]); run([CODE[0][:40]] * 4)    # warm-up 1 and 4 lanes
                rows = []
                for rep in range(REPS):
                    for name, ps in LOADS:
                        chk(); r = run(ps); chk()
                        r.update(cell=cell, pass_=pi, load=name, rep=rep, t=time.strftime('%H:%M:%S')); rows.append(r)
                        log(cell, pi, name, rep, 'agg', r['agg'], 'per', [o.get('tps') for o in r['lanes']], 'err', [o.get('err') for o in r['lanes'] if o.get('err')])
                with open(raw, 'a', encoding='utf8') as f:
                    for r in rows: f.write(json.dumps(r) + '\n')
                kill(p); break
            except Preempt as e:
                log('preempt', cell, e, '-> redo cell'); kill(p)
            except RuntimeError as e:
                log('cell error', cell, e); kill(p)
                with open(raw, 'a', encoding='utf8') as f: f.write(json.dumps({'cell': cell, 'pass_': pi, 'error': str(e)}) + '\n')
                break

def bench():
    out = HERE + 'bench.jsonl'
    for tag, exe in (('stock', STOCK + 'llama-bench.exe'), ('lanespec', OURS + 'llama-bench.exe')):
        for kv in ('f16', 'q5_0'):
            while True:
                wait_clear()
                cmd = [exe, '-m', MODEL, '-ngl', '99', '-fa', '1', '-ctk', kv, '-ctv', kv, '-p', '512,4096', '-n', '128', '-r', '5', '-o', 'jsonl']
                e = dict(os.environ); e.update(ENVV)
                r = subprocess.run(cmd, capture_output=True, text=True, env=e, creationflags=NOWIN)
                if game_on(): log('bench preempted by game, redo', tag, kv); continue
                n = 0
                with open(out, 'a', encoding='utf8') as f:
                    for l in r.stdout.splitlines():
                        if l.startswith('{'):
                            j = json.loads(l); j['sb_build'] = tag; f.write(json.dumps(j) + '\n'); n += 1
                log('bench', tag, kv, 'rc', r.returncode, 'rows', n, (r.stderr or '')[-160:].replace('\n', ' ') if r.returncode else '')
                break

def summary(raw):
    rows = [json.loads(l) for l in open(raw, encoding='utf8') if l.strip()]
    lines = ['ladder summary: median wall agg tok/s over passes x reps (per-lane tps median in brackets, draft acceptance)']
    for cell in ORD:
        lines.append('%s  %s' % (cell, CELLS[cell][0]))
        for name, _ in LOADS:
            rs = [r for r in rows if r.get('cell') == cell and r.get('load') == name]
            if not rs: continue
            ag = [r['agg'] for r in rs]; lt = [o.get('tps') for r in rs for o in r['lanes'] if o.get('tps')]
            dn = sum(o.get('draft_n') or 0 for r in rs for o in r['lanes']); da = sum(o.get('draft_acc') or 0 for r in rs for o in r['lanes'])
            lines.append('   %-7s agg %6.1f  sd %5.1f  n %d  lane %6.1f  acc %s  sha %s' % (name, statistics.median(ag), statistics.pstdev(ag), len(ag),
                         statistics.median(lt) if lt else 0, round(da / dn, 3) if dn else '-', sorted({o.get('sha') for r in rs for o in r['lanes']})[:4]))
    errs = [r for r in rows if r.get('error')]
    if errs: lines.append('errors: ' + json.dumps(errs)[:600])
    open(HERE + 'summary.txt', 'w', encoding='utf8').write('\n'.join(lines) + '\n')

def main():
    raw = HERE + 'raw.jsonl'
    meta = {'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'cells': {c: {'exe': v[0], 'version': version(v[0]), 'args': v[1], 'env': v[2]} for c, v in CELLS.items()},
            'loads': [n for n, _ in LOADS], 'max_tokens': N, 'max_tokens_edit': N_EDIT, 'reps': REPS, 'passes': PASSES}
    json.dump(meta, open(HERE + 'meta.json', 'w'), indent=1)
    log('ladder start')
    for pi, order in enumerate(PASSES): do_pass(pi, order, raw)
    if not A.skip_bench: bench()
    summary(raw)
    log('ladder done')

if __name__ == '__main__':
    err = ''
    try: main()
    except SystemExit as e: err = 'stopped: %s' % e
    except Exception: err = traceback.format_exc()
    if err: log('END with', err[-600:])
    try: summary(HERE + 'raw.jsonl')
    except Exception as e: log('summary failed', e)
    open(HERE + 'DONE', 'w').write(time.strftime('%m-%d %H:%M:%S ') + (err[-300:] or 'ok') + '\n')
