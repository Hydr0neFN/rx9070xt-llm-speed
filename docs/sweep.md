**English** · [繁體中文](sweep.zh-TW.md)

# Sweeps, older ladders, and llama-bench

Back to the [README](../README.md).

## 2026-12-22 to 2026-12-25 tests and rejected ideas

### n-gram draft window tests (2026-12-24)

Paired test against the same build without n-gram drafting, new prompts per round, production sampling temperature 0.3, 6 rounds (1 request / 2 requests).

| Window (match / min / max) | Long edit | Short edit | Code | Prose | Tool calls | Agent replay | Decision |
|---|---|---|---|---|---|---|---|
| **48 / 16 / 64** | **+84.3 % / +77.4 %** | **+25.2 % / +29.8 %** | -1.0 % / -0.7 % | +0.2 % / +0.2 % | -0.4 % / +0.1 % | -0.1 % / -0.4 % | **Chosen** |
| 24 / 4 / 32 | +54.3 % / +41.2 % | — | — | — | — | -5.1 % / -6.1 % | Rejected |
| 32 / 16 / 32 | — | — | — | — | — | -0.7 % / -2.3 % | Rejected |

Quality check of n-gram drafting: by design it does not change what the model may output because the big model checks each token. On 40 private hard tasks, 16 passed with the new setting and 12 with the old one (p = 0.22), so there is no proof of a difference.

### Build + draft model paired test (2026-12-22)

8 paired rounds against the setting before it (median gain). `GGML_VK_DISABLE_CODEGEN=1` is part of the new setting.

| Setting | 1 req (code / prose / agent text) | 2 req (code / prose / agent text) | 4 req |
|---|---|---|---|
| K18 + new build (`patches/kit6`) | +16.6 % / +19.5 % / +13.2 % | +4.1 % / +4.5 % / +12.6 % | ~ -1 % |
| Older public drafter + new build | +3.8 % / +5.9 % / +10.5 % | — | — |

### Media load, prefill, and VRAM

- With Chrome playing a local AV1 clip and ffmpeg 1080p60 AMF encode as stand-ins for video + screen share: the 2026-12-24 live setting gave about 154 tok/s weighted at 1-2 requests, with no dropped video frames and 0.05 % lost (without media load: about 157 tok/s).
- Prefill of a 16k prompt: about 3000-3200 tok/s with 163840 context.
- VRAM peak: 14.6 GB dedicated.

### Other ideas that did not work

| Idea | Measurement | Decision |
|---|---|---|
| `-b 1024` | Long edit +0.5 %, tool calls at 2 requests -5.4 %, 41 MB VRAM saved | Rejected |
| Full block DFlash2 draft (upstream PR 35503) | Edits -28.4 %, code -2.5 %, prose -2.7 %. Our drafter uses causal attention, so the extra rows return the same drafts and only cost time (1 round, stopped early). | Rejected |
| `GGML_VK_ENABLE_MEMORY_PRIORITY=1` | +0.15 % without load, -0.3 % with video + screen share | Rejected |
| Smaller media profile (64k context, 2 slots) | At most +0.55 %, and -13 % at 4 requests | Rejected |
| Draft GGUF without feature layer names (row X, [results/2026-12-25](../results/2026-12-25)) | Still loads on the new llama.cpp base, but code acceptance drops from 0.795 to 0.656 and speed from 221 to 186 tok/s | Warn readers |

## 2026-12-17 step table (moved from README)

Generated tok/s of all requests together, median of 4 runs. Raw data: [results/2026-12-17](../results/2026-12-17).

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

- KV q5_0 and the embedding table on the CPU save VRAM and keep the speed. On 16 GB, the draft model and a 98304-token context pool shared by 4 slots then fit.
- Row N matches row K, so the speedup came from the patches and not from the compiler.
- Row Q (longer draft, drafting at all 4 requests) was slower than row P on all 8 loads, by 2 % to 34 %. Acceptance per drafted token dropped (code 0.84 to 0.78, prose 0.29 to 0.23). On our coding-agent jobs it was 4 % slower at 1 job, 7 % slower at 2 and 2 % faster at 4.

## Draft setting sweep (2026-12-17)

Same loads as the main ladder, median of 4 runs, our build (patches 0003-0006).
`n` = `--spec-draft-n-max`, `b` = `--spec-busy-max`, `p` = `--spec-draft-p-min` (default 0).
Raw data: [results/2026-12-17-sweep](../results/2026-12-17-sweep).

| Setting | 1 req. code | 1 req. prose A | 1 req. prose B | 2 req. mixed | 3 req. mixed | 4 req. code | 4 req. mixed |
|---|---|---|---|---|---|---|---|
| A: n2 b4 | 179.1 | 154.6 | 126.3 | 199.4 | 191.2 | 238.7 | 192.2 |
| E: n4 b2 | 199.3 | 137.6 | 101.9 | 170.7 | 246.5 | 276.0 | 272.6 |
| F: n3 b3 | 208.0 | 157.6 | 121.9 | 211.2 | 206.6 | 278.9 | 275.6 |
| G: n3 b4 p0.5 | 191.2 | 120.3 | 94.1 | 155.3 | 165.3 | 204.7 | 154.2 |
| H: n3 b2 p0.5 | 192.2 | 121.3 | 94.9 | 155.8 | 247.8 | 279.2 | 280.3 |
| I: n5 b2 | 199.8 | 127.7 | 93.2 | 169.6 | 248.1 | 280.5 | 277.2 |
| J: n2 b2 | 180.7 | 154.7 | 126.2 | 200.1 | 248.5 | 281.6 | 279.9 |
| R: n3 b4 [2] | 206.7 | 156.5 | 120.8 | 197.6 | 203.7 | 261.9 | 196.8 |
| **P (live setting)**: n3 b2 | **208.1** | **157.6** | **120.9** | **197.6** | **244.4** | **278.5** | **272.3** |

[2] Row R is from a separate run. Row P in that run: 205.9, 156.2, 120.7, 198.7, 241.5, 272.2, 273.0.

- No setting beats the live setting on all loads.
- At 3 and 4 requests, rows E, H, I, J and P stay within 3 % of each other. That is run-to-run noise.
- Rows that draft at 3 or 4 busy slots (F, R, A, G) are 15 % to 32 % slower on 3 mixed requests. On 4 mixed requests, R, A and G are 28 % to 43 % slower, and F is level with P.
- Row F (b3) is 7 % faster on 2 mixed requests (211.2 against 197.6). Not investigated.
- Draft length 2 (A, J) is 13 % to 14 % slower on 1 code request. Draft length 4 or 5 (E, I) is 4 % slower on code and 13 % to 23 % slower on prose.
- `--spec-draft-p-min 0.5` (G, H) is 8 % slower on code and 21 % to 24 % slower on prose. The default 0 is best.

## llama-bench, same model

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| official b13023 | f16 | 2189.1 [3] | 3560.2 | 136.5 |
| official b13023 | q5_0 | 3708.5 | 3645.5 | 143.4 |
| ours | f16 | 3772.3 | 3864.2 | 146.7 |
| ours | q5_0 | 3714.1 | 3650.9 | 144.7 |

Flags: `-fa 1 -ngl 99 -r 5`.
[3] Low in every run so far (also 2199.7 and 2161.1 on 2026-12-13). Not investigated.

## Linux and Windows

Standard llama.cpp Vulkan test: Llama 2 7B Q4_0, `llama-bench -fa 1`.

| System | OS | Build | pp512 | tg128 | Source |
|---|---|---|---|---|---|
| RX 9070 XT, this PC | Windows 11 | b13023, Vulkan | 4618.70 | 151.76 | this repository, [std7b-raw.txt](../results/2026-12-13/std7b-raw.txt) |
| RX 9070 XT, daniandtheweb | Linux (RADV) | b12916, Vulkan | 6544.69 | 143.74 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879), 2026-12-01 |
| Radeon AI PRO R9700, KaiFelixBennett | Windows 11 | b12170, Vulkan | 4484.09 | 131.16 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879), 2026-11-06 |

Without flash attention, this PC gives pp512 4365.78 and tg128 146.48.
