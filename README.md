**English** · [繁體中文](README.zh-TW.md)

# rx9070xt-llm-speed

This repository measures llama.cpp speed on one AMD Radeon RX 9070 XT (16 GB) running Windows 11 and Vulkan.
Each step starts from the stock release and adds one change.
Patches, raw data, the benchmark script, and the chart script are in this repository.

**Result (Qwen4-35B-A3B IQ2_XXS, 512 generated tokens, temperature 0):**

- 1 request: stock reaches 130 tok/s. Our live setting (row P) reaches 205 tok/s (+58 %).
- 4 parallel requests: stock reaches 288 tok/s. Row P reaches 277 tok/s (-4 %). Row P does not draft at 4 requests, so the loaded draft model still costs 1 % to 4 % against row N.
- The draft model alone loses 28 % at 4 requests. Our per-lane draft switch removes most of that loss.
- Row Q (draft length 4, drafting at all 4 requests) is slower than row P on all 8 loads. On our coding-agent jobs, row Q is 4 % slower at 1 job, 7 % slower at 2 jobs, and 2 % faster at 4 jobs.
- A sweep of 8 more draft settings found none faster than row P. See [Draft setting sweep](#draft-setting-sweep-2026-12-17).

![Speed ladder: stock llama.cpp to our build](docs/img/speed-ladder.png)

## Our changes

The patches are in [patches/](patches/README.md), with the upstream source of each patch.
Patches 0001 and 0002 are experiments. All rows keep them off.

## At a glance

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB (RDNA4), Windows 11, Vulkan |
| Stock | llama.cpp release b13023 (commit `7258196bf`), official Windows Vulkan build |
| Ours | the same commit + [patches](patches/README.md) 0003-0006, built with MSVC |
| Model | Qwen4-35B-A3B IQ2_XXS; draft model DFlash2 for Qwen4 (`--spec-draft-n-max 3`; row Q: 4) |
| Method | `llama-server`, `-np 4`, context 98304. 8 loads, 2 passes in opposite order, 2 repeats each: n = 4 per value. Median of the summed tok/s of all requests. |
| Data | [results/2026-12-17](results/2026-12-17) (raw JSONL, server arguments, llama-bench output) |
| Quality | See [Quality: loss vs the original model](#quality-loss-vs-the-original-model) and [Patch fidelity](#patch-fidelity) |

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

- **KV q5_0 + embed table on CPU** frees VRAM and keeps speed unchanged. On 16 GB, the draft model and 4 slots of 98304 context now fit.
- **DFlash2 draft model** (stock) adds +33 % on 1 code request. It loses 28 % to 41 % at 4 requests because drafting uses GPU time that other requests need.
- **Patch 0004** (upstream PR 33695) supplies the features that the draft model expects. Draft acceptance on code rises from 0.63 (stock) to 0.84.
- **Patch 0005 (`--spec-busy-max 2`)** stops drafting when more than 2 slots are busy.
- **Patch 0006 (per-lane draft switch)** lets a non-drafting slot skip draft feature capture. This recovers 11 to 14 tok/s at 4 requests.
- Prose has low draft acceptance (0.29 for prose B). Drafting is 7 % slower than no draft on prose B.
- **Row Q (draft length 4, drafting at all 4 slots)** is 2 % to 34 % slower than row P. Acceptance per draft token drops (code: 0.84 to 0.78; prose B: 0.29 to 0.23). At 3 and 4 requests, extra draft work takes GPU time from other requests.

Our build without a draft model (N) matches stock (K). The speedup comes from the patches, not from the compiler.

### Draft setting sweep (2026-12-17)

Same loads, median of 4 runs, our build (patches 0003-0006).
`n` = `--spec-draft-n-max`, `b` = `--spec-busy-max`, `p` = `--spec-draft-p-min` (default 0).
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

- No setting beats the live setting on all loads.
- At 3 and 4 requests, rows E, H, I, J, and P stay within 3 % of each other. That range is run-to-run noise.
- Rows that draft at 3 or 4 busy slots (F, R, A, G) are 15 % to 32 % slower on 3 mixed requests. On 4 mixed requests, R, A, and G are 28 % to 43 % slower, and F is level with P.
- Row F (b3) is 7 % faster on 2 mixed requests (211.2 against 197.6). Not investigated.
- Draft length 2 (A, J) is 13 % to 14 % slower on 1 code request. Draft length 4 or 5 (E, I) is 4 % slower on code and 13 % to 23 % slower on prose.
- `--spec-draft-p-min 0.5` (G, H) is 8 % slower on code and 21 % to 24 % slower on prose. The default 0 is best.

### llama-bench, same model

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| stock b13023 | f16 | 2189.1 [2] | 3560.2 | 136.5 |
| stock b13023 | q5_0 | 3708.5 | 3645.5 | 143.4 |
| ours | f16 | 3772.3 | 3864.2 | 146.7 |
| ours | q5_0 | 3714.1 | 3650.9 | 144.7 |

Flags: `-fa 1 -ngl 99 -r 5`.
[2] Low in every run so far (also 2199.7 and 2161.1 on 2026-12-13). Not investigated.

## Which quant

The live server uses Qwen4-35B-A3B in `UD-IQ2_XXS` (11.9 GB shard 1).
On a 16 GB GPU, 4 × 98K KV slots and DFlash2 leave room for this quant.
The engram stays on CPU/RAM.

![Decode speed vs KLD and real task throughput vs pass rate](docs/img/quality-speed-vs-quality.png)

| quant | ncmoe | c1 pass (of 36) | c4 pass (of 36) | c1 median s/task | c1 tasks/h | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

Across 2 passes of 36 private agent tasks (pass 1 / pass 2 shown; [task_run.csv](results/quality/task_run.csv), [llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv)), `UD-IQ2_XXS` finishes 6.6× more c1 tasks per hour than `UD-Q4_K_XL` (283 vs 43 on average) with a similar pass rate (59/72 vs 56/72).
It keeps all experts on the GPU (`ncmoe` 0); larger quants move experts to CPU and lose most of their throughput.

## Quality: loss vs the original model

Sources: [Unsloth Qwen4 table](https://unsloth.ai/docs/models/qwen4) ([unsloth_quants.csv](results/quality/unsloth_quants.csv)) and third-party [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) ([ista_iq2s_delta.csv](results/quality/ista_iq2s_delta.csv)).

![Mean KLD and top-1 agreement against shard-1 size](docs/img/quality-kld-vs-size.png)

In Unsloth's table of 21 UD quants against BF16, `UD-IQ2_XXS` has mean KLD 0.1935 and top-1 agreement 84.0 %.
For comparison, `UD-Q8_K_XL` has mean KLD 0.0171 and top-1 agreement 95.5 %.

![Delta to original BF16 model and third-party ISTA IQ2_S bars](docs/img/quality-delta-to-og.png)

`UD-IQ2_XXS` scores 93.6 % accuracy. BF16 scores 95.3 %. Unsloth gives the delta as -1.8 points (from unrounded values). Differences within about ±1 point are noise.
Its BFCL delta against `UD-Q8_K_XL` is -1.0 points, with a 95 % CI from -4.0 to +2.0.
The right panel shows a different third-party 2-bit quant (ISTA `IQ2_S` vs BF16) for context. Do not mix those bars with `UD-IQ2_XXS`.

![Static quants (no imatrix) vs Unsloth UD quants (imatrix)](docs/img/quality-static-vs-ud.png)

In the same Colab run ([k9_static_kld.csv](results/quality/k9_static_kld.csv), vs `UD-Q8_K_XL`, wikitext-2, 80 × 512), static quants lose far more quality than Unsloth UD quants: mean KLD is 2.15 for `Q2_K`, 1.18 for `Q3_K_M`, and 0.130 for `Q4_K_M`, against 0.241 for `UD-IQ2_XXS`, 0.123 for `UD-Q2_K_XL`, and 0.073 for `UD-Q3_K_XL`.
Static `Q4_K_M` (33.6 GB) is worse than `UD-Q2_K_XL` (25.8 GB).
The control `UD-IQ2_XXS` (0.2408) matches the older run (0.2423), and a `Q8_0` engram gives no gain over `IQ4_NL` (0.2412 vs 0.2420).

## Patch fidelity

Sources: our `k9` `llama-perplexity` run ([k9_kld.csv](results/quality/k9_kld.csv): vs `UD-Q8_K_XL`, wikitext-2, 80 × 512) and the ladder SHA outputs ([output_sha.csv](results/quality/output_sha.csv): 512-token greedy output on 2026-12-13 and 2026-12-17).

![Our k9 KLD check against Unsloth table and UD-IQ2_XXS long tail](docs/img/quality-our-check.png)

Our `k9` check orders the four tested quants the same way as Unsloth.
Our KLD (vs `UD-Q8_K_XL`, wikitext-2) is 1.25–1.30× Unsloth's because the text set and reference model differ. Do not put both on one axis.
For `UD-IQ2_XXS`, the distribution has a long tail: median 0.110, mean 0.242, p99 2.30.

![Greedy output SHA prefixes across ladder rows](docs/img/quality-same-output.png)

With the same KV type and draft mode, our build produces the exact same 512-token greedy output as stock on 4/4 prompts (`K = N`, `D = B = P = Q`).
Every repeated row matches across both 2026-12-13 and 2026-12-17.
Measured as mean KLD against stock b13023 ([kld_vs_stock.csv](results/quality/kld_vs_stock.csv)), our build is 0 (100 % same top-1), smaller than changing KV cache to f16 (0.0097) or `-ub 1` (0.0091).

## Linux vs Windows

This PC runs Windows only. The Linux row comes from another user's RX 9070 XT.
Every row uses the standard llama.cpp Vulkan test: Llama 2 7B Q4_0, `llama-bench -fa 1`.

![Linux vs Windows, Llama 2 7B Q4_0](docs/img/linux-vs-windows.png)

| System | OS | Build | pp512 | tg128 | Source |
|---|---|---|---|---|---|
| RX 9070 XT, this PC | Windows 11 | b13023, Vulkan | 4618.70 | 151.76 | this repository, [std7b-raw.txt](results/2026-12-13/std7b-raw.txt) |
| RX 9070 XT, daniandtheweb | Linux (RADV) | Vulkan | 6544.69 | 143.74 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879), 2026-12-01 |
| Radeon AI PRO R9700, KaiFelixBennett | Windows 11 | b12170, Vulkan | 4484.09 | 131.16 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879) |

Linux RADV is 42 % faster for prompt processing (pp512).
This PC is 6 % faster for decode (tg128) than the Linux row.
The rows differ in drivers, builds, dates, and GPU tuning, so treat them as a range, not a controlled test.
Without flash attention, this PC gives pp512 4365.78 and tg128 146.48.

## Reproduce

1. Build our server: see [patches/README.md](patches/README.md).
2. Run the ladder (about 35 minutes; `--cells` selects rows, default `SKDNBPQ`):
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. Draw the charts: `python plots/plot_bench.py results/NEW` and `python plots/plot_quality.py` (quality charts).

The prompts are in [bench/prompts.json](bench/prompts.json).

## Limits

- One PC and one GPU sample. All rows use one GPU tuning profile: voltage offset -60 mV, power limit -30 %, VRAM 2800 MHz with fast timing.
- The stock release uses Clang. Our builds use MSVC 19.44.
- Speed with a draft model depends on the text. Code drafts well; prose drafts badly.
- Tests use temperature 0 and 512 tokens per request. Longer outputs and sampling can change the numbers.
- An earlier run ([results/2026-12-13](results/2026-12-13), rows S to P) is within 6 % of this run. A run on the morning of 2026-12-17 was about 30 % slower on all rows and is excluded. During that run, the Windows desktop compositor (dwm) used 2.4 GB of VRAM, and part of the server memory moved to shared system memory.

## Also in this repository

`local_agent.py` is the coding-agent runner that uses this server.
Its pass rate on 10 private tasks is a smoke test, not a benchmark.
See [docs/harness.md](docs/harness.md).

## License

MIT. See `LICENSE`. Patches from upstream pull requests keep their authors.
