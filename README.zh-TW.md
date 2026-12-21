[English](README.md) · **繁體中文**

# rx9070xt-llm-speed

這個 repo 記錄 llama.cpp 在一張 AMD Radeon RX 9070 XT（16 GB）上的實測速度，環境是 Windows 11 + Vulkan。
從官方 release 開始，每一步只加一項改動，觀察速度變化。
patch、原始資料、測速腳本和畫圖腳本都放在這裡。

**結果（Qwen4-35B-A3B IQ2_XXS，每次生成 512 token，temperature 0）：**

- 單一請求：官方版 130 tok/s，目前上線設定（P 列）205 tok/s（+58 %）。
- 4 個請求同時跑：官方版 288 tok/s，P 列 277 tok/s（-4 %）。4 個請求時 P 列不做 draft，但只要載入 draft model，還是比 N 列慢 1 % 到 4 %。
- 只加 draft model 的話，4 個請求會慢 28 %。我們的 per-lane draft 開關補回了大部分損失。
- 一次 draft 4 個 token、4 個請求都繼續 draft（Q 列），在 8 種負載都比 P 列慢。用 coding agent 工作實測也是如此：Q 列在 1 個工作時慢 4 %，2 個工作時慢 7 %，4 個工作時快 2 %。
- 另外 sweep 了 8 種 draft 設定，沒有一種比 P 列快。詳見 [Draft 設定 sweep](#draft-設定-sweep2026-12-17)。

![速度階梯：官方 llama.cpp 到我們的 build](docs/img/speed-ladder.png)

## 我們的改動

patch 放在 [patches/](patches/README.md)，每個都有標註上游來源。
0001 和 0002 只是實驗用，所有數據都沒開這兩個。

## 概要

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB（RDNA4），Windows 11，Vulkan |
| 官方版 | llama.cpp release b13023（commit `7258196bf`），官方 Windows Vulkan build |
| 我們的版本 | 同一個 commit 加上 [patch](patches/README.md) 0003-0006，用 MSVC 編譯 |
| 模型 | Qwen4-35B-A3B IQ2_XXS；draft model 用 Qwen4 專用的 DFlash2（`--spec-draft-n-max 3`；Q 列用 4） |
| 測法 | `llama-server`，`-np 4`，context 98304。8 種負載，正序、反序各跑一輪，每輪重複 2 次，每個數字 n = 4。取所有請求加總 tok/s 的中位數。|
| 資料 | [results/2026-12-17](results/2026-12-17)（原始 JSONL、server 參數、llama-bench 輸出） |
| 品質 | 見 [品質：相較原始模型的損失](#品質相較原始模型的損失) 與 [Patch 一致性](#patch-一致性) |

## 這台 PC 的結果（Windows）

所有請求加總的生成 tok/s，取 4 次的中位數。

| 步驟 | 1 個請求 程式碼 | 1 個請求 文章 A | 1 個請求 文章 B | 2 個請求 混合 | 4 個請求 程式碼 | 4 個請求 混合 |
|---|---|---|---|---|---|---|
| S：官方 b13023，KV f16 | 129.9 | 130.7 | 129.5 | 91.6 [1] | 288.0 | 282.9 |
| K：+ KV q5_0、embed table 放 CPU、unified KV | 128.6 | 129.8 | 128.8 | 203.3 | 286.7 | 280.5 |
| D：K + DFlash2 draft model | 172.8 | 126.8 | 106.1 | 166.9 | 206.2 | 167.3 |
| N：我們的 build，不用 draft model | 128.8 | 129.7 | 129.2 | 203.4 | 285.8 | 279.8 |
| B：我們的 build（patch 0003-0005）+ `--spec-busy-max 2` | 203.3 | 156.8 | 121.3 | 202.4 | 266.6 | 263.9 |
| Q：我們的 build（patch 0003-0006）+ `--spec-draft-n-max 4 --spec-busy-max 4` | 199.1 | 137.4 | 102.4 | 170.1 | 270.9 | 183.2 |
| **P（目前上線設定）**：我們的 build（patch 0003-0006）+ `--spec-busy-max 2` | **205.3** | **156.0** | **120.7** | **200.9** | **277.4** | **278.1** |

[1] 官方版用 KV f16、同時跑 2 個請求時，4 次都只落在 90.6 到 92.7 tok/s。換成 unified KV（K 列）就能跑到 203。原因還沒查。

各項改動的效果：

- **KV q5_0 + embed table 放 CPU**：省 VRAM，速度不變。這樣 16 GB 才塞得下 draft model 跟 4 個 98304 context 的 slot。
- **DFlash2 draft model**（官方版內建）：單一程式碼請求快 33 %。但 4 個請求時會慢 28 % 到 41 %，因為 draft 會吃掉其他請求要用的 GPU 時間。
- **Patch 0004**（上游 PR 33695）：補上 draft model 預期的特徵。程式碼的 draft 接受率從 0.63（官方版）拉到 0.84。
- **Patch 0005（`--spec-busy-max 2`）**：同時超過 2 個 slot 在忙就不做 draft。
- **Patch 0006（per-lane draft 開關）**：不做 draft 的 slot 連特徵擷取也一起跳過，4 個請求時多救回 11 到 14 tok/s。
- 文章的 draft 接受率偏低（文章 B 只有 0.29），開 draft 反而比不開慢 7 %。
- **Q 列（一次 draft 4 個 token、4 個 slot 全開）**：比 P 列慢 2 % 到 34 %。每個 draft token 的接受率下降（程式碼 0.84 掉到 0.78，文章 B 0.29 掉到 0.23）。同時 3、4 個請求時，多做的 draft 會搶走其他請求的 GPU 時間。

我們的 build 不開 draft model（N）時，速度和官方版（K）一樣。所以加速來自 patch，不是編譯器的關係。

### Draft 設定 sweep（2026-12-17）

負載和上表一樣，取 4 次的中位數，全部用我們的 build（patch 0003-0006）。
`n` = `--spec-draft-n-max`，`b` = `--spec-busy-max`，`p` = `--spec-draft-p-min`（預設 0）。
原始資料：[results/2026-12-17-sweep](results/2026-12-17-sweep)。

| 設定 | 1 個請求 程式碼 | 1 個請求 文章 A | 1 個請求 文章 B | 2 個請求 混合 | 3 個請求 混合 | 4 個請求 程式碼 | 4 個請求 混合 |
|---|---|---|---|---|---|---|---|
| A: n2 b4 | 179.1 | 154.6 | 126.3 | 199.4 | 191.2 | 238.7 | 192.2 |
| E: n4 b2 | 199.3 | 137.6 | 101.9 | 170.7 | 246.5 | 276.0 | 272.6 |
| F: n3 b3 | 208.0 | 157.6 | 121.9 | 211.2 | 206.6 | 278.9 | 275.6 |
| G: n3 b4 p0.5 | 191.2 | 120.3 | 94.1 | 155.3 | 165.3 | 204.7 | 154.2 |
| H: n3 b2 p0.5 | 192.2 | 121.3 | 94.9 | 155.8 | 247.8 | 279.2 | 280.3 |
| I: n5 b2 | 199.8 | 127.7 | 93.2 | 169.6 | 248.1 | 280.5 | 277.2 |
| J: n2 b2 | 180.7 | 154.7 | 126.2 | 200.1 | 248.5 | 281.6 | 279.9 |
| R: n3 b4 [3] | 206.7 | 156.5 | 120.8 | 197.6 | 203.7 | 261.9 | 196.8 |
| **P（目前上線設定）**: n3 b2 | **208.1** | **157.6** | **120.9** | **197.6** | **244.4** | **278.5** | **272.3** |

[3] R 列來自另一次量測，那次跑的 P 列是 205.9、156.2、120.7、198.7、241.5、272.2、273.0。

- 沒有任何一組設定在所有負載都贏過上線設定。
- 3、4 個請求時，E、H、I、J、P 這幾組差距不到 3 %，在誤差範圍內。
- 3、4 個 slot 在忙還繼續 draft 的設定（F、R、A、G），在 3 個混合請求會慢 15 % 到 32 %。到了 4 個混合請求，R、A、G 慢 28 % 到 43 %，F 跟 P 差不多。
- F 列（b3）在 2 個混合請求時快 7 %（211.2 對 197.6），原因還沒查。
- draft 長度 2（A、J）在單一程式碼請求慢 13 % 到 14 %。長度 4、5（E、I）在程式碼慢 4 %，文章慢 13 % 到 23 %。
- `--spec-draft-p-min 0.5`（G、H）在程式碼慢 8 %，文章慢 21 % 到 24 %。預設值 0 最好。

### llama-bench，同一個模型

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| 官方 b13023 | f16 | 2189.1 [2] | 3560.2 | 136.5 |
| 官方 b13023 | q5_0 | 3708.5 | 3645.5 | 143.4 |
| 我們的 | f16 | 3772.3 | 3864.2 | 146.7 |
| 我們的 | q5_0 | 3714.1 | 3650.9 | 144.7 |

參數：`-fa 1 -ngl 99 -r 5`。
[2] 到目前為止每次都偏低（2026-12-13 跑出來是 2199.7 和 2161.1）。原因還沒查。

## 用哪個量化

目前上線的 server 用 Qwen4-35B-A3B 的 `UD-IQ2_XXS`（shard 1 有 11.9 GB）。
16 GB 顯卡扣掉 4 × 98K KV 和 DFlash2 之後，剛好塞得下這個量化。
engram 放在 CPU/RAM。

![各量化的生成速度對 KLD，以及實際任務吞吐量對通過率](docs/img/quality-speed-vs-quality.png)

| quant | ncmoe | c1 通過（滿分 36） | c4 通過（滿分 36） | c1 中位數秒數/題 | c1 題/小時 | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

在 36 道私有 agent 任務跑 2 輪的結果裡（表中列出第 1 輪 / 第 2 輪，資料見 [task_run.csv](results/quality/task_run.csv)、[llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv)），`UD-IQ2_XXS` 每小時完成的 c1 任務數是 `UD-Q4_K_XL` 的 6.6 倍（平均 283 對 43），通過數也相近（59/72 對 56/72）。
它能把 expert 全放進 VRAM（`ncmoe` 0）；更大的量化要把部分 expert 搬到 CPU，吞吐量會掉很多。

## 品質：相較原始模型的損失

資料來源：[Unsloth Qwen4 表格](https://unsloth.ai/docs/models/qwen4)（[unsloth_quants.csv](results/quality/unsloth_quants.csv)），以及第三方 [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)（[ista_iq2s_delta.csv](results/quality/ista_iq2s_delta.csv)）。

![平均 KLD 與 top-1 一致率對 shard 1 大小](docs/img/quality-kld-vs-size.png)

在 Unsloth 公布的 21 個 UD 量化表格裡，`UD-IQ2_XXS` 對 BF16 的平均 KLD 是 0.1935、top-1 一致率 84.0 %。
對照組 `UD-Q8_K_XL` 則是 0.0171 和 95.5 %。

![相對 BF16 的分數差距與第三方 ISTA IQ2_S 比較](docs/img/quality-delta-to-og.png)

`UD-IQ2_XXS` 的準確率是 93.6 %，BF16 是 95.3 %。Unsloth 用四捨五入前的數字算，列出的差距是 -1.8 分。差距在 ±1 分左右以內都算雜訊。
BFCL 相對 `UD-Q8_K_XL` 差 -1.0 分，95 % 信賴區間是 -4.0 到 +2.0。
右圖放的是另一個第三方 2-bit 量化（ISTA `IQ2_S` 對 BF16）只當參考，不要和 `UD-IQ2_XXS` 混在一起比較。

![static 量化（無 imatrix）與 Unsloth UD 量化（有 imatrix）比較](docs/img/quality-static-vs-ud.png)

同一輪 Colab 測試（[k9_static_kld.csv](results/quality/k9_static_kld.csv)，對 `UD-Q8_K_XL`，wikitext-2，80 × 512）裡，沒做 imatrix 的 static 量化損失大很多。平均 KLD：`Q2_K` 2.15、`Q3_K_M` 1.18、`Q4_K_M` 0.130，對比 `UD-IQ2_XXS` 0.241、`UD-Q2_K_XL` 0.123、`UD-Q3_K_XL` 0.073。
33.6 GB 的 static `Q4_K_M`，還是輸給 25.8 GB 的 `UD-Q2_K_XL`。
對照組 `UD-IQ2_XXS`（0.2408）跟前一輪的 0.2423 一致。把 engram 從 `IQ4_NL` 換成 `Q8_0` 也沒有比較好（0.2412 對 0.2420）。

## Patch 一致性

資料來源：我們的 `k9` `llama-perplexity` 實測（[k9_kld.csv](results/quality/k9_kld.csv)：對 `UD-Q8_K_XL`，wikitext-2，80 × 512），以及階梯測速的 SHA 記錄（[output_sha.csv](results/quality/output_sha.csv)：2026-12-13 和 2026-12-17 的 512-token greedy 輸出）。

![我們的 k9 實測與 Unsloth 表格對照，以及 UD-IQ2_XXS 長尾分布](docs/img/quality-our-check.png)

我們的 `k9` 實測跑出來的四個量化，排序跟 Unsloth 完全一致。
因為測試語料和參考模型不同，我們的 KLD（對 `UD-Q8_K_XL`，wikitext-2）是 Unsloth 的 1.25–1.30 倍，不能放在同一條軸上比。
`UD-IQ2_XXS` 的誤差是長尾分布：中位數 0.110、平均 0.242、p99 到 2.30。

![各階梯步驟的 greedy 輸出 SHA 前綴矩陣](docs/img/quality-same-output.png)

只要 KV 格式和 draft 模式一樣，我們的 build 在 4/4 個 prompt 上都會吐出跟官方版一模一樣的 512-token greedy 輸出（`K = N`，`D = B = P = Q`）。
2026-12-13 和 2026-12-17 兩次重跑，每一列都完全吻合。
用平均 KLD 跟官方版 b13023 比（[kld_vs_stock.csv](results/quality/kld_vs_stock.csv)），我們的 build 是 0（top-1 100 % 一致），比 KV 改成 f16（0.0097）或改用 `-ub 1`（0.0091）造成的差距還小。

## Linux 和 Windows 比較

這台 PC 只跑 Windows。Linux 那一列是別人用 RX 9070 XT 測的。
每一列都用 llama.cpp 的標準 Vulkan 測試：Llama 2 7B Q4_0，`llama-bench -fa 1`。

![Linux 和 Windows 比較，Llama 2 7B Q4_0](docs/img/linux-vs-windows.png)

| 系統 | OS | Build | pp512 | tg128 | 來源 |
|---|---|---|---|---|---|
| RX 9070 XT，這台 PC | Windows 11 | b13023，Vulkan | 4618.70 | 151.76 | 本 repo，[std7b-raw.txt](results/2026-12-13/std7b-raw.txt) |
| RX 9070 XT，daniandtheweb | Linux（RADV） | Vulkan | 6544.69 | 143.74 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879)，2026-12-01 |
| Radeon AI PRO R9700，KaiFelixBennett | Windows 11 | b12170，Vulkan | 4484.09 | 131.16 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879) |

處理 prompt（pp512）時，Linux RADV 快 42 %。
生成（tg128）則是這台 PC 比 Linux 那列快 6 %。
各列的驅動、build、日期和 GPU 調校都不同，當作範圍參考就好，不算嚴格對照。
關掉 flash attention 的話，這台 PC 是 pp512 4365.78、tg128 146.48。

## 自己重跑

1. 編譯我們的 server：步驟看 [patches/README.md](patches/README.md)。
2. 跑測速階梯（約 35 分鐘；`--cells` 選要跑哪些列，預設 `SKDNBPQ`）：
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. 畫圖：`python plots/plot_bench.py results/NEW`，品質圖用 `python plots/plot_quality.py`。

prompt 放在 [bench/prompts.json](bench/prompts.json)。

## 限制

- 只有一台 PC、一張 GPU。所有數據都跑在同一組 GPU 調校下：電壓 -60 mV、功耗上限 -30 %、VRAM 2800 MHz fast timing。
- 官方 release 用 Clang 編譯，我們的 build 用 MSVC 19.44。
- 開 draft model 時，速度取決於內容：程式碼表現好，文章差。
- 測試都是 temperature 0、512 token。輸出變長或開取樣，數字就可能不一樣。
- 前一輪（[results/2026-12-13](results/2026-12-13)，S 到 P 列）跟這次差不到 6 %。2026-12-17 上午跑的那一輪每一列都慢了約 30 %，所以沒納入。那時候 Windows 桌面合成器（dwm）吃了 2.4 GB VRAM，server 有一部分記憶體被擠到共用的系統記憶體。

## 這個 repo 還有什麼

`local_agent.py` 是搭配這個 server 跑的 coding agent harness。
它在 10 個私人任務上的通過率只是 smoke test，不能拿來當 benchmark。
詳見 [docs/harness.md](docs/harness.md)。

## 授權

MIT，詳見 `LICENSE`。從上游 PR 拿來的 patch 保留原作者署名。
