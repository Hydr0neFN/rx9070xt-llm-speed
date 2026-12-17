**English** · [繁體中文](README.zh-TW.md)

# rx9070xt-llm-speed

llama.cpp speed on one AMD Radeon RX 9070 XT (16 GB), Windows 11, Vulkan.
Each step starts from the stock release and adds one change.
Patches, raw data, the benchmark script and the chart script are in this repository.

**Result (Qwen4-35B-A3B IQ2_XXS, 512 generated tokens, temperature 0):**

- 1 request: stock 129 tok/s, our build and settings 201 tok/s (+56 %).
- 4 parallel requests: stock 271 tok/s, ours 266 tok/s (-2 %).
  The draft model alone costs 16 % at 4 requests. Our per-lane draft switch removes most of that cost.

![Speed ladder: stock llama.cpp to our build](docs/img/ladder.png)

**Update 2026-12-17:** the live settings now draft 4 tokens and keep drafting at 4 requests (`--spec-draft-n-max 4 --spec-busy-max 4`). In one run on the same build this is +4 % to +45 % faster than row P. The ladder chart above is from 2026-12-13. Details: [Update 2026-12-17](#update-2026-12-17-draft-length-4-drafting-at-4-requests).

![Row P against row Q, 2026-12-17](docs/img/draft4.png)

## At a glance

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB (RDNA4), Windows 11, Vulkan |
| Stock | llama.cpp release b13023 (commit `7258196bf`), official Windows Vulkan build |
| Ours | the same commit + [patches](patches/README.md) 0003-0006, built with MSVC |
| Model | Qwen4-35B-A3B IQ2_XXS; draft model DFlash2 for Qwen4 (`--spec-draft-n-max 3`; 4 since 2026-12-17, see the update below) |
| Method | `llama-server`, `-np 4`, context 98304. 8 loads, 2 passes in opposite order, 2 repeats each: n = 4 per value. Median of the summed tok/s of all requests. |
| Data | [results/2026-12-13](results/2026-12-13) (raw JSONL, server arguments, llama-bench output) |

## Results on this PC (Windows)

Generated tok/s, all requests together, median of 4 runs.

| Step | 1 req. code | 1 req. prose A | 1 req. prose B | 2 req. mixed | 4 req. code | 4 req. mixed |
|---|---|---|---|---|---|---|
| S: stock b13023, KV f16 | 128.7 | 128.0 | 127.7 | 93.6 [1] | 271.2 | 266.2 |
| K: + KV q5_0, embed table on CPU, unified KV | 129.8 | 130.7 | 131.2 | 206.9 | 276.2 | 272.6 |
| D: K + DFlash2 draft model | 169.8 | 123.8 | 102.8 | 166.1 | 226.8 | 176.2 |
| N: our build, no draft model | 130.6 | 130.3 | 128.7 | 206.1 | 276.1 | 269.9 |
| B: our build (patches 0003-0005) + `--spec-busy-max 2` | 204.2 | 151.1 | 117.0 | 196.9 | 255.6 | 254.8 |
| P: our build (patches 0003-0006), live settings until 2026-12-16 | **200.8** | **151.4** | 116.6 | **197.0** | **266.3** | **266.0** |

[1] High spread: the 4 runs gave 94.9, 92.3, 84.5, 200.4 tok/s.

What each change does:

- **KV q5_0 + embed table on CPU** frees VRAM. Speed stays the same. With 16 GB this lets the draft model and 4 slots of 98304 context fit.
- **DFlash2 draft model** (stock) gives +32 % for 1 code request. It costs 16 % to 34 % with 4 requests, because drafting uses GPU time that the other requests need.
- **Patch 0004** (upstream PR 33695) gives the draft model the features it expects. With it, draft acceptance on code goes from 0.63 (stock) to 0.84.
- **Patch 0005, `--spec-busy-max 2`** stops drafting when more than 2 slots are busy.
- **Patch 0006, per-lane draft switch** lets a slot that does not draft also skip the draft feature capture. This gives back the last 10 tok/s at 4 requests.
- Prose has low draft acceptance (0.29 for prose B). There, drafting is 9 % slower than no draft.

Our build without a draft model (N) has the same speed as stock (K). So the gain comes from the patches, not from the compiler.

### llama-bench, same model

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| stock b13023 | f16 | 2199.7 [2] | 3546.2 | 133.7 |
| stock b13023 | q5_0 | 3676.9 | 3625.2 | 140.3 |
| ours | f16 | 3752.2 | 3834.2 | 143.5 |
| ours | q5_0 | 3687.4 | 3630.2 | 141.4 |

`-fa 1 -ngl 99 -r 5`. [2] Low in 2 separate runs (2161.1 in the second run). Not investigated.

## Update 2026-12-17: draft length 4, drafting at 4 requests

Live settings since 2026-12-17: `--spec-draft-n-max 4 --spec-busy-max 4` (row Q).
Row P is the old live setting (`--spec-draft-n-max 3 --spec-busy-max 2`).
Same build as row P above (commit `dee56a46e`, patches 0003-0006), same method, both rows in one run.
Command: `python bench/ladder.py ... --cells PQ --skip-bench`. Data: [results/2026-12-17](results/2026-12-17).

| Load | P tok/s | Q tok/s | Change | Draft acceptance P / Q |
|---|---|---|---|---|
| 1 req. code (c1) | 140.1 | 155.4 | +11 % | 0.84 / 0.78 |
| 1 req. code (c3) | 139.1 | 164.2 | +18 % | 0.78 / 0.75 |
| 1 req. prose A | 109.9 | 117.7 | +7 % | 0.50 / 0.41 |
| 1 req. prose B | 84.8 | 92.6 | +9 % | 0.29 / 0.23 |
| 2 req. mixed | 133.9 | 154.2 | +15 % | 0.59 / 0.54 |
| 3 req. mixed | 138.1 | 176.2 | +28 % | no draft / 0.54 |
| 4 req. code | 140.7 | 203.3 | +45 % | no draft / 0.66 |
| 4 req. mixed | 140.8 | 147.0 | +4 % | no draft / 0.43 |

- Q is faster on all 8 loads. The largest gain is at 3 and 4 requests: with busy-max 4, all slots keep drafting.
- Acceptance per draft token is a little lower with 4 draft tokens, but each step makes more tokens.
- **Limit:** on this day the whole PC was slower than on 2026-12-13. Row P gave 140 tok/s for 1 code request, against 201 in the table above.
  llama-bench tg128 (our build, KV q5_0) gave 129.6 against 141.4. The cause is not known.
  During the run, the Windows desktop compositor (dwm) used 2.4 GB of VRAM. Compare rows P and Q only with each other, not with the 2026-12-13 table.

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
2. Run the ladder (about 30 minutes):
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

## Also in this repository

`local_agent.py` is the coding-agent runner that uses this server. Its pass rate on 10 private tasks is a smoke test, not a benchmark.
See [docs/harness.md](docs/harness.md).

## License

MIT. See `LICENSE`. The patches from upstream pull requests keep their authors.
