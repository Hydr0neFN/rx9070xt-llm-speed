**English** · [繁體中文](README.zh-TW.md)

# rx9070xt-llm-speed

How fast can one RX 9070 XT (16 GB) run a 35B model on Windows, with llama.cpp and Vulkan?
With the official release (b13023), 125.8 tok/s for one code request and 115.6 / 190.3 tok/s when editing a 50-line Python file (1 / 2 requests).
With my new build ([patches/kit6](patches/README.md)), a public DFlash2 draft model and n-gram drafting (row M): 221.4 tok/s on code (+76 %), and 332.9 / 486.5 tok/s on edits (+188 % / +156 %).
My live setting (row L) swaps in K18, my own fine-tuned draft model (not public). On these prompts M and L are equal within the noise, so you can reproduce the result with M.

![Code edit speed on 2026-12-25: stock gives 116 and 190 tok/s, M gives 333 and 486, L gives 336 and 489](docs/img/long-edit.png)

![Speed ladder on 2026-12-25: S, P and M bars with L marked across six loads](docs/img/speed-ladder.png)

*Grey is official b13023, light orange is my 2026-12-17 live build (row P), orange is the new public-drafter setting (row M), and the black tick marks row L (private K18). Qwen4-35B-A3B IQ2_XXS, temperature 0, 512 tokens (edits up to 1600), run on 2026-12-25.*

## Copy the server command (row M, PowerShell)

```powershell
$env:GGML_VK_SUBALLOCATION_BLOCK_SIZE = "268435456"
.\llama-server.exe -m QWEN4.gguf -ngl 99 -np 4 -c 163840 -fa on -ctk q5_0 -ctv q5_0 -kvu --jinja --reasoning auto --lazy-mode on --load-mode none -ot per_layer_token_embd=CPU --spec-type draft-dflash2,ngram-mod -md DFLASH2-tap.gguf --spec-draft-n-max 3 --spec-busy-max 2 --spec-ngram-busy-max 2 --spec-ngram-mod-n-match 48 --spec-ngram-mod-n-min 16 --spec-ngram-mod-n-max 64
```

Use the **public `-tap` variant** of the drafter (`dzannotti Qwen4-35B-A3B-DFlash2 Q8_0`), which names its feature layers.
Rows L and M of the 2026-12-25 table below (and row X in `results/2026-12-25`) ran with `GGML_VK_DISABLE_CODEGEN=1`. The command no longer sets it: a later test on a newer build (`kit13`) showed that it costs decode speed. This was not re-tested on `kit6`.
On the new llama.cpp base, a DFlash2 GGUF without feature layer names still loads, but code acceptance drops from 0.795 to 0.656 and speed from 221 to 186 tok/s (row X in [results/2026-12-25](results/2026-12-25)).

## Results on 2026-12-25

Aggregate generated tok/s, medians (`S` and `M`: n = 4; `P` and `L`: n = 8 across two runs). `edit1` / `edit2` return a 50-line Python file with one function renamed, at 1 and 2 parallel requests.

| Row | Build | 1 code | 1 prose A | 1 prose B | 2 mixed | 4 code | 4 mixed | edit1 | edit2 |
|---|---|---|---|---|---|---|---|---|---|
| S | Official b13023, plain flags | 125.8 | 126.0 | 126.5 | 90.8 | 279.6 | 272.6 | 115.6 | 190.3 |
| P | 2026-12-17 live (patches 0003-0006) | 199.4 | 150.1 | 118.2 | 187.8 | 249.1 | 241.6 | 196.1 | 251.4 |
| **M** | **kit6 + public DFlash2 (`-tap`) + n-gram** | **221.4** | **146.6** | **97.5** | **186.1** | **251.9** | **239.7** | **332.9** | **486.5** |
| L | M + private K18 (live setting) | 209.7 | 146.2 | 97.0 | 184.9 | 251.3 | 241.3 | 336.0 | 489.4 |

What to keep in mind:

- **The gain over P is on edits only.** On new code and prose, L is equal to P or slower (prose B: 97.0 against 118.2).
- **At 4 requests all our builds are ~10 % slower than stock** (251 against 280 on code).
- **Runs are noisy.** `edit1` for L ranges from min 263.8 to max 405.2 tok/s.
- **Settings:** temperature 0, 512 tokens per request, edits up to 1600 tokens. Context is 163840 (P and S: 98304).

Prefill of a 16k prompt is about 3000-3200 tok/s with 163840 context; VRAM peaks at 14.6 GB dedicated.
With Chrome playing a local AV1 clip and ffmpeg 1080p60 AMF encode running (as a stand-in for video + screen share), the 12-24 live setting gave about 154 tok/s weighted at 1-2 requests with no dropped video frames and 0.05 % lost, against 157 without media load.

## How drafting works

A draft model guesses the next few tokens and the big model verifies them in one pass. When the GPU is already busy with 3 or 4 requests, guessing wastes time, so our patches gate drafting by busy slot count:

```mermaid
flowchart TD
  R["A request wants its next tokens"] --> B{"More than 2 requests busy?"}
  B -->|no| D["Draft 3 tokens, check them in one pass"]
  B -->|"yes (patch 0005 / kit6 0001)"| N["Do not start a draft"]
  N --> F["Skip the drafter's feature capture too"]
```

In `patches/kit6` (on upstream `30b3543c9`), `0001` adds `--spec-busy-max`, `0002` and `0003` tune RDNA3/4 Vulkan mat-vec shaders, and `0004` adds `--spec-ngram-busy-max` and per-type draft stats so `ngram-mod` can reuse existing text during edits.
For the **n-gram draft** (paired test on 12-24, temp 0.3, 6 rounds), window match 48 / min 16 / max 64 gave **+84.3 % / +77.4 %** on long edits and **+25.2 % / +29.8 %** on short edits (1 / 2 requests), with near-zero change on code (-1.0 % / -0.7 %), prose (+0.2 % / +0.2 %), tool calls (-0.4 % / +0.1 %), and agent replay (-0.1 % / -0.4 %).
For the **build + drafter** (12-22, 8 paired rounds, median gain), K18 + new build gave +16.6 % code, +19.5 % prose, +13.2 % agent text at 1 request (+4.1 / +4.5 / +12.6 % at 2; about -1 % at 4), against +3.8 / +5.9 / +10.5 % at 1 request with the older public drafter.

## What did not work

| Idea | Result | Decision |
|---|---|---|
| n-gram windows 24/4/32 and 32/16/32 | 24/4/32: agent replay -5.1 % / -6.1 %; 32/16/32: -0.7 % / -2.3 % | Rejected |
| `-b 1024` | Long edit +0.5 %, tool calls at 2 req -5.4 %, saved 41 MB VRAM | Rejected |
| Full DFlash2 block draft (upstream PR 35503) | Edits -28.4 %, code -2.5 %, prose -2.7 % (causal drafter, extra rows only cost time) | Stopped after 1 round |
| `GGML_VK_ENABLE_MEMORY_PRIORITY=1` | +0.15 % idle, -0.3 % under media load | Rejected |
| Smaller media profile (64k ctx, 2 slots) | At most +0.55 %, and -13 % at 4 requests | Rejected |
| DFlash2 GGUF without feature layer names | Still loads; code acceptance 0.795 -> 0.656, 221 -> 186 tok/s | Use the `-tap` file |

The full tables (2026-12-17 steps, draft setting sweep, `llama-bench`) are in [docs/sweep.md](docs/sweep.md).

## Update on 2026-12-30 (Vulkan patches `0005`–`0007`, 5-min soak & latency)

![Model Load, Switch & 8K TTFT Latency on RX 9070 XT](docs/img/switch-and-ttft-latency.svg)

The three verified Vulkan `MUL_MAT_ID` patches in [`Hydr0neFN/vk-amd-kit`](https://github.com/Hydr0neFN/vk-amd-kit) (`b2395d0`) — `0005` (`GGML_VK_MMVID_MAX_N=20`), `0006` (branchless IEEE-754 sign-XOR for `IQ2_XXS/XS/S`), and `0007` (opt-in RDNA4 `128x64x32, WN=32` tile) — pair with `-ub 1024 --load-mode none` (`1780/1780` `MUL_MAT_ID` PASS, `772/772` greedy parity exact match `sha256 c7633f39f5f0f0eb`). Raw data: [results/2026-12-30](results/2026-12-30).

| Test (`Qwen4-35B-A3B-UD-IQ2_XXS`, `RX 9070 XT`) | Baseline | Tuned (`0005`–`0007`, `-ub 1024`) | Gain / % paper FP16 max |
|---|---:|---:|---|
| `pp512` (`llama-bench`, re-measured) | `4329.2` unpatched, `-ub 512` | **`4634.6 t/s`** (`sd 8.5`) | **`+7.1 %`** |
| `pp4096` (`llama-bench`, re-measured) | `4208.8` unpatched, `-ub 512` (`4499.2` at `-ub 1024`) | **`4718.4 t/s`** (`sd 4.3`) | **`+12.1 %`** (`+4.9 %` at equal `-ub`) |
| `tg128` (`llama-bench`, re-measured) | `151.1 t/s` | `150.9 t/s` (`sd 0.13`) | `-0.1 %` (flat) |

**Correction (2026-12-30):** an earlier version of this table said `pp4096` `+32.0 %` against a stock value of `3659.8`. That value came from the first `llama-bench` run of a session (`sd` `105`; the run log marked only its `pp512` cell as cold). It did not reproduce, also not in a later cold test. The `llama-bench` rows now come from 6 interleaved rounds (first round dropped), raw data in [results/2026-12-30](results/2026-12-30) (`rebench*.jsonl`, `S512` = unpatched, `T7` = `0005`–`0007`). "Unpatched" is the same build (`92cfb2d23`) without these patches.

Against the official b13023 release, the current build (`0005`, `0007`, `0010`, `-ub 1024`) measured `pp512` `+18.0 %`, `pp4096` `+17.6 %` and `tg128` `+13.1 %` (3 rounds after warmup). That gap includes all upstream changes between the two builds, the local non-upstream commits in `kit13` (`0001`/`0002`, IQ `mmvq`, AMD dequant fallback, IQ3 repack), a different compiler, and any `-ub` difference (not recorded for the official run).

| Server test | Baseline | Tuned | Gain |
|---|---:|---:|---|
| 1-slot `DFlash2` `d=3` (5-min soak, 6 mixed prompts) | `151.7` nospec | **`188.7 t/s` med** (`code 218.6–230.9`, `prose 143.8–146.9`) | **`+24.4 %`**, VRAM flat `13.41–13.42 GB` |
| 4-slot `DFlash2` `d=2` (512t apples-to-apples) | `195.98` (`mn=8, ub=512, l=0`) | **`240.00 t/s` med** (`243.79 ± 18.67`, max `279.8`) | **`+22.46 %` med**, VRAM flat `13.65–13.67 GB` |

- **Latency (`phase2_latency.jsonl` + `task1_nvme_switch.jsonl`)**: In one run each, `--load-mode none` loaded `Qwen4` faster than `mmap` (`9.18 s` vs `10.28 s`). Moving `Glimmer15` from `D:` SSD to `C:` NVMe cut load from `22.05 s -> 12.96 s` first (**`1.70x`**) / **`9.81 s` warm (`2.25x`)**, and real `Qwen4 -> Glimmer15` switch from **`23.16 s -> 14.11 s` (`-39.1 %`)** (`Glimmer15 -> Qwen4`: `16.28 s`). Cold `8K` TTFT `Qwen4 2.09 s` vs `Glimmer15 6.73 s` (`3.22x`), cache-hit `8K` TTFT **`72.0 ms`** (`Qwen4`) / **`101.3 ms`** (`Glimmer15`).
- **Rejected (`2026-12-30`)**: 2-stage LDS ping-pong in `mul_mm.comp` (`1780/1780` PASS, but `pp512 -16.8 %` / `pp4096 -12.5 %` due to `38.7 KB` LDS reducing RDNA4 occupancy); shrinking `BN` to `32` (`-9.2 % / -11.0 %`); `MMVID_MAX_N=32` with `DFlash2` (acceptance dips `0.705 / 0.594`).
- **Update (`0010` + `GGML_VK_DISABLE_CODEGEN` removed, `2026-12-30`)**: removing `GGML_VK_DISABLE_CODEGEN=1` recovered **`+8.93 %` `tg128`** on `Qwen4` (`137.59 -> 149.87 t/s`) and **`+1.97 %`** on `Glimmer15` (`45.80 -> 46.70 t/s`, `EXACT_MATCH`). Adding patch **`0010`** (`dsv4_hc_post_rms_norm_mul.comp`, `n_tokens <= 512`, `30/30` PASS) pushed `Qwen4` `tg128` to a new record **`152.76 ± 0.18 t/s`** (`+1.93 %`, `14σ`, `5/5`, max **`153.00`**), `pp512 +0.67 %` (`4609.75`), `pp4096 -0.02 %` (`4825.37`). An earlier greedy parity run of `0010` diverged at token 4, and there is no parity run for the final patch, so treat `0010` as experimental (`30/30` covers `test-backend-ops` only). Pareto thinking sweep (`039`): turning thinking `off` (with `find=medium` on `Glimmer15`, `facts=low+128 / find=high` on `Qwen4`) made tasks `1.40–5.52×` faster (`Qwen4` against `high`: `1.40–2.92×`; `Glimmer15` against `medium`: `2.0–5.5×`), with `DFlash` draft acceptance of `65.9–94.0 %` per task kind on the speed set (`78.6 %` total) and `79.9–95.4 %` on the quality set (`87.8 %` total), n = 6 per kind.
- **Sensors note**: Windows ROCm 7.2 Adrenalin SDK lacks `rocm-smi`/`amd-smi`; VRAM polled live (zero leak), temp/W/clocks unreadable from CLI.
- **Note vs 2026-12-25 row `M`**: row `M` uses `--spec-busy-max 2` (turns off DFlash2 at 4 slots); `0005`–`0007` unblocks keeping `DFlash2` ON at 4 slots (`+22.46 %` over `mn=8`).

## Why a 2-bit quant

A 16 GB card has to hold the weights, the KV cache and the draft model at once. `UD-IQ2_XXS` (11.9 GB on the GPU) leaves room for all three, and the engram (Qwen4's n-gram embedding table) stays on CPU and RAM.
Larger quants push experts out to the CPU, and throughput falls with them.

| quant | ncmoe (expert layers on CPU) | c1 pass (of 36) | c4 pass (of 36) | c1 median s/task | c1 tasks/h | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

These are 36 private agent tasks, 2 passes (both shown), with 1 request (c1) or 4 (c4). Data: [task_run.csv](results/quality/task_run.csv), [llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv).
`UD-IQ2_XXS` finishes 6.6 times as many c1 tasks per hour as `UD-Q4_K_XL` (283 against 43) and passes about as many (59 of 72 against 56).

What it costs: in Unsloth's table against the original BF16 model, `UD-IQ2_XXS` has mean KL divergence 0.1935 and picks the same top token 84.0 % of the time. Its accuracy is 1.8 points lower.
Charts, static-quant comparison and our own check are in [docs/quality.md](docs/quality.md).

## Do the patches and n-gram change the answers?

By design, n-gram drafting cannot change what the model may output because the big model verifies every token. On 40 private hard tasks, the new setting passed 16 and the old one 12 (p = 0.22), so there is no proof of a difference.
On the 2026-12-17 build with matching KV type and draft mode, our build produced the exact same 512-token greedy output as official b13023 on 4 of 4 prompts (`K = N`, `D = B = P = Q`). Details: [docs/quality.md](docs/quality.md#patch-fidelity).

## Against Linux

This PC only runs Windows, so the Linux row is another person's RX 9070 XT. Everyone runs llama.cpp's standard test (Llama 2 7B Q4_0, `llama-bench -fa 1`).

![Standard llama-bench test: Linux is faster at reading prompts, this Windows PC slightly faster at generating](docs/img/linux-vs-windows.png)

Linux with RADV reads prompts 42 % faster (pp512). This PC generates 6 % faster (tg128). Drivers, builds, dates and GPU tuning all differ, so read it as a range and not as a controlled test.
Numbers and sources are in [docs/sweep.md](docs/sweep.md#linux-and-windows).

## Run it yourself

1. Build `patches/kit6` (or the older 0003-0006 build for row P): [patches/README.md](patches/README.md).
2. Run the ladder (about 20 minutes for `SPM`):
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --kit DIR --model QWEN4.gguf --draft DFLASH2.gguf --kit-draft DFLASH2-tap.gguf --cells SPM --skip-bench --out results/NEW --no-guard
   ```
3. Draw the charts: `python plots/plot_bench.py results/NEW` (pass `results/2026-12-17 --out DIR` to plot the older run separately).

The prompts are in [bench/prompts.json](bench/prompts.json), and the edit snippet is in [bench/edit_source.txt](bench/edit_source.txt).

## Limits

- One PC, one card. GPU tuning is the same for all rows: voltage offset -60 mV, power limit -30 %, VRAM 2800 MHz with fast timing.
- Official b13023 is built with Clang; our builds use MSVC 19.44.
- Draft speed depends heavily on the text: edits and code draft well, prose drafts badly.
- Temperature 0, 512 tokens per request (edits up to 1600). Sampling and longer outputs can shift the numbers; n-gram paired tests used temperature 0.3.
- Earlier runs live in [results/2026-12-13](results/2026-12-13) and [results/2026-12-17](results/2026-12-17). A morning run on 2026-12-17 was left out because Windows dwm held 2.4 GB of VRAM.

## Also in this repository

`local_agent.py` is the coding-agent runner that uses this server. Its pass rate on 10 private tasks is a smoke test and nothing more: [docs/harness.md](docs/harness.md).

## License

MIT. See `LICENSE`. Patches from upstream pull requests keep their authors.
