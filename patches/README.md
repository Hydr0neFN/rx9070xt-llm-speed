# Patches on top of llama.cpp

This directory holds two patch sets:

- `patches/kit6/`: current live build (rows `M` and `L` in `results/2026-12-25`), on upstream commit `30b3543c9`.
- `patches/0001`–`0006`: earlier build (row `P` in `results/2026-12-17` and `results/2026-12-25`), on upstream commit `7258196bf` (release b13023).

## Current build: `patches/kit6`

All four patches apply with `git am` on upstream llama.cpp commit `30b3543c9`. Built with MSVC 19.44 on Windows.

| Patch | Origin | What it does |
|---|---|---|
| `kit6/0001` | author: spranab | `server : add --spec-busy-max to pause speculative drafting on busy servers` — starts new speculative drafts only while at most N slots are busy (`0` = no limit). |
| `kit6/0002` | ours | `vulkan: use larger workgroups for small-m q6_K, q8_0 and f16/bf16 mat-vec on RDNA4` — prefers larger workgroups for dequant small-m `q6_K`, `f16`/`bf16`, and `q8_0` (`k >= 4096`) on RDNA4. |
| `kit6/0003` | upstream PR 35221, ported | `vulkan: use 4 rows per workgroup for K = 256 K-quant mat-vec on RDNA3/4` — ported to the upstream pipeline arrays (`wave64`, `subgroup_size16 == 64`). |
| `kit6/0004` | ours | `server: add --spec-ngram-busy-max and per-type draft stats` — separate busy-slot limit for n-gram drafters (`-1` follows `--spec-busy-max`, `0` = no limit) and logs drafted/accepted tokens per type. |

### Apply `patches/kit6`

```sh
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
git checkout 30b3543c9
git am ../patches/kit6/000[1-4]-*.patch
cmake -B build -DGGML_VULKAN=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j
```

## Earlier build: `patches/0001`–`0006` (row P)

All patches apply to upstream llama.cpp commit `7258196bf` (release b13023).
The stock rows in the charts use the official b13023 Windows Vulkan release, so
stock and patched builds share the same upstream base.

| Patch | Origin | Used in row P | What it does |
|---|---|---|---|
| 0001 | ours, experiment | no (code path off) | Optional trimmed MTP head for Qwen4. Not used in any chart row. |
| 0002 | ours, experiment | no (env knobs unset) | Vulkan test knobs for MoE matmul tiles. Default behaviour is unchanged. |
| 0003 | upstream PR 33710 | yes | Fuses a sigmoid-scale op in the Qwen4 graph. |
| 0004 | upstream PR 33695 (author: spranab) | yes | Captures the attn_mix features that the DFlash2 draft model needs for Qwen4. |
| 0005 | ours | yes | `--spec-busy-max N`: stop drafting when more than N slots are busy. Drafting costs GPU time that parallel requests need. |
| 0006 | ours | yes | Per-lane draft switch: a slot that does not draft also skips the draft feature capture. Adds the request field `speculative.draft` (-1 follow the server rule, 0 never, 1 always). |

### Apply `patches/0001`–`0006`

```sh
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
git checkout 7258196bf
git am ../patches/000[1-5]-*.patch
git apply ../patches/0006-*.patch
cmake -B build -DGGML_VULKAN=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j
```

The charts use builds made with MSVC 19.44 on Windows. The stock release is built with Clang.
