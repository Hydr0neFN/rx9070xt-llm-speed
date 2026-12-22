**English** · [繁體中文](sweep.zh-TW.md)

# Draft setting sweep and llama-bench

Back to the [README](../README.md).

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
