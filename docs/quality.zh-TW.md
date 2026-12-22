[English](quality.md) · **繁體中文**

# 品質：2-bit 量化的代價

回到 [README](../README.zh-TW.md)。

資料來源：[Unsloth Qwen4 表格](https://unsloth.ai/docs/models/qwen4)（[unsloth_quants.csv](../results/quality/unsloth_quants.csv)），以及第三方的 [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)（[ista_iq2s_delta.csv](../results/quality/ista_iq2s_delta.csv)）。

## 和原始模型的差距

![Unsloth 的 21 個量化：檔案越小偏離 BF16 越遠，UD-IQ2_XXS 是 KLD 0.1935、top-1 84.0 %](img/quality-kld-vs-size.png)

在 Unsloth 公布的 21 個 UD 量化裡，`UD-IQ2_XXS` 對 BF16 的平均 KLD 是 0.1935、top-1 一致率 84.0 %。
拿 `UD-Q8_K_XL` 來比，是 0.0171 和 95.5 %。

![UD-IQ2_XXS 準確率比 BF16 低 1.8 分，工具呼叫的信賴區間包含 0](img/quality-delta-to-og.png)

`UD-IQ2_XXS` 準確率 93.6 %，BF16 是 95.3 %。Unsloth 用四捨五入前的數值計算，列出的差距是 -1.8 分。差距在 ±1 分上下的都算雜訊。
BFCL 工具呼叫測試比 `UD-Q8_K_XL` 低 1.0 分，95 % 信賴區間是 -4.0 到 +2.0。
右圖是另一個第三方 2-bit 量化（ISTA `IQ2_S` 對 BF16），只供參考，別跟 `UD-IQ2_XXS` 混著看。

## static 量化差很多

![沒用 importance matrix 的量化，偏離程度遠大於 Unsloth 的 UD 量化](img/quality-static-vs-ud.png)

同一輪 Colab 實測（[k9_static_kld.csv](../results/quality/k9_static_kld.csv)，對 `UD-Q8_K_XL`，wikitext-2，80 × 512）裡，沒做 imatrix 的 static 量化損失遠大於 Unsloth 的 UD 量化。
平均 KLD：`Q2_K` 2.15、`Q3_K_M` 1.18、`Q4_K_M` 0.130；對照 `UD-IQ2_XXS` 0.241、`UD-Q2_K_XL` 0.123、`UD-Q3_K_XL` 0.073。
33.6 GB 的 static `Q4_K_M`，仍然略輸 25.8 GB 的 `UD-Q2_K_XL`。
對照組 `UD-IQ2_XXS`（0.2408）和前一輪的 0.2423 一致。engram 從 `IQ4_NL` 換成 `Q8_0` 也沒有比較好（0.2412 對 0.2420）。

## 我們自己的驗證

![我們量出來的四個量化排序和 Unsloth 相同，數值高 1.25 到 1.30 倍](img/quality-our-check.png)

我們用 `llama-perplexity` 實測（[k9_kld.csv](../results/quality/k9_kld.csv)：對 `UD-Q8_K_XL`，wikitext-2，80 × 512），四個量化的排序和 Unsloth 一致。
因為測試語料和參考模型不同，數值是 Unsloth 的 1.25 到 1.30 倍，兩組不能畫在同一條軸上比。
`UD-IQ2_XXS` 的誤差分布尾巴很長：中位數 0.110、平均 0.242、p99 是 2.30。

## patch 一致性

patch 應該只改速度。這裡有兩項檢查：階梯測速的輸出雜湊（[output_sha.csv](../results/quality/output_sha.csv)：2026-12-13 和 2026-12-17 的 512-token greedy 輸出），以及一次 KLD 實測（[kld_vs_stock.csv](../results/quality/kld_vs_stock.csv)）。

![KV 格式和 draft 模式相同時，我們的 build 和官方版的輸出雜湊一致](img/quality-same-output.png)

KV 格式和 draft 模式相同時，我們的 build 在 4 個 prompt 上的輸出和官方版完全相同（`K = N`，`D = B = P = Q`），重跑的每一列在兩個日期也都吻合。
我們的 build 對官方 b13023 的平均 KLD 是 0（top-1 100 % 相同）。把 KV cache 改成 f16（0.0097）或改用 `-ub 1`（0.0091），對輸出的影響都比 patch 大。
