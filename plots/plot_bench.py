"""Draw the README charts from the committed raw results.

usage: python plots/plot_bench.py [results/2026-12-13]
Reads ladder.jsonl (llama-server runs) and std7b.json (standard Llama 2 7B test rows).
Writes docs/img/ladder.png and docs/img/linux-vs-windows.png.
Also reads results/2026-12-17/ladder.jsonl and writes docs/img/draft4.png (row P against row Q)."""
import json, os, statistics, sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else 'results/2026-12-13')
IMG = os.path.join(ROOT, 'docs', 'img')
os.makedirs(IMG, exist_ok=True)

TEXT, TEXT2, GRID = '#191919', '#666666', '#e6e6e6'
WIN, LINUX, BASE = '#257de0', '#f47230', '#9c9c9c'   # validated categorical slots 1-2 + neutral
plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GRID, 'axes.labelcolor': TEXT2, 'xtick.color': TEXT2,
                     'ytick.color': TEXT, 'axes.spines.top': False, 'axes.spines.right': False})

CELLS = [('S', 'stock llama.cpp b13023'), ('K', '+ KV q5_0, embed table on CPU'), ('D', '+ DFlash2 draft model'),
         ('N', 'our build, no draft model'), ('B', 'our build + --spec-busy-max 2'), ('P', 'our build + per-lane draft switch (live until 12-16)')]
LOADS = [('c1', '1 request (code)'), ('n4code', '4 parallel requests (code)'), ('n4mix', '4 parallel requests (code + prose)')]

def ladder():
    rows = [json.loads(l) for l in open(os.path.join(RES, 'ladder.jsonl'), encoding='utf8') if l.strip()]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    for ax, (load, title) in zip(axes, LOADS):
        vals = []
        for c, _ in CELLS:
            ag = [r['agg'] for r in rows if r.get('cell') == c and r.get('load') == load]
            vals.append(statistics.median(ag) if ag else 0)
        y = list(range(len(CELLS)))[::-1]
        cols = [BASE] + [WIN] * (len(CELLS) - 1)
        ax.barh(y, vals, height=0.62, color=cols, edgecolor='white', linewidth=2)
        base = vals[0] or 1
        for yi, v in zip(y, vals):
            lab = '%.0f' % v if yi == y[0] else '%.0f  (%+.0f %%)' % (v, round((v / base - 1) * 100) or 0)
            ax.text(v + max(vals) * 0.01, yi, lab, va='center', color=TEXT, fontsize=9)
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max(vals) * 1.32)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
        ax.set_xlabel('generated tok/s, all requests together (median)')
    axes[0].set_yticks(list(range(len(CELLS)))[::-1]); axes[0].set_yticklabels([n for _, n in CELLS])
    fig.suptitle('Each step on the same PC: RX 9070 XT 16 GB, Windows 11, Vulkan, Qwen4-35B-A3B IQ2_XXS, 512 tokens, temp 0',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(os.path.join(IMG, 'ladder.png'), dpi=150); plt.close(fig)

def std7b():
    rows = json.load(open(os.path.join(RES, 'std7b.json'), encoding='utf8'))
    fig, axes = plt.subplots(1, 2, figsize=(12, 3.6), sharey=True)
    for ax, (key, title) in zip(axes, [('tg128', 'decode, tg128 (tok/s)'), ('pp512', 'prompt, pp512 (tok/s)')]):
        y = list(range(len(rows)))[::-1]
        for yi, r in zip(y, rows):
            lin = r['os'] == 'Linux'
            ax.barh(yi, r[key], height=0.62, color=LINUX if lin else WIN, hatch='///' if lin else None,
                    edgecolor='white', linewidth=2)
            ax.text(r[key] * 1.01, yi, '%.0f' % r[key], va='center', color=TEXT, fontsize=9)
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max(r[key] for r in rows) * 1.15)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    axes[0].set_yticks(list(range(len(rows)))[::-1])
    axes[0].set_yticklabels(['%s  [%s]' % (r['label'], r['os']) for r in rows])
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(facecolor=WIN, label='Windows'), Patch(facecolor=LINUX, hatch='///', edgecolor='white', label='Linux')],
               loc='upper right', frameon=False, ncol=2)
    fig.suptitle('Standard llama.cpp Vulkan test: Llama 2 7B Q4_0, llama-bench -fa 1 (same model for every row)',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(os.path.join(IMG, 'linux-vs-windows.png'), dpi=150); plt.close(fig)

DLOADS = [('c1', '1 req. code'), ('c3', '1 req. code 2'), ('p1', '1 req. prose A'), ('p2', '1 req. prose B'),
          ('n2mix', '2 req. mixed'), ('n3mix', '3 req. mixed'), ('n4code', '4 req. code'), ('n4mix', '4 req. mixed')]

def draft4(res=os.path.join(ROOT, 'results', '2026-12-17')):
    rows = [json.loads(l) for l in open(os.path.join(res, 'ladder.jsonl'), encoding='utf8') if l.strip()]
    med = lambda c, ld: statistics.median([r['agg'] for r in rows if r.get('cell') == c and r.get('load') == ld] or [0])
    P = [med('P', l) for l, _ in DLOADS]; Q = [med('Q', l) for l, _ in DLOADS]
    fig, ax = plt.subplots(figsize=(13, 4.4))
    x = list(range(len(DLOADS))); w = 0.38
    ax.bar([i - w / 2 for i in x], P, w, color=BASE, edgecolor='white', linewidth=2, label='P: --spec-draft-n-max 3 --spec-busy-max 2 (old)')
    ax.bar([i + w / 2 for i in x], Q, w, color=WIN, edgecolor='white', linewidth=2, label='Q: --spec-draft-n-max 4 --spec-busy-max 4 (live)')
    for i, (p, q) in enumerate(zip(P, Q)):
        ax.text(i - w / 2, p + 2, '%.0f' % p, ha='center', color=TEXT2, fontsize=8)
        ax.text(i + w / 2, q + 2, '%.0f\n%+.0f %%' % (q, (q / p - 1) * 100 if p else 0), ha='center', color=TEXT, fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels([n for _, n in DLOADS])
    ax.set_ylim(0, max(Q + P) * 1.22); ax.set_ylabel('generated tok/s, all requests together (median)')
    ax.yaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    ax.legend(loc='upper left', frameon=False, fontsize=9)
    fig.suptitle('2026-12-17: draft length 4, drafting at all 4 slots (same build, one run; compare P and Q only with each other)',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(os.path.join(IMG, 'draft4.png'), dpi=150); plt.close(fig)

if __name__ == '__main__':
    ladder(); std7b(); draft4(); print('wrote', IMG)
