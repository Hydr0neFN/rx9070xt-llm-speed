**English** · [繁體中文](README.zh-TW.md)

# rx9070xt-llm-speed

How fast can one RX 9070 XT (16 GB) run a 35B model on Windows, with llama.cpp and Vulkan?
With the official release, 130 tokens per second for one request. With a draft model and a few server patches, 205 (+58 %).
At four parallel requests my build is still slightly behind, 277 against 288 on code (-4 %).
Getting that close took work, because the draft model alone makes four requests 28 % to 41 % slower than stock.

![Speed ladder: stock llama.cpp gives 130 tok/s for one request, the live setting 205](docs/img/speed-ladder.png)

*Grey is the official release (dark grey: same binary, other settings), orange is our build. Qwen4-35B-A3B IQ2_XXS, 512 generated tokens, temperature 0, run on 2026-12-17.*

## The draft model helps one request and hurts four

A draft model is a small model that guesses the next few tokens. The big model then checks all of them in one pass, so a good guess gives several tokens for the price of one.
A bad guess, or a GPU that is already busy with other requests, turns the same work into pure cost.

So I added two server patches that decide when to draft:

```mermaid
flowchart TD
  R["A request wants its next tokens"] --> B{"More than 2 requests busy?"}
  B -->|no| D["Draft 3 tokens, check them in one pass"]
  B -->|"yes (patch 0005)"| N["Do not start a draft"]
  N --> F["Skip the drafter's feature capture too (patch 0006)"]
```

- **Patch 0005 (`--spec-busy-max 2`)** stops drafting when more than 2 requests are busy. This wins back most of the loss at 4 requests: 206 to 267 tok/s on code, 167 to 264 on a code and prose mix.
- **Patch 0006 (per-request draft switch)** also lets a request that does not draft skip the drafter's feature capture. That adds another 11 to 14 tok/s at 4 requests.
- **Patch 0004** ([upstream PR 33695](patches/README.md)) supplies the features the DFlash2 draft model needs. With our build, draft acceptance on code is 0.84, against 0.63 on stock.

The draft model still has a price at 4 requests: the final setting is up to 3 % slower than our build without any draft model (row N), just from having it loaded.
Prose drafts badly (acceptance 0.29 on one prompt), and there drafting is 7 % slower than not drafting.
One code request is the good case: the draft model adds 33 % even on stock.

## Every step, in numbers

Generated tok/s of all requests together, median of 4 runs. The live setting is what I ran on the day of the measurement.

| Step | 1 req. code | 1 req. prose A | 1 req. prose B | 2 req. mixed | 4 req. code | 4 req. mixed |
|---|---|---|---|---|---|---|
| S: official b13023, KV f16 | 129.9 | 130.7 | 129.5 | 91.6 [1] | 288.0 | 282.9 |
| K: + KV q5_0, embed table on CPU, unified KV | 128.6 | 129.8 | 128.8 | 203.3 | 286.7 | 280.5 |
| D: K + DFlash2 draft model | 172.8 | 126.8 | 106.1 | 166.9 | 206.2 | 167.3 |
| N: our build, no draft model | 128.8 | 129.7 | 129.2 | 203.4 | 285.8 | 279.8 |
| B: our build (patches 0003-0005) + `--spec-busy-max 2` | 203.3 | 156.8 | 121.3 | 202.4 | 266.6 | 263.9 |
| Q: our build (patches 0003-0006), draft length 4, busy-max 4 | 199.1 | 137.4 | 102.4 | 170.1 | 270.9 | 183.2 |
| **P, live setting**: our build (patches 0003-0006) + `--spec-busy-max 2` | **205.3** | **156.0** | **120.7** | **200.9** | **277.4** | **278.1** |

[1] Stock with KV f16 gave 90.6 to 92.7 tok/s in all 4 runs at 2 requests. With unified KV (row K) it gives 203. Not investigated.

- **KV q5_0 and the embedding table on the CPU** save VRAM and keep the speed. On 16 GB, the draft model and a 98304-token context pool shared by 4 slots then fit.
- **Row N matches row K**, so the speedup comes from the patches and not from the compiler.
- **Row Q looked like a good idea** (longer draft, drafting at all 4 requests) and is slower than row P on all 8 loads, by 2 % to 34 %. Acceptance per drafted token drops (code 0.84 to 0.78, prose 0.29 to 0.23). On our coding-agent jobs it was 4 % slower at 1 job, 7 % slower at 2 and 2 % faster at 4.
- **A sweep of 8 more draft settings** found none that beats row P on every load: [docs/sweep.md](docs/sweep.md), together with the `llama-bench` numbers.

How it was measured:

- GPU: RX 9070 XT 16 GB (RDNA4), Windows 11, Vulkan.
- Official build: llama.cpp release b13023 (commit `7258196bf`), the Windows Vulkan download.
- Our build: the same commit plus [patches](patches/README.md) 0003-0006, built with MSVC. Patches 0001 and 0002 are experiments and stay switched off.
- Model: Qwen4-35B-A3B IQ2_XXS with the DFlash2 draft model for Qwen4 (`--spec-draft-n-max 3`, row Q: 4).
- `llama-server -np 4`, context 98304. 8 loads, 2 passes in opposite order, 2 repeats each, so n = 4 per value.
- Raw JSONL, server arguments and `llama-bench` output: [results/2026-12-17](results/2026-12-17).

## Why a 2-bit quant

A 16 GB card has to hold the weights, the KV cache and the draft model at once. `UD-IQ2_XXS` (11.9 GB on the GPU) leaves room for all three, and the engram (Qwen4's n-gram embedding table) stays on CPU and RAM.
Larger quants push experts out to the CPU, and throughput falls with them.

![Over 36 agent tasks UD-IQ2_XXS does 283 tasks per hour and UD-Q4_K_XL 43, with a similar pass rate](docs/img/quality-speed-vs-quality.png)

| quant | ncmoe (expert layers on CPU) | c1 pass (of 36) | c4 pass (of 36) | c1 median s/task | c1 tasks/h | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

These are 36 private agent tasks, 2 passes (both shown), with 1 request (c1) or 4 (c4). Data: [task_run.csv](results/quality/task_run.csv), [llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv).
`UD-IQ2_XXS` finishes 6.6 times as many c1 tasks per hour as `UD-Q4_K_XL` (283 against 43) and passes about as many (59 of 72 against 56).

What it costs: in Unsloth's table against the original BF16 model, `UD-IQ2_XXS` has mean KL divergence 0.1935 (how far its token probabilities drift; 0 is identical) and picks the same top token 84.0 % of the time. Its accuracy is 1.8 points lower.
Charts, the static-quant comparison and our own check are in [docs/quality.md](docs/quality.md).

## Do the patches change the answers?

With the same KV type and draft mode, our build writes exactly the same 512-token greedy output as the official one on 4 of 4 prompts (`K = N`, `D = B = P = Q`), on both measurement days.
Details and the KLD check: [docs/quality.md](docs/quality.md#patch-fidelity).

## Against Linux

This PC only runs Windows, so the Linux row is another person's RX 9070 XT. Everyone runs llama.cpp's standard test (Llama 2 7B Q4_0, `llama-bench -fa 1`).

![Standard llama-bench test: Linux is faster at reading prompts, this Windows PC slightly faster at generating](docs/img/linux-vs-windows.png)

Linux with RADV reads prompts 42 % faster (pp512). This PC generates 6 % faster (tg128). Drivers, builds, dates and GPU tuning all differ, so read it as a range and not as a controlled test.
Numbers and sources are in [docs/sweep.md](docs/sweep.md#linux-and-windows).

## Run it yourself

1. Build our server: [patches/README.md](patches/README.md).
2. Run the ladder (about 35 minutes; `--cells` picks the rows, default `SKDNBPQ`):
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. Draw the charts: `python plots/plot_bench.py results/NEW`, and `python plots/plot_quality.py` for the quality ones.

The prompts are in [bench/prompts.json](bench/prompts.json).

## Limits

- One PC, one card. All rows use the same GPU tuning: voltage offset -60 mV, power limit -30 %, VRAM 2800 MHz with fast timing.
- The official release is built with Clang, ours with MSVC 19.44.
- Draft speed depends on the text. Code drafts well, prose drafts badly.
- Temperature 0, 512 tokens per request. Longer outputs or sampling can change the numbers.
- An earlier run ([results/2026-12-13](results/2026-12-13), rows S to P) is within 9 % of this one. A run on the morning of 2026-12-17 was about 30 % slower on every row and is left out: the Windows desktop compositor (dwm) was holding 2.4 GB of VRAM and part of the server's memory had moved to shared system memory.

## Also in this repository

`local_agent.py` is the coding-agent runner that uses this server. Its pass rate on 10 private tasks is a smoke test and nothing more: [docs/harness.md](docs/harness.md).

## License

MIT. See `LICENSE`. Patches from upstream pull requests keep their authors.
