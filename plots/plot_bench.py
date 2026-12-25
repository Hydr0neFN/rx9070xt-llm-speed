"""Draw the README charts from the committed raw results.

usage: python plots/plot_bench.py [results/2026-12-25] [--out DIR] [--std7b]
Reads ladder.jsonl from the given folder:
- For 2026-12-25 style runs (cells S, P, M, L; loads edit1, edit2), writes
  speed-ladder.png (S, P, M bars with L thin marker across 6 loads) and
  long-edit.png (S, P, M, L with min-max whiskers for edit1 and edit2).
- For 2026-12-17 or sweep runs, writes speed-ladder.png using the cells
  present in ladder.jsonl.
- Writes linux-vs-windows.png from results/2026-12-13/std7b.json when missing
  or when --std7b is passed."""
import argparse, json, os, statistics
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, 'docs', 'img')
STD7B = os.path.join(ROOT, 'results', '2026-12-13', 'std7b.json')

TEXT, TEXT2, GRID = '#191919', '#666666', '#e6e6e6'
# Shared palette with vk-amd-kit: OURS is our build in every chart of both repos; no other series uses an orange or red hue.
OURS, OURS2, OURS3 = '#f47230', '#f9a77e', '#c9541a'  # live/repro build, earlier/other our build, private-drafter live
STOCK, STOCK2 = '#8c8c8c', '#555555'                 # stock llama.cpp, stock llama.cpp + settings
BLUE, SKY = '#0072b2', '#56b4e9'                     # other series (Windows, Linux rows of other people)
plt.rcParams.update({'font.size': 10, 'axes.edgecolor': GRID, 'axes.labelcolor': TEXT2, 'xtick.color': TEXT2,
                     'ytick.color': TEXT, 'axes.spines.top': False, 'axes.spines.right': False})

LEGACY_CELLS = [
    ('S', 'stock llama.cpp b13023'),
    ('K', '+ KV q5_0, embed table on CPU'),
    ('D', '+ DFlash2 draft model'),
    ('N', 'our build, no draft model'),
    ('B', 'our build + --spec-busy-max 2'),
    ('Q', 'our build + per-lane draft switch, draft 4, busy-max 4'),
    ('P', 'LIVE SETTING: our build + per-lane draft switch, draft 3'),
]
LEGACY_LOADS = [
    ('c1', '1 request (code)'),
    ('n4code', '4 parallel requests (code)'),
    ('n4mix', '4 parallel requests (code + prose)'),
]
LEGACY_OUR_BUILD = ('N', 'B', 'Q', 'P')

NEW_CELLS = [
    ('S', 'S: stock b13023'),
    ('P', 'P: 2026-12-17 live build'),
    ('M', 'M: kit6 + public DFlash2 + n-gram'),
]
NEW_LOADS = [
    ('c1', '1 request (code)'),
    ('p1', '1 request (prose A)'),
    ('p2', '1 request (prose B)'),
    ('n2mix', '2 requests (mixed)'),
    ('n4code', '4 requests (code)'),
    ('n4mix', '4 requests (mixed)'),
]
EDIT_CELLS = [
    ('S', 'S: stock b13023'),
    ('P', 'P: 2026-12-17 live build'),
    ('M', 'M: kit6 + public DFlash2 + n-gram'),
    ('L', 'L: M + private K18 (live)'),
]
EDIT_LOADS = [
    ('edit1', '1 request (50-line Python rename)'),
    ('edit2', '2 parallel requests (50-line Python rename)'),
]


def _load_rows(res_dir):
    with open(os.path.join(res_dir, 'ladder.jsonl'), encoding='utf8') as f:
        return [json.loads(l) for l in f if l.strip()]


def _stats(rows, cell, load):
    ag = [r['agg'] for r in rows if r.get('cell') == cell and r.get('load') == load]
    if not ag:
        return None
    return statistics.median(ag), min(ag), max(ag), len(ag)


def ladder_20261225(rows, img_dir):
    fig, axes = plt.subplots(2, 3, figsize=(13.2, 6.2), sharey=True)
    axes_flat = axes.ravel()
    y = list(range(len(NEW_CELLS)))[::-1]
    colors = {'S': STOCK, 'P': OURS2, 'M': OURS}

    for ax, (load, title) in zip(axes_flat, NEW_LOADS):
        vals = []
        for c, _ in NEW_CELLS:
            st = _stats(rows, c, load)
            vals.append(st[0] if st else 0.0)
        l_st = _stats(rows, 'L', load)
        l_val = l_st[0] if l_st else None

        ax.barh(y, vals, height=0.58, color=[colors[c] for c, _ in NEW_CELLS], edgecolor='white', linewidth=2)
        if l_val is not None:
            ax.plot([l_val, l_val], [y[-1] - 0.30, y[-1] + 0.30], color='#191919', linewidth=2.2, zorder=4)

        base = vals[0] or 1.0
        max_x = max(vals + ([l_val] if l_val is not None else []))
        for yi, (c, _), v in zip(y, NEW_CELLS, vals):
            if c == 'S':
                lab = '%.0f' % v
                x_pos = v + max_x * 0.025
            else:
                pct = round((v / base - 1) * 100) or 0
                lab = '%.0f  (%+.0f %%)' % (v, pct)
                anchor = max(v, l_val) if (c == 'M' and l_val is not None) else v
                x_pos = anchor + max_x * 0.03
            is_m = c == 'M'
            ax.text(x_pos, yi, lab, va='center', color=TEXT, fontsize=9.5 if is_m else 9,
                    fontweight='bold' if is_m else 'normal')

        ax.set_title(title, color=TEXT, fontsize=10, loc='left', fontweight='bold')
        ax.set_xlim(0, max_x * 1.48)
        ax.set_ylim(-0.6, len(NEW_CELLS) - 0.4)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        if ax in axes[1]:
            ax.set_xlabel('tok/s, all requests together (median)')

    for row_axes in axes:
        row_axes[0].set_yticks(y)
        row_axes[0].set_yticklabels([n for _, n in NEW_CELLS])
        for t, (c, _) in zip(row_axes[0].get_yticklabels(), NEW_CELLS):
            if c == 'M':
                t.set_fontweight('bold')
                t.set_color(OURS)

    handles = [
        Patch(facecolor=STOCK, label='S: stock llama.cpp b13023'),
        Patch(facecolor=OURS2, label='P: 2026-12-17 live build (old patches)'),
        Patch(facecolor=OURS, label='M: kit6 + public DFlash2 + n-gram'),
        Line2D([0], [0], color='#191919', linewidth=2.2, marker='|', markersize=10, linestyle='None',
               label='L: M + private K18 (live, within noise of M)'),
    ]
    fig.legend(handles=handles, loc='upper left', bbox_to_anchor=(0.01, 0.94), frameon=False, ncol=2, fontsize=9)
    fig.suptitle('RX 9070 XT 16 GB, Windows 11, Vulkan — Qwen4-35B-A3B IQ2_XXS, 512 tokens, temp 0 (2026-12-25)',
                 x=0.012, ha='left', color=TEXT, fontsize=11, fontweight='bold')
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    fig.savefig(os.path.join(img_dir, 'speed-ladder.png'), dpi=150)
    plt.close(fig)


def long_edit(rows, img_dir):
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 3.8), sharey=True)
    y = list(range(len(EDIT_CELLS)))[::-1]
    colors = {'S': STOCK, 'P': OURS2, 'M': OURS, 'L': OURS3}

    for ax, (load, title) in zip(axes, EDIT_LOADS):
        stats = [_stats(rows, c, load) for c, _ in EDIT_CELLS]
        meds = [s[0] if s else 0.0 for s in stats]
        mins = [s[1] if s else 0.0 for s in stats]
        maxs = [s[2] if s else 0.0 for s in stats]
        ax.barh(y, meds, height=0.58, color=[colors[c] for c, _ in EDIT_CELLS], edgecolor='white', linewidth=2, zorder=2)

        for yi, s in zip(y, stats):
            if s:
                _, lo, hi, _ = s
                ax.plot([lo, hi], [yi, yi], color='#2b2b2b', linewidth=1.6, zorder=4)
                ax.plot([lo, lo], [yi - 0.12, yi + 0.12], color='#2b2b2b', linewidth=1.6, zorder=4)
                ax.plot([hi, hi], [yi - 0.12, yi + 0.12], color='#2b2b2b', linewidth=1.6, zorder=4)

        base = meds[0] or 1.0
        max_x = max(maxs)
        for yi, (c, _), med, hi in zip(y, EDIT_CELLS, meds, maxs):
            if c == 'S':
                lab = '%.0f' % med
            else:
                pct = round((med / base - 1) * 100) or 0
                lab = '%.0f  (%+.0f %%)' % (med, pct)
            bold = c in ('M', 'L')
            ax.text(hi + max_x * 0.025, yi, lab, va='center', color=TEXT,
                    fontsize=9.5 if bold else 9, fontweight='bold' if bold else 'normal')

        ax.set_title(title, color=TEXT, fontsize=10, loc='left', fontweight='bold')
        ax.set_xlim(0, max_x * 1.38)
        ax.set_ylim(-0.6, len(EDIT_CELLS) - 0.4)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.set_xlabel('tok/s, all requests together (median, min–max whiskers)')

    axes[0].set_yticks(y)
    axes[0].set_yticklabels([n for _, n in EDIT_CELLS])
    for t, (c, _) in zip(axes[0].get_yticklabels(), EDIT_CELLS):
        if c == 'M':
            t.set_fontweight('bold')
            t.set_color(OURS)
        elif c == 'L':
            t.set_fontweight('bold')
            t.set_color(OURS3)

    handles = [
        Patch(facecolor=STOCK, label='stock llama.cpp b13023'),
        Patch(facecolor=OURS2, label='P: 2026-12-17 live build'),
        Patch(facecolor=OURS, label='M: kit6 + public DFlash2 + n-gram'),
        Patch(facecolor=OURS3, label='L: M + private K18 (live)'),
        Line2D([0], [0], color='#2b2b2b', linewidth=1.6, marker='|', markersize=9,
               label='min–max range (S, M: n = 4; P, L: n = 8)'),
    ]
    fig.legend(handles=handles, loc='upper left', bbox_to_anchor=(0.01, 0.90), frameon=False, ncol=3, fontsize=8.8)
    fig.suptitle('Code edit speed (up to 1600 tokens, temp 0, 2026-12-25): n-gram draft drives the gain',
                 x=0.012, ha='left', color=TEXT, fontsize=11, fontweight='bold')
    fig.tight_layout(rect=(0, 0, 1, 0.78))
    fig.savefig(os.path.join(img_dir, 'long-edit.png'), dpi=150)
    plt.close(fig)


def ladder_legacy(rows, img_dir):
    present_cells = {r.get('cell') for r in rows}
    if all(c in present_cells for c, _ in LEGACY_CELLS):
        cells = LEGACY_CELLS
    else:
        ordered = [c for c in sorted(present_cells) if c]
        cells = [(c, 'P: live setting' if c == 'P' else c) for c in ordered]

    fig, axes = plt.subplots(1, 3, figsize=(13, max(3.6, 0.55 * len(cells) + 0.8)), sharey=True)
    y = list(range(len(cells)))[::-1]
    for ax, (load, title) in zip(axes, LEGACY_LOADS):
        vals = []
        for c, _ in cells:
            st = _stats(rows, c, load)
            vals.append(st[0] if st else 0.0)
        cols = [OURS if c == 'P' else OURS2 if c in LEGACY_OUR_BUILD or c not in ('S', 'K', 'D') else STOCK if c == 'S' else STOCK2
                for c, _ in cells]
        ax.barh(y, vals, height=0.62, color=cols, edgecolor='white', linewidth=2)
        base = vals[0] or 1.0
        max_v = max(vals) or 1.0
        for yi, v in zip(y, vals):
            lab = '%.0f' % v if yi == y[0] else '%.0f  (%+.0f %%)' % (v, round((v / base - 1) * 100) or 0)
            live = yi == y[-1] and cells[-1][0] == 'P'
            ax.text(v + max_v * 0.01, yi, lab, va='center', color=TEXT, fontsize=10 if live else 9,
                    fontweight='bold' if live else 'normal')
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max_v * 1.45)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.set_xlabel('tok/s, all requests together (median)')
    axes[0].set_yticks(y)
    axes[0].set_yticklabels([n for _, n in cells])
    for t, (c, _) in zip(axes[0].get_yticklabels(), cells):
        if c == 'P':
            t.set_fontweight('bold')
            t.set_color(OURS)
    fig.legend(handles=[Patch(facecolor=STOCK, label='stock llama.cpp'), Patch(facecolor=STOCK2, label='stock + settings'),
                        Patch(facecolor=OURS2, label='our build'), Patch(facecolor=OURS, label='our build, live setting')],
               loc='upper left', bbox_to_anchor=(0.005, 0.95), frameon=False, ncol=4, fontsize=9)
    fig.suptitle('Each step on the same PC: RX 9070 XT 16 GB, Windows 11, Vulkan, Qwen4-35B-A3B IQ2_XXS, 512 tokens, temp 0',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.88))
    fig.savefig(os.path.join(img_dir, 'speed-ladder.png'), dpi=150)
    plt.close(fig)


def std7b(img_dir):
    rows = json.load(open(STD7B, encoding='utf8'))
    fig, axes = plt.subplots(1, 2, figsize=(12, 3.6), sharey=True)
    for ax, (key, title) in zip(axes, [('tg128', 'decode, tg128 (tok/s)'), ('pp512', 'prompt, pp512 (tok/s)')]):
        y = list(range(len(rows)))[::-1]
        for yi, r in zip(y, rows):
            this_pc = 'this PC' in r['label']
            lin = r['os'] == 'Linux'
            color = STOCK if this_pc else SKY if lin else BLUE
            hatch = '///' if (lin and not this_pc) else None
            ax.barh(yi, r[key], height=0.62, color=color, hatch=hatch, edgecolor='white', linewidth=2)
            ax.text(r[key] * 1.01, yi, '%.0f' % r[key], va='center', color=TEXT, fontsize=9)
        ax.set_title(title, color=TEXT, fontsize=10, loc='left')
        ax.set_xlim(0, max(r[key] for r in rows) * 1.15)
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
    axes[0].set_yticks(list(range(len(rows)))[::-1])
    axes[0].set_yticklabels(['%s  [%s]' % (r['label'], r['os']) for r in rows])
    fig.legend(handles=[Patch(facecolor=STOCK, label='this PC, stock llama.cpp b13023'),
                        Patch(facecolor=BLUE, label='other user, Windows'),
                        Patch(facecolor=SKY, hatch='///', edgecolor='white', label='other user, Linux')],
               loc='upper left', bbox_to_anchor=(0.005, 0.92), frameon=False, ncol=3, fontsize=9)
    fig.suptitle('Standard llama.cpp Vulkan test: Llama 2 7B Q4_0, llama-bench -fa 1 (same model for every row)',
                 x=0.01, ha='left', color=TEXT, fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.85))
    fig.savefig(os.path.join(img_dir, 'linux-vs-windows.png'), dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description='Plot llama-server ladder results.')
    ap.add_argument('results', nargs='?', default='results/2026-12-25')
    ap.add_argument('--out', default=IMG, help='output image directory')
    ap.add_argument('--std7b', action='store_true', help='also regenerate linux-vs-windows.png')
    args = ap.parse_args()

    res_dir = args.results if os.path.isabs(args.results) else os.path.join(ROOT, args.results)
    img_dir = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    os.makedirs(img_dir, exist_ok=True)

    rows = _load_rows(res_dir)
    present_cells = {r.get('cell') for r in rows}
    present_loads = {r.get('load') for r in rows}

    if {'S', 'P', 'M', 'L'}.issubset(present_cells) and {'edit1', 'edit2'}.issubset(present_loads):
        ladder_20261225(rows, img_dir)
        long_edit(rows, img_dir)
    else:
        ladder_legacy(rows, img_dir)

    std_path = os.path.join(img_dir, 'linux-vs-windows.png')
    if args.std7b or (not os.path.exists(std_path) and os.path.exists(STD7B)):
        std7b(img_dir)

    print('wrote', img_dir)


if __name__ == '__main__':
    main()
