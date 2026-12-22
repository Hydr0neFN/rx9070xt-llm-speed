**English** · [繁體中文](quality.zh-TW.md)

# Quality: what the 2-bit quant costs

Back to the [README](../README.md).

Sources: the [Unsloth Qwen4 table](https://unsloth.ai/docs/models/qwen4) ([unsloth_quants.csv](../results/quality/unsloth_quants.csv)) and a third-party [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) ([ista_iq2s_delta.csv](../results/quality/ista_iq2s_delta.csv)).

## Against the original model

![Unsloth's 21 quants: smaller files drift further from BF16, UD-IQ2_XXS sits at KLD 0.1935 and 84.0 % top-1](img/quality-kld-vs-size.png)

In Unsloth's table of 21 UD quants against BF16, `UD-IQ2_XXS` has mean KLD 0.1935 and top-1 agreement 84.0 %.
`UD-Q8_K_XL`, for comparison, has 0.0171 and 95.5 %.

![UD-IQ2_XXS loses 1.8 accuracy points against BF16; its tool-calling interval includes zero](img/quality-delta-to-og.png)

`UD-IQ2_XXS` scores 93.6 % accuracy and BF16 scores 95.3 %. Unsloth gives the difference as -1.8 points (from unrounded values). Differences within about ±1 point are noise.
On the BFCL tool-calling test it is -1.0 points against `UD-Q8_K_XL`, with a 95 % confidence interval from -4.0 to +2.0.
The right panel is a different third-party 2-bit quant (ISTA `IQ2_S` against BF16), shown for context. Do not mix those bars with `UD-IQ2_XXS`.

## Static quants are much worse

![Quants made without an importance matrix drift much further than Unsloth's UD quants](img/quality-static-vs-ud.png)

In one Colab run ([k9_static_kld.csv](../results/quality/k9_static_kld.csv), against `UD-Q8_K_XL`, wikitext-2, 80 × 512), static quants (no imatrix) lose far more than Unsloth's UD quants.
Mean KLD is 2.15 for `Q2_K`, 1.18 for `Q3_K_M` and 0.130 for `Q4_K_M`, against 0.241 for `UD-IQ2_XXS`, 0.123 for `UD-Q2_K_XL` and 0.073 for `UD-Q3_K_XL`.
The 33.6 GB static `Q4_K_M` is still slightly worse than the 25.8 GB `UD-Q2_K_XL`.
The control `UD-IQ2_XXS` (0.2408) matches the older run (0.2423). A `Q8_0` engram gives no gain over `IQ4_NL` (0.2412 against 0.2420).

## Our own check

![Our measurement ranks the four quants like Unsloth does, 1.25 to 1.30 times higher](img/quality-our-check.png)

Our `llama-perplexity` run ([k9_kld.csv](../results/quality/k9_kld.csv): against `UD-Q8_K_XL`, wikitext-2, 80 × 512) orders the four tested quants the same way Unsloth does.
The values are 1.25 to 1.30 times Unsloth's because the text set and the reference model differ, so do not put both on one axis.
For `UD-IQ2_XXS` the distribution has a long tail: median 0.110, mean 0.242, p99 2.30.

## Patch fidelity

The patches are meant to change speed only. Two checks, from the ladder's output hashes ([output_sha.csv](../results/quality/output_sha.csv): 512-token greedy output on 2026-12-13 and 2026-12-17) and a KLD run ([kld_vs_stock.csv](../results/quality/kld_vs_stock.csv)).

![Output hashes match between our build and stock whenever KV type and draft mode match](img/quality-same-output.png)

With the same KV type and draft mode, our build produces the exact same output as stock on 4 of 4 prompts (`K = N`, `D = B = P = Q`), and every repeated row matches across both dates.
Mean KLD of our build against stock b13023 is 0 (100 % same top-1). Changing the KV cache to f16 (0.0097) or using `-ub 1` (0.0091) moves the output more than the patches do.
