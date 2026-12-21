"""Draw the README quality charts from the committed CSV files.

usage: python plots/plot_quality.py
Reads results/quality/*.csv and writes:
  docs/img/quality-kld-vs-size.png
  docs/img/quality-delta-to-og.png
  docs/img/quality-our-check.png
  docs/img/quality-same-output.png
  docs/img/quality-static-vs-ud.png
  docs/img/quality-speed-vs-quality.png
"""
import csv
import os
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FixedLocator, FixedFormatter
import numpy as np

PLOTS_DIR = os.path.dirname(os.path.abspath(__file__))
if PLOTS_DIR not in sys.path:
    sys.path.insert(0, PLOTS_DIR)

# Reuse the exact palette, rcParams, and output directory from plot_bench.py.
from plot_bench import TEXT, TEXT2, GRID, OURS, OURS2, STOCK, STOCK2, BLUE, SKY, IMG

ROOT = os.path.dirname(PLOTS_DIR)
QDIR = os.path.join(ROOT, 'results', 'quality')
UNSLOTH_CSV = os.path.join(QDIR, 'unsloth_quants.csv')
ISTA_CSV = os.path.join(QDIR, 'ista_iq2s_delta.csv')
K9_CSV = os.path.join(QDIR, 'k9_kld.csv')
K9_STATIC_CSV = os.path.join(QDIR, 'k9_static_kld.csv')
SHA_CSV = os.path.join(QDIR, 'output_sha.csv')
KLD_STOCK_CSV = os.path.join(QDIR, 'kld_vs_stock.csv')
LB_QUANT_CSV = os.path.join(QDIR, 'llama_bench_by_quant.csv')
TASK_RUN_CSV = os.path.join(QDIR, 'task_run.csv')

STOCK_LIGHT = '#b0b0b0'  # lighter grey in #8c8c8c family for rows above the 16 GB-fit limit
STOCK_LIGHT_LINE = '#c4c4c4'

FIT_GB_MAX = 12.45  # Between UD-IQ2_XXS (11.9 GB) and UD-IQ2_XS (13.0 GB) on a 16 GB GPU.
CELL_LABELS = [
    ('S', 'S: stock b13023, KV f16'),
    ('K', 'K: stock + KV q5_0, embed CPU'),
    ('N', 'N: our build, no draft'),
    ('D', 'D: K + DFlash2 draft'),
    ('B', 'B: our build, busy-max 2'),
    ('P', 'P: LIVE (per-lane, draft 3)'),
    ('Q', 'Q: draft 4, busy-max 4'),
]
PROMPT_LABELS = [
    ('c1', 'c1\n(code: LRU cache)'),
    ('c3', 'c3\n(code: TS heap)'),
    ('p1', 'p1\n(prose: heat pump)'),
    ('p2', 'p2\n(prose: travel)'),
]


def _read_csv(path):
    with open(path, encoding='utf8', newline='') as f:
        return list(csv.DictReader(f))


def _opt_float(val):
    val = (val or '').strip()
    return float(val) if val else None


def plot_kld_vs_size():
    rows = _read_csv(UNSLOTH_CSV)
    gb = np.array([float(r['shard1_gb']) for r in rows])
    kld = np.array([float(r['kld_vs_bf16']) for r in rows])
    top1 = np.array([float(r['top1_pct']) for r in rows])
    quants = [r['quant'] for r in rows]
    ours_idx = next(i for i, r in enumerate(rows) if r['ours'] == '1')
    q8_idx = quants.index('UD-Q8_K_XL')
    x_min, x_max = 8.4, 42.6

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.6), sharex=True)

    for ax in (ax1, ax2):
        ax.axvspan(x_min, FIT_GB_MAX, color=OURS2, alpha=0.14, zorder=0)
        ax.axvline(FIT_GB_MAX, color=OURS2, linestyle='--', linewidth=1.0, zorder=1)
        ax.set_xlim(x_min, x_max)
        ax.grid(True, which='major', color=GRID, linewidth=0.8, zorder=0)
        ax.set_axisbelow(True)
        ax.set_xlabel('shard 1 size, GPU weights (GB)')

    # Left panel: mean KLD vs BF16 (log scale, lower is better).
    ax1.plot(gb, kld, color=STOCK, linewidth=1.4, zorder=2)
    other_mask = np.arange(len(rows)) != ours_idx
    ax1.scatter(gb[other_mask], kld[other_mask], s=32, color=STOCK, edgecolor='white', linewidth=0.7, zorder=3)
    ax1.scatter([gb[ours_idx]], [kld[ours_idx]], s=95, color=OURS, edgecolor='white', linewidth=1.2, zorder=4)
    ax1.set_yscale('log')
    ax1.set_ylim(0.012, 0.48)
    ax1.yaxis.set_major_locator(FixedLocator([0.02, 0.05, 0.1, 0.2, 0.3]))
    ax1.yaxis.set_major_formatter(FixedFormatter(['0.02', '0.05', '0.10', '0.20', '0.30']))
    ax1.yaxis.set_minor_formatter(FixedFormatter([]))
    ax1.set_ylabel('mean KLD vs BF16 (log scale, lower is better)')
    ax1.set_title('Mean KLD vs BF16 (log scale)', color=TEXT, fontsize=10, loc='left')

    ax1.text(8.75, 0.015, 'fits 16 GB\n4 × 98K KV\n+ DFlash2',
             color=TEXT2, fontsize=7.5, va='bottom', ha='left')
    ax1.annotate(
        f"UD-IQ2_XXS\nour pick: {kld[ours_idx]:.4f} / {top1[ours_idx]:.1f} %",
        xy=(gb[ours_idx], kld[ours_idx]), xytext=(gb[ours_idx] + 4.0, 0.26),
        color=OURS, fontsize=8.5, fontweight='bold', va='center',
        arrowprops=dict(arrowstyle='-', color=OURS, lw=1.0),
    )
    ax1.annotate(
        f"UD-Q8_K_XL\n(near-OG: {kld[q8_idx]:.4f})",
        xy=(gb[q8_idx], kld[q8_idx]), xytext=(gb[q8_idx] - 2.0, 0.036),
        color=STOCK2, fontsize=8, ha='right', va='bottom',
        arrowprops=dict(arrowstyle='-', color=STOCK, lw=0.9),
    )
    for name, dx, dy, ha in [('UD-IQ1_S', 0.4, 0.06, 'left'),
                             ('UD-IQ2_M', 0.9, 0.035, 'left'),
                             ('UD-Q4_K_XL', 0.5, 0.026, 'left')]:
        i = quants.index(name)
        ax1.annotate(name.replace('UD-', ''), xy=(gb[i], kld[i]), xytext=(gb[i] + dx, kld[i] + dy),
                     color=TEXT2, fontsize=7.5, ha=ha,
                     arrowprops=dict(arrowstyle='-', color=GRID, lw=0.8))

    # Right panel: top-1 agreement % (higher is better).
    ax2.plot(gb, top1, color=STOCK, linewidth=1.4, zorder=2)
    ax2.scatter(gb[other_mask], top1[other_mask], s=32, color=STOCK, edgecolor='white', linewidth=0.7, zorder=3)
    ax2.scatter([gb[ours_idx]], [top1[ours_idx]], s=95, color=OURS, edgecolor='white', linewidth=1.2, zorder=4)
    ax2.set_ylim(78.0, 97.8)
    ax2.set_ylabel('top-1 agreement vs BF16 (%)')
    ax2.set_title('Top-1 token agreement vs BF16', color=TEXT, fontsize=10, loc='left')

    ax2.text(8.75, 97.1, 'fits 16 GB\n4 × 98K KV\n+ DFlash2',
             color=TEXT2, fontsize=7.5, va='top', ha='left')
    ax2.annotate(
        f"UD-IQ2_XXS\nour pick: {kld[ours_idx]:.4f} / {top1[ours_idx]:.1f} %",
        xy=(gb[ours_idx], top1[ours_idx]), xytext=(gb[ours_idx] + 4.2, 81.2),
        color=OURS, fontsize=8.5, fontweight='bold', va='center',
        arrowprops=dict(arrowstyle='-', color=OURS, lw=1.0),
    )
    ax2.annotate(
        f"UD-Q8_K_XL\n(near-OG: {top1[q8_idx]:.1f} %)",
        xy=(gb[q8_idx], top1[q8_idx]), xytext=(gb[q8_idx] - 2.0, 92.2),
        color=STOCK2, fontsize=8, ha='right', va='top',
        arrowprops=dict(arrowstyle='-', color=STOCK, lw=0.9),
    )
    for name, dx, dy, ha in [('UD-IQ1_S', 0.4, -1.6, 'left'),
                             ('UD-IQ2_M', 1.2, -2.0, 'left'),
                             ('UD-Q4_K_XL', 0.6, -2.0, 'left')]:
        i = quants.index(name)
        ax2.annotate(name.replace('UD-', ''), xy=(gb[i], top1[i]), xytext=(gb[i] + dx, top1[i] + dy),
                     color=TEXT2, fontsize=7.5, ha=ha,
                     arrowprops=dict(arrowstyle='-', color=GRID, lw=0.8))

    fig.legend(
        handles=[
            plt.Line2D([0], [0], marker='o', color=STOCK, markerfacecolor=STOCK,
                       markeredgecolor='white', markersize=6, label='other UD quants (20)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=OURS,
                       markeredgecolor='white', markersize=9, label='UD-IQ2_XXS (our pick)'),
        ],
        loc='upper left', bbox_to_anchor=(0.01, 0.92), frameon=False, ncol=2, fontsize=9,
    )
    fig.suptitle(
        'How much does 2-bit cost? UD-IQ2_XXS gives 0.1935 KLD and 84.0 % top-1 agreement to fit on 16 GB',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    fig.text(
        0.01, 0.01,
        'Source: Unsloth published table (unsloth.ai/docs/models/qwen4), 21 UD quants of Qwen4-35B-A3B vs BF16. The engram stays on CPU/RAM.',
        color=TEXT2, fontsize=7.8,
    )
    fig.tight_layout(rect=(0, 0.035, 1, 0.87))
    fig.savefig(os.path.join(IMG, 'quality-kld-vs-size.png'), dpi=150)
    plt.close(fig)


def plot_delta_to_og():
    rows = [r for r in _read_csv(UNSLOTH_CSV) if (r.get('acc_delta_vs_bf16') or '').strip()]
    rows.sort(key=lambda r: float(r['shard1_gb']))
    ista = _read_csv(ISTA_CSV)

    # Place smallest quant at bottom (y=0) and largest (UD-Q8_K_XL) at top (y=n-1)
    # so quants that exceed 16 GB sit literally above the limit line.
    n = len(rows)
    y = np.arange(n)
    quants = [r['quant'] for r in rows]
    ours_idx = next(i for i, r in enumerate(rows) if r['ours'] == '1')
    ours_y = y[ours_idx]
    fit_rows = [i for i, r in enumerate(rows) if float(r['shard1_gb']) <= FIT_GB_MAX]
    limit_y = max(fit_rows) + 0.5

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.2, 7.6),
        gridspec_kw={'width_ratios': [2.25, 1.0]},
    )

    # Subtle shade for rows above the 16 GB-fit limit + highlight our row.
    ax1.axhspan(limit_y, n - 0.15, color=GRID, alpha=0.35, zorder=0)
    ax1.axhline(limit_y, color=STOCK2, linewidth=1.1, linestyle=':', zorder=1)
    ax1.text(-10.0, limit_y + 0.18, 'above: does not fit 16 GB',
             color=TEXT2, fontsize=8.0, style='italic', va='bottom', ha='left')
    ax1.axhspan(ours_y - 0.45, ours_y + 0.45, color=OURS2, alpha=0.16, zorder=0)
    ax1.axvline(0.0, color=TEXT, linewidth=1.1, linestyle='--', zorder=1)
    ax1.text(0.15, n - 0.25, 'OG (0)', color=TEXT, fontsize=7.8, va='bottom', ha='left')

    for yi, r in zip(y, rows):
        is_ours = r['ours'] == '1'
        above_fit = float(r['shard1_gb']) > FIT_GB_MAX
        acc_d = float(r['acc_delta_vs_bf16'])
        bfcl_d = _opt_float(r['bfcl_delta_vs_q8kxl'])
        bfcl_lo = _opt_float(r['bfcl_ci_lo'])
        bfcl_hi = _opt_float(r['bfcl_ci_hi'])

        # Slight vertical separation when both series exist on the same row.
        ya = yi + (0.14 if bfcl_d is not None else 0.0)
        yb = yi - 0.14

        if is_ours:
            col_a, col_b = OURS, OURS
        elif above_fit:
            col_a, col_b = STOCK_LIGHT, STOCK_LIGHT_LINE
        else:
            col_a, col_b = STOCK2, STOCK

        ax1.scatter([acc_d], [ya], s=68 if is_ours else 38, marker='o',
                    color=col_a, edgecolor='white', linewidth=0.9, zorder=4)

        if bfcl_d is not None:
            ax1.plot([bfcl_lo, bfcl_hi], [yb, yb], color=col_b,
                     linewidth=2.0 if is_ours else 1.25, alpha=0.95, zorder=2)
            ax1.plot([bfcl_lo, bfcl_lo], [yb - 0.12, yb + 0.12], color=col_b, linewidth=1.1, zorder=2)
            ax1.plot([bfcl_hi, bfcl_hi], [yb - 0.12, yb + 0.12], color=col_b, linewidth=1.1, zorder=2)
            ax1.scatter([bfcl_d], [yb], s=58 if is_ours else 32, marker='D',
                        color='white', edgecolor=col_b, linewidth=1.6, zorder=3)

        if is_ours:
            ax1.text(bfcl_hi + 0.25, yi, f'acc {acc_d:+.1f} · BFCL {bfcl_d:+.1f}\n95 % CI [{bfcl_lo:+.1f}, {bfcl_hi:+.1f}]',
                     color=OURS, fontsize=7.5, fontweight='bold', va='center', ha='left')

    ax1.set_yticks(y)
    ax1.set_yticklabels(quants, fontsize=8.5)
    for tick, r in zip(ax1.get_yticklabels(), rows):
        if r['ours'] == '1':
            tick.set_fontweight('bold')
            tick.set_color(OURS)
        elif float(r['shard1_gb']) > FIT_GB_MAX:
            tick.set_color(STOCK)
    ax1.set_xlim(-10.2, 6.2)
    ax1.set_ylim(-0.7, n - 0.15)
    ax1.set_xlabel('points vs reference (0 = OG)')
    ax1.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax1.yaxis.grid(True, color='#f2f2f2', linewidth=0.5)
    ax1.set_axisbelow(True)
    ax1.set_title('Unsloth UD quants: accuracy vs BF16 & BFCL vs Q8_K_XL (95 % CI)', color=TEXT, fontsize=10, loc='left')

    ax1.legend(
        handles=[
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=STOCK2,
                       markeredgecolor='white', markersize=7, label='accuracy Δ vs BF16 (fits 16 GB)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=STOCK_LIGHT,
                       markeredgecolor='white', markersize=7, label='accuracy Δ vs BF16 (> 16 GB)'),
            plt.Line2D([0], [0], marker='D', color=STOCK, markerfacecolor='white',
                       markeredgecolor=STOCK, markeredgewidth=1.5, markersize=6, label='BFCL Δ vs Q8_K_XL (95 % CI)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=OURS,
                       markeredgecolor='white', markersize=8, label='UD-IQ2_XXS (our pick)'),
        ],
        loc='upper left', frameon=True, facecolor='white', edgecolor=GRID, fontsize=8.0,
    )

    # Right panel: third-party ISTA IQ2_S per-benchmark bars vs BF16.
    benches = [r['benchmark'] for r in ista]
    deltas = [float(r['delta_vs_bf16']) for r in ista]
    yb2 = np.arange(len(benches))[::-1]
    ax2.barh(yb2, deltas, height=0.55, color=BLUE, edgecolor='white', linewidth=1.2, zorder=3)
    ax2.axvline(0.0, color=TEXT, linewidth=1.1, linestyle='--', zorder=2)
    for yi, val in zip(yb2, deltas):
        ax2.text(val - 0.15, yi, f'{val:.2f}'.rstrip('0').rstrip('.') if abs(val * 10 % 1) < 1e-6 else f'{val:.2f}',
                 va='center', ha='right', color=TEXT, fontsize=8.5)
    ax2.set_yticks(yb2)
    ax2.set_yticklabels(benches, fontsize=9)
    ax2.set_xlim(-6.8, 0.45)
    ax2.set_ylim(-0.7, len(benches) - 0.2)
    ax2.set_xlabel('points vs BF16 (IQ2_S, third party)')
    ax2.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    ax2.set_title('a different 2-bit quant (third party)\nISTA IQ2_S vs BF16', color=TEXT, fontsize=10, loc='left')

    fig.suptitle(
        'Delta to the original model: UD-IQ2_XXS loses 1.8 accuracy points vs BF16; BFCL CI spans zero',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    fig.text(
        0.01, 0.012,
        'OG reference (Qwen4-35B-A3B BF16): DeepSWE 61.8 · TB4.1 21.2 · GPQA 86.9 · Unsloth acc. ref: 95.3 %   |   '
        'Sources: unsloth.ai/docs/models/qwen4 · huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF',
        color=TEXT2, fontsize=7.6,
    )
    fig.tight_layout(rect=(0, 0.035, 1, 0.94))
    fig.savefig(os.path.join(IMG, 'quality-delta-to-og.png'), dpi=150)
    plt.close(fig)


def plot_our_check():
    unsloth = {r['quant']: r for r in _read_csv(UNSLOTH_CSV)}
    k9 = _read_csv(K9_CSV)

    quants = [r['quant'] for r in k9]
    our_kld = np.array([float(r['kld_mean']) for r in k9])
    uns_kld = np.array([float(unsloth[q]['kld_vs_bf16']) for q in quants])
    is_ours = [r['ours'] == '1' for r in k9]

    x = np.arange(len(quants))
    w = 0.36

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(12.6, 4.6),
        gridspec_kw={'width_ratios': [2.0, 1.0]},
    )

    cols_our = [OURS if o else OURS2 for o in is_ours]
    b1 = ax1.bar(x - w / 2, our_kld, width=w, color=cols_our, edgecolor='white', linewidth=1.2, zorder=3)
    b2 = ax1.bar(x + w / 2, uns_kld, width=w, color=SKY, edgecolor='white', linewidth=1.2, zorder=3)

    for i, (ours_v, uns_v) in enumerate(zip(our_kld, uns_kld)):
        ax1.text(x[i] - w / 2, ours_v + 0.004, f'{ours_v:.3f}', ha='center', va='bottom',
                 fontsize=8.2, color=TEXT, fontweight='bold' if is_ours[i] else 'normal')
        ax1.text(x[i] + w / 2, uns_v + 0.004, f'{uns_v:.4f}', ha='center', va='bottom',
                 fontsize=7.9, color=TEXT)
        ratio = ours_v / uns_v
        top = max(ours_v, uns_v)
        ax1.text(x[i], top + 0.024, f'{ratio:.2f}×', ha='center', va='bottom',
                 fontsize=7.8, color=TEXT2)

    ax1.set_xticks(x)
    labels = [f"{q}\n(our pick)" if o else q for q, o in zip(quants, is_ours)]
    ax1.set_xticklabels(labels, fontsize=9)
    for tick, o in zip(ax1.get_xticklabels(), is_ours):
        if o:
            tick.set_fontweight('bold')
            tick.set_color(OURS)
    ax1.set_ylim(0, 0.305)
    ax1.set_ylabel('mean KLD (lower is better)')
    ax1.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax1.set_axisbelow(True)
    ax1.set_title('Our k9 run vs Unsloth table (not same reference/text)', color=TEXT, fontsize=10, loc='left')
    ax1.legend(
        handles=[
            Patch(facecolor=OURS, label='our k9 vs Q8_K_XL (UD-IQ2_XXS)'),
            Patch(facecolor=OURS2, label='our k9 vs Q8_K_XL (other quants)'),
            Patch(facecolor=SKY, label='Unsloth vs BF16'),
        ],
        loc='upper right', frameon=False, fontsize=8.2,
    )

    # Right strip: long-tail distribution of KLD for UD-IQ2_XXS from our k9 run.
    r0 = next(r for r in k9 if r['ours'] == '1')
    tail_labels = ['p99', 'mean', 'median']
    tail_vals = [float(r0['kld_p99']), float(r0['kld_mean']), float(r0['kld_median'])]
    yt = np.arange(len(tail_labels))
    tail_cols = [OURS2, OURS, OURS2]
    ax2.barh(yt, tail_vals, height=0.52, color=tail_cols, edgecolor='white', linewidth=1.2, zorder=3)
    for yi, v in zip(yt, tail_vals):
        ax2.text(v + 0.05, yi, f'{v:.2f}' if v >= 1.0 else f'{v:.3f}',
                 va='center', ha='left', fontsize=8.8, color=TEXT,
                 fontweight='bold' if yi == 1 else 'normal')
    ax2.set_yticks(yt)
    ax2.set_yticklabels(tail_labels, fontsize=9)
    ax2.set_xlim(0, 2.85)
    ax2.set_xlabel('KLD vs UD-Q8_K_XL (wikitext-2)')
    ax2.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax2.set_axisbelow(True)
    ax2.set_title('UD-IQ2_XXS long tail (k9 run)', color=TEXT, fontsize=10, loc='left')
    p99_ratio = float(r0['kld_p99']) / float(r0['kld_median'])
    ax2.text(1.05, 1.50, f'p99 is {p99_ratio:.0f}× median\n(top-1 same: {float(r0["same_top_pct"]):.1f} %)',
             color=TEXT2, fontsize=8.3, va='center', ha='left')

    fig.suptitle(
        'Our check agrees with Unsloth: same ranking, 1.25–1.30× higher across all 4 quants',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    fig.text(
        0.01, 0.012,
        'Sources: our k9 run (results/quality/k9_kld.csv: llama-perplexity vs UD-Q8_K_XL, wikitext-2, 80 × 512) · '
        'Unsloth (unsloth.ai/docs/models/qwen4, vs BF16). Different text sets: do not compare absolute diffs.',
        color=TEXT2, fontsize=7.6,
    )
    fig.tight_layout(rect=(0, 0.04, 1, 0.92))
    fig.savefig(os.path.join(IMG, 'quality-our-check.png'), dpi=150)
    plt.close(fig)


def plot_same_output(sha_csv=SHA_CSV, kld_csv=None):
    """Draw chart 4: left tile matrix of greedy output SHA prefixes across ladder rows.

    kld_csv is optional so a later job can add the right-hand log-scale KLD bars panel.
    """
    raw = _read_csv(sha_csv)
    # Prefer the complete 2026-12-17 run, and verify any 2026-12-13 rows match.
    by_key = {}
    dates_checked = set()
    for r in raw:
        if r['run'] in ('2026-12-13', '2026-12-17'):
            dates_checked.add(r['run'])
            key = (r['cell'], r['load'])
            if key in by_key and by_key[key] != r['sha']:
                raise ValueError(f"SHA mismatch for {key}: {by_key[key]} vs {r['sha']}")
            by_key[key] = r['sha']

    cells = [c for c, _ in CELL_LABELS]
    prompts = [p for p, _ in PROMPT_LABELS]

    # Map each cell's 4-tuple of SHAs to a color group (palette hues only, no extra orange/red).
    group_palette = {
        'S': (STOCK, 'white', 'stock KV f16 (no draft)'),
        'KN': (SKY, TEXT, 'KV q5_0, no draft (K = N)'),
        'DBPQ': (BLUE, 'white', 'KV q5_0 + DFlash2 draft (D = B = P = Q)'),
    }
    sha_tuples = {c: tuple(by_key[(c, p)] for p in prompts) for c in cells}
    color_for_tuple = {
        sha_tuples['S']: 'S',
        sha_tuples['K']: 'KN',
        sha_tuples['D']: 'DBPQ',
    }
    # Fall back safely if future data adds another unique SHA tuple.
    extra_colors = [STOCK2, TEXT2]
    extra_i = 0

    if kld_csv and os.path.exists(kld_csv):
        fig, (ax, ax_kld) = plt.subplots(1, 2, figsize=(13.2, 4.6), gridspec_kw={'width_ratios': [1.45, 1.0]})
    else:
        fig, ax = plt.subplots(1, 1, figsize=(9.2, 4.5))
        ax_kld = None

    nrows = len(cells)
    ncols = len(prompts)
    for r_i, c in enumerate(cells):
        y = nrows - 1 - r_i
        tup = sha_tuples[c]
        if tup not in color_for_tuple:
            key = f'other_{extra_i}'
            group_palette[key] = (extra_colors[extra_i % len(extra_colors)], 'white', f'group {c}')
            color_for_tuple[tup] = key
            extra_i += 1
        face, fg, _ = group_palette[color_for_tuple[tup]]
        for c_i, p in enumerate(prompts):
            sha = by_key[(c, p)]
            rect = Rectangle((c_i, y), 1.0, 1.0, facecolor=face, edgecolor='white', linewidth=2.5)
            ax.add_patch(rect)
            ax.text(c_i + 0.5, y + 0.5, sha, ha='center', va='center',
                    family='monospace', fontsize=9.2, color=fg,
                    fontweight='bold' if c == 'P' else 'normal')

    # Thin outer border on live row P to highlight it without breaking group color.
    p_y = nrows - 1 - cells.index('P')
    ax.add_patch(Rectangle((0.0, p_y), ncols, 1.0,
                           facecolor='none', edgecolor=OURS, linewidth=2.2, zorder=5, clip_on=False))

    ax.set_xlim(0, ncols)
    ax.set_ylim(0, nrows)
    ax.set_xticks(np.arange(ncols) + 0.5)
    ax.set_xticklabels([lab for _, lab in PROMPT_LABELS], fontsize=8.8, color=TEXT)
    ax.xaxis.tick_top()
    ax.set_yticks(np.arange(nrows) + 0.5)
    ax.set_yticklabels([lab for _, lab in CELL_LABELS][::-1], fontsize=9)
    for tick, (c, _) in zip(ax.get_yticklabels(), CELL_LABELS[::-1]):
        if c == 'P':
            tick.set_fontweight('bold')
            tick.set_color(OURS)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0)

    legend_handles = [Patch(facecolor=col, edgecolor='white', label=lbl)
                      for col, _, lbl in group_palette.values()]
    fig.legend(handles=legend_handles, loc='upper left', bbox_to_anchor=(0.01, 0.90),
               frameon=False, ncol=3, fontsize=8.5)

    if ax_kld is not None:
        kld_rows = _read_csv(kld_csv)
        case_meta = {
            'ours_vs_stock': ('our build vs stock\nb13023', OURS, '0 (same top-1 100 %)'),
            'kv_f16_vs_q5_0': ('KV f16 vs q5_0\n(stock)', STOCK2, None),
            'ub1_vs_ub512': ('-ub 1 vs -ub 512\n(stock)', STOCK2, None),
            'quant_iq2xxs_vs_bf16': ('UD-IQ2_XXS vs BF16\n(the quant itself, for scale)', STOCK, None),
        }
        floor = 1e-3
        yk = np.arange(len(kld_rows))[::-1]
        labs, cols, annots = [], [], []
        bar_vals = []
        for r in kld_rows:
            case = r['case']
            val = float(r['kld_mean'])
            top_pct = float(r['same_top_pct'])
            lab, col, custom_txt = case_meta.get(case, (case, STOCK, None))
            labs.append(lab)
            cols.append(col)
            bar_vals.append(val)
            annots.append(custom_txt if custom_txt is not None else f'{val:.4f} ({top_pct:.1f} %)')

        for yi, val, col, txt in zip(yk, bar_vals, cols, annots):
            if val <= 0.0:
                ax_kld.scatter([floor], [yi], s=78, marker='o', color=col,
                               edgecolor='white', linewidth=1.1, zorder=4, clip_on=False)
                ax_kld.text(floor * 1.28, yi, txt, va='center', ha='left',
                            fontsize=8.2, color=col, fontweight='bold')
            else:
                ax_kld.barh([yi], [val], height=0.55, color=col, edgecolor='white', linewidth=1.2, zorder=3)
                ax_kld.text(val * 1.18, yi, txt, va='center', ha='left',
                            fontsize=8.0, color=TEXT)

        ax_kld.set_xscale('log')
        ax_kld.set_xlim(floor, 2.2)
        ax_kld.xaxis.set_major_locator(FixedLocator([0.001, 0.01, 0.1]))
        ax_kld.xaxis.set_major_formatter(FixedFormatter(['0.001', '0.01', '0.10']))
        ax_kld.xaxis.set_minor_formatter(FixedFormatter([]))
        ax_kld.set_yticks(yk)
        ax_kld.set_yticklabels(labs, fontsize=8.3)
        for tick, r in zip(ax_kld.get_yticklabels(), kld_rows):
            if r['case'] == 'ours_vs_stock':
                tick.set_fontweight('bold')
                tick.set_color(OURS)
        ax_kld.set_xlabel('mean KLD vs stock b13023 (log scale, lower is better)')
        ax_kld.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax_kld.set_axisbelow(True)
        ax_kld.set_title('Mean KLD vs stock b13023 (log scale)', color=TEXT, fontsize=10, loc='left')

    fig.suptitle(
        'Our build changes speed, not answers: K = N, D = B = P = Q, KLD 0 vs stock',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    dates_str = ' and '.join(sorted(dates_checked))
    src_note = (
        f'Sources: output_sha.csv (512-tok greedy SHA, temp 0; repeats match on {dates_str}; same colour = identical output)'
    )
    if ax_kld is not None:
        src_note += ' · kld_vs_stock.csv (ours -0.000011, rounding; at floor).'
    else:
        src_note += '.'
    fig.text(0.01, 0.015, src_note, color=TEXT2, fontsize=7.6)
    fig.tight_layout(rect=(0, 0.04, 1, 0.85))
    fig.savefig(os.path.join(IMG, 'quality-same-output.png'), dpi=150)
    plt.close(fig)


def plot_static_vs_ud():
    """Compare static (no imatrix) vs Unsloth UD (imatrix) quants from our Colab run."""
    rows = _read_csv(K9_STATIC_CSV)
    ud = sorted([r for r in rows if r['kind'] == 'ud'], key=lambda r: float(r['file_gb']))
    st = sorted([r for r in rows if r['kind'] == 'static'], key=lambda r: float(r['file_gb']))

    ud_gb = np.array([float(r['file_gb']) for r in ud])
    ud_kld = np.array([float(r['kld_mean']) for r in ud])
    ud_top = np.array([float(r['same_top_pct']) for r in ud])

    st_gb = np.array([float(r['file_gb']) for r in st])
    st_kld = np.array([float(r['kld_mean']) for r in st])
    st_top = np.array([float(r['same_top_pct']) for r in st])

    pick = next(r for r in ud if r['quant'] == 'UD-IQ2_XXS')
    pick_gb = float(pick['file_gb'])
    pick_kld = float(pick['kld_mean'])
    pick_top = float(pick['same_top_pct'])

    # Label offsets (dx, dy, ha, va) tuned per panel to avoid collisions.
    kld_offsets = {
        'Q2_K': (0.45, 0.25, 'left', 'bottom'),
        'Q3_K_M': (0.45, 0.12, 'left', 'bottom'),
        'Q4_K_M': (0.0, 0.032, 'center', 'bottom'),
        'UD-IQ2_XXS': (0.45, 0.075, 'left', 'bottom'),
        'UD-Q2_K_XL': (0.15, 0.028, 'left', 'bottom'),
        'UD-Q3_K_XL': (0.40, -0.012, 'left', 'top'),
    }
    top_offsets = {
        'Q2_K': (0.55, -0.6, 'left', 'top'),
        'Q3_K_M': (0.55, -0.8, 'left', 'top'),
        'Q4_K_M': (0.0, -4.5, 'center', 'top'),
        'UD-IQ2_XXS': (0.35, -5.0, 'left', 'top'),
        'UD-Q2_K_XL': (0.0, 2.2, 'center', 'bottom'),
        'UD-Q3_K_XL': (0.45, 1.4, 'left', 'bottom'),
    }

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.9), sharex=True)

    for ax in (ax1, ax2):
        ax.set_xlim(20.4, 35.6)
        ax.grid(True, which='major', color=GRID, linewidth=0.8, zorder=0)
        ax.set_axisbelow(True)
        ax.set_xlabel('file size (GB)')

    # Left panel: mean KLD vs UD-Q8_K_XL (log scale, lower is better).
    ax1.plot(ud_gb, ud_kld, color=STOCK, linestyle='-', linewidth=1.6, zorder=2)
    ax1.scatter(ud_gb, ud_kld, s=46, marker='o', color=STOCK, edgecolor='white', linewidth=0.8, zorder=3)
    ax1.plot(st_gb, st_kld, color=STOCK, linestyle='--', linewidth=1.6, zorder=2)
    ax1.scatter(st_gb, st_kld, s=48, marker='s', facecolor='white', edgecolor=STOCK, linewidth=1.6, zorder=3)
    ax1.scatter([pick_gb], [pick_kld], s=110, marker='o', color=OURS, edgecolor='white', linewidth=1.3, zorder=5)

    ax1.set_yscale('log')
    ax1.set_ylim(0.04, 3.6)
    ax1.yaxis.set_major_locator(FixedLocator([0.05, 0.1, 0.2, 0.5, 1.0, 2.0]))
    ax1.yaxis.set_major_formatter(FixedFormatter(['0.05', '0.10', '0.20', '0.50', '1.00', '2.00']))
    ax1.yaxis.set_minor_formatter(FixedFormatter([]))
    ax1.set_ylabel('mean KLD vs UD-Q8_K_XL (log scale, lower is better)')
    ax1.set_title('Mean KLD vs UD-Q8_K_XL (log scale)', color=TEXT, fontsize=10, loc='left')

    for r in rows:
        name = r['quant']
        xg, yk = float(r['file_gb']), float(r['kld_mean'])
        dx, dy, ha, va = kld_offsets[name]
        if name == 'UD-IQ2_XXS':
            txt = f'{name}\nour pick ({yk:.3f})'
            col, fw = OURS, 'bold'
        else:
            txt = f'{name} ({yk:.3f})' if yk < 1.0 else f'{name} ({yk:.2f})'
            col, fw = TEXT2, 'normal'
        ax1.annotate(
            txt, xy=(xg, yk), xytext=(xg + dx, yk + dy),
            color=col, fontsize=8.0 if name != 'UD-IQ2_XXS' else 8.3,
            fontweight=fw, ha=ha, va=va,
            arrowprops=dict(arrowstyle='-', color=OURS if name == 'UD-IQ2_XXS' else GRID, lw=0.9),
        )

    ax1.annotate(
        'Q8_0 engram instead of IQ4_NL:\nKLD 0.2412 vs 0.2420 in one\npaired local run = no gain',
        xy=(pick_gb, pick_kld), xytext=(20.7, 0.045),
        color=TEXT2, fontsize=7.6, ha='left', va='bottom',
        bbox=dict(boxstyle='round,pad=0.3', facecolor='white', edgecolor=GRID, linewidth=0.9),
        arrowprops=dict(arrowstyle='-', color=STOCK, lw=0.8, linestyle=':'),
    )

    # Right panel: top-1 agreement % vs UD-Q8_K_XL (higher is better).
    ax2.plot(ud_gb, ud_top, color=STOCK, linestyle='-', linewidth=1.6, zorder=2)
    ax2.scatter(ud_gb, ud_top, s=46, marker='o', color=STOCK, edgecolor='white', linewidth=0.8, zorder=3)
    ax2.plot(st_gb, st_top, color=STOCK, linestyle='--', linewidth=1.6, zorder=2)
    ax2.scatter(st_gb, st_top, s=48, marker='s', facecolor='white', edgecolor=STOCK, linewidth=1.6, zorder=3)
    ax2.scatter([pick_gb], [pick_top], s=110, marker='o', color=OURS, edgecolor='white', linewidth=1.3, zorder=5)

    ax2.set_ylim(42.0, 96.0)
    ax2.set_ylabel('top-1 agreement vs UD-Q8_K_XL (%)')
    ax2.set_title('Top-1 token agreement vs UD-Q8_K_XL', color=TEXT, fontsize=10, loc='left')

    for r in rows:
        name = r['quant']
        xg, yt = float(r['file_gb']), float(r['same_top_pct'])
        dx, dy, ha, va = top_offsets[name]
        if name == 'UD-IQ2_XXS':
            txt = f'{name}\nour pick ({yt:.1f} %)'
            col, fw = OURS, 'bold'
        else:
            txt = f'{name} ({yt:.1f} %)'
            col, fw = TEXT2, 'normal'
        ax2.annotate(
            txt, xy=(xg, yt), xytext=(xg + dx, yt + dy),
            color=col, fontsize=8.0 if name != 'UD-IQ2_XXS' else 8.3,
            fontweight=fw, ha=ha, va=va,
            arrowprops=dict(arrowstyle='-', color=OURS if name == 'UD-IQ2_XXS' else GRID, lw=0.9),
        )

    fig.legend(
        handles=[
            plt.Line2D([0], [0], marker='o', linestyle='-', color=STOCK, markerfacecolor=STOCK,
                       markeredgecolor='white', markersize=6.5, linewidth=1.6, label='Unsloth UD (imatrix)'),
            plt.Line2D([0], [0], marker='s', linestyle='--', color=STOCK, markerfacecolor='white',
                       markeredgecolor=STOCK, markeredgewidth=1.5, markersize=6.5, linewidth=1.6,
                       label='static, no imatrix (llama-quantize default recipe)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=OURS,
                       markeredgecolor='white', markersize=9, label='UD-IQ2_XXS (our pick)'),
        ],
        loc='upper left', bbox_to_anchor=(0.01, 0.92), frameon=False, ncol=3, fontsize=8.8,
    )
    fig.suptitle(
        'Static quants lose far more: Q3_K_M KLD 1.18 vs UD-Q3_K_XL 0.073',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    fig.text(
        0.01, 0.01,
        'Source: results/quality/k9_static_kld.csv (Colab k9st-202612201435; KLD vs UD-Q8_K_XL, wikitext-2, 80 × 512). '
        'Static = requantized from UD-Q8_K_XL, no imatrix.',
        color=TEXT2, fontsize=7.6,
    )
    fig.tight_layout(rect=(0, 0.035, 1, 0.87))
    fig.savefig(os.path.join(IMG, 'quality-static-vs-ud.png'), dpi=150)
    plt.close(fig)


def plot_speed_vs_quality():
    """Draw chart 5: llama-bench tg128 vs KLD (left) and task_run tasks/h vs pass % (right)."""
    unsloth = {r['quant']: r for r in _read_csv(UNSLOTH_CSV)}
    lb_raw = _read_csv(LB_QUANT_CSV)
    task_raw = _read_csv(TASK_RUN_CSV)

    # tg128 row per quant from llama_bench_by_quant.csv. A quant in the task run
    # uses the ncmoe of the live settings (16 GB, 4 x 98K KV + DFlash2); the
    # others use their best row (short llama-bench context).
    live_ncmoe = {r['quant']: int(r['ncmoe']) for r in task_raw}
    best_lb = {}
    for r in lb_raw:
        q = r['quant']
        tg = float(r['tg128'])
        if q in live_ncmoe and int(r['ncmoe']) != live_ncmoe[q]:
            continue
        if q not in best_lb or tg > best_lb[q]['tg128']:
            best_lb[q] = {
                'quant': q,
                'ncmoe': int(r['ncmoe']),
                'pp512': float(r['pp512']),
                'tg128': tg,
                'kld': float(unsloth[q]['kld_vs_bf16']),
            }
    lb_pts = list(best_lb.values())

    # Pareto front: faster (higher tg128) and lower KLD.
    pareto = []
    min_kld = float('inf')
    for p in sorted(lb_pts, key=lambda d: d['tg128'], reverse=True):
        if p['kld'] < min_kld:
            pareto.append(p)
            min_kld = p['kld']

    # Group task_run rows by quant.
    task_by_q = {}
    for r in task_raw:
        q = r['quant']
        task_by_q.setdefault(q, []).append({
            'pass': int(r['pass']),
            'ncmoe': int(r['ncmoe']),
            'tph': float(r['c1_tasks_per_h']),
            'pct': int(r['c1_pass']) / int(r['n']) * 100.0,
        })

    def _mean(q, key):
        rows = task_by_q[q]
        return sum(d[key] for d in rows) / len(rows)

    q2_tph, q4_tph = _mean('UD-IQ2_XXS', 'tph'), _mean('UD-Q4_K_XL', 'tph')
    q2_pct, q4_pct = _mean('UD-IQ2_XXS', 'pct'), _mean('UD-Q4_K_XL', 'pct')
    tph_ratio = q2_tph / q4_tph

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.1))

    # Left panel: llama-bench tg128 vs Unsloth KLD (log, inverted so better is up).
    ax1.plot([p['tg128'] for p in pareto], [p['kld'] for p in pareto],
             color=STOCK, linestyle='--', linewidth=1.1, zorder=1)

    left_offsets = {
        'UD-IQ1_M': (0, -11, 'center', 'top', False),
        'UD-IQ2_XXS': (-24, -22, 'right', 'top', True),
        'UD-IQ2_XS': (18, 22, 'left', 'bottom', True),
        'UD-IQ2_S': (4, 14, 'center', 'bottom', True),
        'UD-IQ3_XXS': (10, 8, 'left', 'bottom', False),
        'UD-Q3_K_XL': (-6, -12, 'right', 'top', False),
        'UD-Q4_K_XL': (10, 0, 'left', 'center', False),
    }

    for p in lb_pts:
        q = p['quant']
        is_ours = q == 'UD-IQ2_XXS'
        on_gpu = p['ncmoe'] == 0
        col = OURS if is_ours else STOCK2
        fc = col if on_gpu else 'white'
        ec = 'white' if (on_gpu and not is_ours) else col
        sz = 135 if is_ours else 62
        ax1.scatter([p['tg128']], [p['kld']], s=sz, marker='o',
                    facecolor=fc, edgecolor=ec, linewidth=1.6 if not on_gpu else 1.1,
                    zorder=5 if is_ours else 3)
        dx, dy, ha, va, arrow = left_offsets[q]
        label = q if on_gpu else f"{q}\nncmoe {p['ncmoe']}"
        if is_ours:
            label = f"{q}\n(our pick)"
        arrow_kw = dict(arrowstyle='-', color=OURS if is_ours else STOCK, lw=0.9) if arrow else None
        ax1.annotate(
            label, xy=(p['tg128'], p['kld']), xytext=(dx, dy),
            textcoords='offset points', ha=ha, va=va,
            fontsize=8.3 if is_ours else 7.8,
            fontweight='bold' if is_ours else 'normal',
            color=OURS if is_ours else TEXT2,
            arrowprops=arrow_kw,
        )

    ax1.set_yscale('log')
    ax1.set_ylim(0.38, 0.025)  # inverted: lower KLD (better) is up
    ax1.yaxis.set_major_locator(FixedLocator([0.03, 0.05, 0.1, 0.2, 0.3]))
    ax1.yaxis.set_major_formatter(FixedFormatter(['0.03', '0.05', '0.10', '0.20', '0.30']))
    ax1.yaxis.set_minor_formatter(FixedFormatter([]))
    ax1.set_xlim(32, 160)
    ax1.set_xlabel('llama-bench tg128 (tok/s, higher is better)')
    ax1.set_ylabel('Unsloth KLD vs BF16 (log scale, better is up)')
    ax1.grid(True, which='major', color=GRID, linewidth=0.8, zorder=0)
    ax1.set_axisbelow(True)
    ax1.set_title('Decode speed vs KLD (ncmoe of the live settings)', color=TEXT, fontsize=10, loc='left')

    # Right panel: live agent tasks/h vs pass % (pass 1 & pass 2 joined, mean main marker).
    right_offsets = {
        'UD-IQ2_XXS': (-12, 0, 'right', 'center'),
        'UD-IQ2_S': (14, -10, 'left', 'top'),
        'UD-IQ3_XXS': (10, 8, 'left', 'bottom'),
        'UD-Q4_K_XL': (-2, -14, 'left', 'top'),
    }

    for q, rows in task_by_q.items():
        rows = sorted(rows, key=lambda d: d['pass'])
        is_ours = q == 'UD-IQ2_XXS'
        ncmoe = rows[0]['ncmoe']
        on_gpu = ncmoe == 0
        col = OURS if is_ours else STOCK2
        xs = [d['tph'] for d in rows]
        ys = [d['pct'] for d in rows]
        xm, ym = float(np.mean(xs)), float(np.mean(ys))

        ax2.plot(xs, ys, color=col, linewidth=1.2, alpha=0.65, zorder=2)
        ax2.scatter(xs, ys, s=22, marker='o',
                    facecolor=col if on_gpu else 'white',
                    edgecolor=col, linewidth=1.1, alpha=0.75, zorder=3)
        ax2.scatter([xm], [ym], s=135 if is_ours else 66, marker='o',
                    facecolor=col if on_gpu else 'white',
                    edgecolor='white' if (on_gpu and is_ours) else col,
                    linewidth=1.2 if is_ours else 1.7, zorder=5 if is_ours else 4)

        dx, dy, ha, va = right_offsets[q]
        if is_ours:
            label = f"{q}\n(our pick, {ym:.1f} %)"
        else:
            label = f"{q}\nncmoe {ncmoe} ({ym:.1f} %)"
        ax2.annotate(
            label, xy=(xm, ym), xytext=(dx, dy),
            textcoords='offset points', ha=ha, va=va,
            fontsize=8.3 if is_ours else 7.8,
            fontweight='bold' if is_ours else 'normal',
            color=OURS if is_ours else TEXT2,
        )

    ax2.set_xlim(15, 325)
    ax2.set_ylim(58, 92)
    ax2.set_xlabel('c1 tasks per hour (higher is better)')
    ax2.set_ylabel('c1 pass rate (%, of 36 tasks)')
    ax2.grid(True, which='major', color=GRID, linewidth=0.8, zorder=0)
    ax2.set_axisbelow(True)
    ax2.set_title('Real task throughput vs pass rate (c1, 2 passes)', color=TEXT, fontsize=10, loc='left')

    fig.legend(
        handles=[
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=OURS,
                       markeredgecolor='white', markersize=9, label='UD-IQ2_XXS (our pick, ncmoe 0)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor=STOCK2,
                       markeredgecolor='white', markersize=7, label='other quant, ncmoe 0 (all on GPU)'),
            plt.Line2D([0], [0], marker='o', linestyle='None', markerfacecolor='white',
                       markeredgecolor=STOCK2, markeredgewidth=1.6, markersize=7,
                       label='experts on CPU (ncmoe > 0)'),
            plt.Line2D([0], [0], linestyle='--', color=STOCK, linewidth=1.2,
                       label='Pareto front (left)'),
            plt.Line2D([0], [0], marker='o', linestyle='-', color=STOCK, markerfacecolor='white',
                       markeredgecolor=STOCK, markersize=4.5, linewidth=1.0,
                       label='pass 1 & pass 2 → mean (right)'),
        ],
        loc='upper left', bbox_to_anchor=(0.01, 0.92), frameon=False, ncol=3, fontsize=8.3,
    )
    fig.suptitle(
        f'UD-IQ2_XXS runs {tph_ratio:.1f}× more tasks/h than UD-Q4_K_XL '
        f'({q2_tph:.0f} vs {q4_tph:.0f}) with similar pass rate ({q2_pct:.1f} % vs {q4_pct:.1f} %)',
        x=0.01, ha='left', color=TEXT, fontsize=11,
    )
    fig.text(
        0.01, 0.01,
        '36 private agent tasks, live lq settings, 2 passes; prompts not published. Left: task-run quants at their live ncmoe, others at their best llama-bench row. '
        'Sources: llama_bench_by_quant.csv, unsloth_quants.csv, task_run.csv.',
        color=TEXT2, fontsize=7.6,
    )
    fig.tight_layout(rect=(0, 0.035, 1, 0.84))
    fig.savefig(os.path.join(IMG, 'quality-speed-vs-quality.png'), dpi=150)
    plt.close(fig)


def main():
    plot_kld_vs_size()
    plot_delta_to_og()
    plot_our_check()
    plot_same_output(kld_csv=KLD_STOCK_CSV)
    plot_static_vs_ud()
    plot_speed_vs_quality()
    print('wrote quality charts to', IMG)


if __name__ == '__main__':
    main()
