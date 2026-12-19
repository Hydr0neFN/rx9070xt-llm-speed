"""Draw the README charts from the committed raw results.

usage: python plots/plot_bench.py [results/2026-12-17]
Reads ladder.jsonl (llama-server runs) from the given folder and writes docs/img/speed-ladder.png.
Reads results/2026-12-13/std7b.json (standard Llama 2 7B test rows) and writes docs/img/linux-vs-windows.png."""
import json, os, statistics, sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else 'results/2026-12-17')
STD7B = os.path.join(ROOT, 'results', '2026-12-13', 'std7b.json')
IMG = os.path.join(ROOT, 'docs', 'img')
os.makedirs(IMG, exist_ok=True)

TEXT, TEXT2, GRID = '#191919', '#666666', '#e6e6e6'
# Shared palette with vk-amd-kit: OURS is our build in every chart of both repos; no other series uses an orange or red hue.
OURS, OURS2 = '#f47230', '#f9a77e'       # our build (live setting), our build (other settings)
STOCK, STOCK2 = '#8c8c8c', '#555555'     # stock llama.cpp, stock llama.cpp + settings
BLUE, SKY = '#0072b2', '#56b4e9'         # other series (here: Windows, Linux rows of other people)
plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GRID, 'axes.labelcolor': TEXT2, 'xtick.color': TEXT2,
                     'ytick.color': TEXT, 'axes.spines.top': False, 'axes.spines.right': False})

CELLS = [('S', 'stock llama.cpp b13023'), ('K', '+ KV q5_0, embed table on CPU'), ('D', '+ DFlash2 draft model'),
         ('N', 'our build, no draft model'), ('B', 'our build + --spec-busy-max 2'), ('Q', 'our build + per-lane draft switch, draft 4, busy-max 4'),
         ('P', 'LIVE SETTING: our build + per-lane draft switch, draft 3')]
LOADS = [('c1', '1 request (code)'), ('n4code', '4 parallel requests (code)'), ('n4mix', '4 parallel requests (code + prose)')]
OUR_BUILD = ('N', 'B', 'Q', 'P')

def ladder():
    rows = [json.loads(l) for l in open(os.path.join(RES, 'ladder.jsonl'), encoding='utf8') if l.strip()]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    for ax, (load, title) in zip(axes, LOADS):
        vals = []
        for c, _ in CELLS:
            ag = [r['agg'] for r in rows if r.get('cell') == c and r.get('load') == load]
            vals.append(statistics.median(ag) if ag else 0)
        y = list(range(len(CELLS)))[::-1]
        cols = [OURS if c == 'P' else OURS2 if c in OUR_BUILD else STOCK if c == 'S' else STOCK2 for c, _ in CELLS]
        ax.barh(y, vals, height=0.62, color=cols, edgecolor='white', linewidth=2)
        base = vals[0] or 1
        for yi, v in zip(y, vals):
            lab = '%.0f' % v if yi == y[0] else '%.0f  (%+.0f %%)' % (v, round((v / base - 1) * 100) or 0)
            live = yi == 0
            ax.text(v + max(vals) * 0.01, yi, lab, va='center', color=TEXT, fontsize=10 if live else 9,
                    fontweight='bold' if live else 'normal')
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max(vals) * 1.45)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
        ax.set_xlabel('tok/s, all requests together (median)')
    axes[0].set_yticks(list(range(len(CELLS)))[::-1]); axes[0].set_yticklabels([n for _, n in CELLS])
    for t, (c, _) in zip(axes[0].get_yticklabels(), CELLS):
        if c == 'P':
            t.set_fontweight('bold'); t.set_color(OURS)
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(facecolor=STOCK, label='stock llama.cpp'), Patch(facecolor=STOCK2, label='stock + settings'),
                        Patch(facecolor=OURS2, label='our build'), Patch(facecolor=OURS, label='our build, live setting')],
               loc='upper left', bbox_to_anchor=(0.005, 0.95), frameon=False, ncol=4, fontsize=9)
    fig.suptitle('Each step on the same PC: RX 9070 XT 16 GB, Windows 11, Vulkan, Qwen4-35B-A3B IQ2_XXS, 512 tokens, temp 0',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(os.path.join(IMG, 'speed-ladder.png'), dpi=150); plt.close(fig)

def std7b():
    rows = json.load(open(STD7B, encoding='utf8'))
    fig, axes = plt.subplots(1, 2, figsize=(12, 3.6), sharey=True)
    for ax, (key, title) in zip(axes, [('tg128', 'decode, tg128 (tok/s)'), ('pp512', 'prompt, pp512 (tok/s)')]):
        y = list(range(len(rows)))[::-1]
        for yi, r in zip(y, rows):
            this_pc = 'this PC' in r['label']
            lin = r['os'] == 'Linux'
            color = STOCK if this_pc else SKY if lin else BLUE
            hatch = '///' if (lin and not this_pc) else None
            ax.barh(yi, r[key], height=0.62, color=color, hatch=hatch,
                    edgecolor='white', linewidth=2)
            ax.text(r[key] * 1.01, yi, '%.0f' % r[key], va='center', color=TEXT, fontsize=9)
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max(r[key] for r in rows) * 1.15)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    axes[0].set_yticks(list(range(len(rows)))[::-1])
    axes[0].set_yticklabels(['%s  [%s]' % (r['label'], r['os']) for r in rows])
    from matplotlib.patches import Patch
    fig.legend(handles=[Patch(facecolor=STOCK, label='this PC, stock llama.cpp b13023'),
                        Patch(facecolor=BLUE, label='other user, Windows'),
                        Patch(facecolor=SKY, hatch='///', edgecolor='white', label='other user, Linux')],
               loc='upper left', bbox_to_anchor=(0.005, 0.92), frameon=False, ncol=3, fontsize=9)
    fig.suptitle('Standard llama.cpp Vulkan test: Llama 2 7B Q4_0, llama-bench -fa 1 (same model for every row)',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.85))
    fig.savefig(os.path.join(IMG, 'linux-vs-windows.png'), dpi=150); plt.close(fig)


if __name__ == '__main__':
    ladder(); std7b(); print('wrote', IMG)
