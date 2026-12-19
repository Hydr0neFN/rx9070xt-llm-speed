**English** · [繁體中文](README.zh-TW.md)

# rx9070xt-llm-speed

llama.cpp speed on one AMD Radeon RX 9070 XT (16 GB), Windows 11, Vulkan.
Each step starts from the stock release and adds one change.
Patches, raw data, the benchmark script and the chart script are in this repository.

**Result (Qwen4-35B-A3B IQ2_XXS, 512 generated tokens, temperature 0):**

- 1 request: stock 130 tok/s, our live setting (row P) 205 tok/s (+58 %).
- 4 parallel requests: stock 288 tok/s, live setting 277 tok/s (-4 %).
  At 4 requests the live setting does not draft, so it can at best equal stock. The loaded draft model still costs 1 % to 4 % (row P against row N).
  The draft model alone costs 28 % at 4 requests. Our per-lane draft switch removes most of that cost.
- A longer draft (4 tokens) with drafting at all 4 requests (row Q) is slower than the live setting on all 8 loads.
  A test with our coding-agent jobs agrees: row Q is 4 % slower at 1 job, 7 % slower at 2 jobs and 2 % faster at 4 jobs.
- A sweep of 8 more draft settings (draft length 2 to 5, drafting at up to 2, 3 or 4 busy slots, `--spec-draft-p-min`) found none faster than the live setting. See [Draft setting sweep](#draft-setting-sweep-2026-12-17).

![Speed ladder: stock llama.cpp to our build](docs/img/speed-ladder.png)

## At a glance

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB (RDNA4), Windows 11, Vulkan |
| Stock | llama.cpp release b13023 (commit `7258196bf`), official Windows Vulkan build |
| Ours | the same commit + [patches](patches/README.md) 0003-0006, built with MSVC |
| Model | Qwen4-35B-A3B IQ2_XXS; draft model DFlash2 for Qwen4 (`--spec-draft-n-max 3`; row Q: 4) |
| Method | `llama-server`, `-np 4`, context 98304. 8 loads, 2 passes in opposite order, 2 repeats each: n = 4 per value. Median of the summed tok/s of all requests. |
| Data | [results/2026-12-17](results/2026-12-17) (raw JSONL, server arguments, llama-bench output) |
| Quality | UD-IQ2_XXS mean KLD 0.1935 vs BF16, top-1 agreement 84.0 %, accuracy 93.6 % vs 95.3 % for BF16 ([Unsloth](https://unsloth.ai/docs/models/qwen4)); our build gives the same greedy output as stock (same settings) on 4/4 prompts. |

## Results on this PC (Windows)

Generated tok/s, all requests together, median of 4 runs.

| Step | 1 req. code | 1 req. prose A | 1 req. prose B | 2 req. mixed | 4 req. code | 4 req. mixed |
|---|---|---|---|---|---|---|
| S: stock b13023, KV f16 | 129.9 | 130.7 | 129.5 | 91.6 [1] | 288.0 | 282.9 |
| K: + KV q5_0, embed table on CPU, unified KV | 128.6 | 129.8 | 128.8 | 203.3 | 286.7 | 280.5 |
| D: K + DFlash2 draft model | 172.8 | 126.8 | 106.1 | 166.9 | 206.2 | 167.3 |
| N: our build, no draft model | 128.8 | 129.7 | 129.2 | 203.4 | 285.8 | 279.8 |
| B: our build (patches 0003-0005) + `--spec-busy-max 2` | 203.3 | 156.8 | 121.3 | 202.4 | 266.6 | 263.9 |
| Q: our build (patches 0003-0006) + `--spec-draft-n-max 4 --spec-busy-max 4` | 199.1 | 137.4 | 102.4 | 170.1 | 270.9 | 183.2 |
| **P (live setting)**: our build (patches 0003-0006) + `--spec-busy-max 2` | **205.3** | **156.0** | **120.7** | **200.9** | **277.4** | **278.1** |

[1] Stock with KV f16 gave 90.6 to 92.7 tok/s in all 4 runs at 2 requests. Row K (unified KV) gives 203. Not investigated.

What each change does:

- **KV q5_0 + embed table on CPU** frees VRAM. Speed stays the same. With 16 GB this lets the draft model and 4 slots of 98304 context fit.
- **DFlash2 draft model** (stock) gives +33 % for 1 code request. It costs 28 % to 41 % with 4 requests, because drafting uses GPU time that the other requests need.
- **Patch 0004** (upstream PR 33695) gives the draft model the features it expects. With it, draft acceptance on code goes from 0.63 (stock) to 0.84.
- **Patch 0005, `--spec-busy-max 2`** stops drafting when more than 2 slots are busy.
- **Patch 0006, per-lane draft switch** lets a slot that does not draft also skip the draft feature capture. This gives back 11 to 14 tok/s at 4 requests.
- Prose has low draft acceptance (0.29 for prose B). There, drafting is 7 % slower than no draft.
- **Draft length 4 and drafting at all 4 slots (row Q)** is 2 % to 34 % slower than row P. Acceptance per draft token drops (code: 0.84 to 0.78; prose B: 0.29 to 0.23). At 3 and 4 requests the extra draft work takes GPU time from the other requests.

Our build without a draft model (N) has the same speed as stock (K). So the gain comes from the patches, not from the compiler.

### Draft setting sweep (2026-12-17)

Same loads, median of 4 runs, our build (patches 0003-0006). n = `--spec-draft-n-max`, b = `--spec-busy-max`, p = `--spec-draft-p-min` (default 0).
Raw data: [results/2026-12-17-sweep](results/2026-12-17-sweep).

| Setting | 1 req. code | 1 req. prose A | 1 req. prose B | 2 req. mixed | 3 req. mixed | 4 req. code | 4 req. mixed |
|---|---|---|---|---|---|---|---|
| A: n2 b4 | 179.1 | 154.6 | 126.3 | 199.4 | 191.2 | 238.7 | 192.2 |
| E: n4 b2 | 199.3 | 137.6 | 101.9 | 170.7 | 246.5 | 276.0 | 272.6 |
| F: n3 b3 | 208.0 | 157.6 | 121.9 | 211.2 | 206.6 | 278.9 | 275.6 |
| G: n3 b4 p0.5 | 191.2 | 120.3 | 94.1 | 155.3 | 165.3 | 204.7 | 154.2 |
| H: n3 b2 p0.5 | 192.2 | 121.3 | 94.9 | 155.8 | 247.8 | 279.2 | 280.3 |
| I: n5 b2 | 199.8 | 127.7 | 93.2 | 169.6 | 248.1 | 280.5 | 277.2 |
| J: n2 b2 | 180.7 | 154.7 | 126.2 | 200.1 | 248.5 | 281.6 | 279.9 |
| R: n3 b4 [3] | 206.7 | 156.5 | 120.8 | 197.6 | 203.7 | 261.9 | 196.8 |
| **P (live setting)**: n3 b2 | **208.1** | **157.6** | **120.9** | **197.6** | **244.4** | **278.5** | **272.3** |

[3] Row R is from a separate run. Row P in that run: 205.9, 156.2, 120.7, 198.7, 241.5, 272.2, 273.0.

- No setting is faster than the live setting at all loads.
- At 3 and 4 requests, rows E, H, I, J and P are within 3 % of each other. This is in the run-to-run noise.
- Rows that draft with 3 or 4 busy slots (F, R, A, G) are 15 % to 43 % slower at those loads.
- Row F (b3) is 7 % faster at 2 mixed requests (211.2 against 197.6). The cause is not investigated.
- Draft length 2 (A, J) is 13 % to 14 % slower for 1 code request. Draft length 4 or 5 (E, I) is 4 % slower for code and 12 % to 23 % slower for prose.
- `--spec-draft-p-min 0.5` (G, H) is 8 % slower for code and 21 % to 23 % slower for prose. The default 0 is the best value.

### llama-bench, same model

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| stock b13023 | f16 | 2189.1 [2] | 3560.2 | 136.5 |
| stock b13023 | q5_0 | 3708.5 | 3645.5 | 143.4 |
| ours | f16 | 3772.3 | 3864.2 | 146.7 |
| ours | q5_0 | 3714.1 | 3650.9 | 144.7 |

`-fa 1 -ngl 99 -r 5`. [2] Low in every run so far (also 2199.7 and 2161.1 on 2026-12-13). Not investigated.

## Quality: what the 2-bit quant costs

Sources: [Unsloth Qwen4 table](https://unsloth.ai/docs/models/qwen4) ([unsloth_quants.csv](results/quality/unsloth_quants.csv)), third-party [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) ([ista_iq2s_delta.csv](results/quality/ista_iq2s_delta.csv)), our `k9` `llama-perplexity` run ([k9_kld.csv](results/quality/k9_kld.csv): vs `UD-Q8_K_XL`, wikitext-2, 80 × 512), and the ladder SHA outputs ([output_sha.csv](results/quality/output_sha.csv), 512-token greedy output on 2026-12-13 and 2026-12-17).

![Mean KLD and top-1 agreement against shard-1 size](docs/img/quality-kld-vs-size.png)

On a 16 GB GPU, 4 × 98K KV slots and DFlash2 leave room for `UD-IQ2_XXS` (11.9 GB shard 1; the engram table stays on CPU/RAM). In Unsloth's table of 21 UD quants against BF16, `UD-IQ2_XXS` has mean KLD 0.1935 and top-1 agreement 84.0 % (`UD-Q8_K_XL`: 0.0171 and 95.5 %).

![Delta to original BF16 model and third-party ISTA IQ2_S bars](docs/img/quality-delta-to-og.png)

`UD-IQ2_XXS` scores 93.6 % accuracy against 95.3 % for BF16 (-1.8 points). Its BFCL delta against `UD-Q8_K_XL` is -1.0 points with a 95 % CI from -4.0 to +2.0. The right panel shows a different third-party 2-bit quant (ISTA `IQ2_S` vs BF16) for context; do not mix those bars with `UD-IQ2_XXS`.

![Our k9 KLD check against Unsloth table and UD-IQ2_XXS long tail](docs/img/quality-our-check.png)

Our `k9` check puts the four tested quants in the same order as Unsloth. Our KLD (vs `UD-Q8_K_XL`, wikitext-2) is 1.25–1.30× Unsloth's because the text set and reference model differ, so the two do not share one axis. For `UD-IQ2_XXS`, the distribution has a long tail: median 0.110, mean 0.242, p99 2.30.

![Greedy output SHA prefixes across ladder rows](docs/img/quality-same-output.png)

With the same KV type and draft mode, our build gives the exact same 512-token greedy output as stock on 4/4 prompts (`K = N`, `D = B = P = Q`). Every repeated row matches across both 2026-12-13 and 2026-12-17.

## Linux vs Windows

This PC runs Windows only. The Linux row comes from another user's RX 9070 XT.
All rows use the standard llama.cpp Vulkan test: Llama 2 7B Q4_0, `llama-bench -fa 1`.

![Linux vs Windows, Llama 2 7B Q4_0](docs/img/linux-vs-windows.png)

| System | OS | Build | pp512 | tg128 | Source |
|---|---|---|---|---|---|
| RX 9070 XT, this PC | Windows 11 | b13023, Vulkan | 4618.70 | 151.76 | this repository, [std7b-raw.txt](results/2026-12-13/std7b-raw.txt) |
| RX 9070 XT, daniandtheweb | Linux (RADV) | Vulkan | 6544.69 | 143.74 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879), 2026-12-01 |
| Radeon AI PRO R9700, KaiFelixBennett | Windows 11 | b12170, Vulkan | 4484.09 | 131.16 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879) |

Linux RADV is 42 % faster for prompt processing (pp512). Decode (tg128) on this PC is 6 % faster than the Linux row.
The rows use different drivers, builds, dates and GPU tuning, so treat them as a range, not as a controlled test.
Without flash attention this PC gives pp512 4365.78 and tg128 146.48.

## Our changes

The patches are in [patches/](patches/README.md), with the upstream source of each.
0001 and 0002 are experiments that are off in all rows.

## Reproduce

1. Build our server: see [patches/README.md](patches/README.md).
2. Run the ladder (about 35 minutes; `--cells` selects rows, default `SKDNBPQ`):
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. Draw the charts: `python plots/plot_bench.py results/NEW`.

The prompts are in [bench/prompts.json](bench/prompts.json).

## Limits

- One PC and one GPU sample. The GPU runs a tuning profile for all rows: voltage offset -60 mV, power limit -30 %, VRAM 2800 MHz with fast timing.
- The stock release is built with Clang. Our builds use MSVC 19.44.
- Speed with a draft model depends on the text. Code drafts well; prose drafts badly.
- Temperature 0 and 512 tokens per request. Longer answers and sampling can change the numbers.
- An earlier run ([results/2026-12-13](results/2026-12-13), rows S to P) is within 6 % of this run. A run on the morning of 2026-12-17 was about 30 % slower on all rows and is not used. During that run the Windows desktop compositor (dwm) used 2.4 GB of VRAM, and part of the server memory was in shared system memory.

## Also in this repository

`local_agent.py` is the coding-agent runner that uses this server. Its pass rate on 10 private tasks is a smoke test, not a benchmark.
See [docs/harness.md](docs/harness.md).

## License

MIT. See `LICENSE`. The patches from upstream pull requests keep their authors.
