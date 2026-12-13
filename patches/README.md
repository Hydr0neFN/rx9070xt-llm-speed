# Patches on top of llama.cpp

All patches apply to upstream llama.cpp commit `7258196bf` (release b13023).
The stock rows in the charts use the official b13023 Windows Vulkan release, so
stock and patched builds share the same upstream base.

| Patch | Origin | Used in the live server | What it does |
|---|---|---|---|
| 0001 | ours, experiment | no (code path off) | Optional trimmed MTP head for Qwen4. Not used in any chart row. |
| 0002 | ours, experiment | no (env knobs unset) | Vulkan test knobs for MoE matmul tiles. Default behaviour is unchanged. |
| 0003 | upstream PR 33710 | yes | Fuses a sigmoid-scale op in the Qwen4 graph. |
| 0004 | upstream PR 33695 (author: spranab) | yes | Captures the attn_mix features that the DFlash2 draft model needs for Qwen4. |
| 0005 | ours | yes | `--spec-busy-max N`: stop drafting when more than N slots are busy. Drafting costs GPU time that parallel requests need. |
| 0006 | ours | yes | Per-lane draft switch: a slot that does not draft also skips the draft feature capture. Adds the request field `speculative.draft` (-1 follow the server rule, 0 never, 1 always). |

## Apply

```sh
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
git checkout 7258196bf
git am ../patches/000[1-5]-*.patch
git apply ../patches/0006-*.patch
cmake -B build -DGGML_VULKAN=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j
```

The charts use builds made with MSVC 19.44 on Windows. The stock release is built with Clang.
