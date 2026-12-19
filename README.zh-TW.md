[English](README.md) · **繁體中文**

# rx9070xt-llm-speed

這個 repo 記錄 llama.cpp 在一張 AMD Radeon RX 9070 XT（16 GB）上的速度，環境是 Windows 11 + Vulkan。
從官方 release 開始，每一步只加一項改動，看速度怎麼變。
patch、原始數據、測速腳本和畫圖腳本都放在這裡。

**結果（Qwen4-35B-A3B IQ2_XXS，每次生成 512 token，temperature 0）：**

- 單一請求：官方版 130 tok/s，目前上線設定（P 列）是 205 tok/s（+58 %）。
- 4 個請求同時跑：官方版 288 tok/s，上線設定是 277 tok/s（-4 %）。
  4 個請求時上線設定不做 draft，所以最多只會跟官方版一樣快。只要載入 draft model，還是會慢 1 % 到 4 %（P 列和 N 列比）。
  只加 draft model 的話，4 個請求時會慢 28 %；我們的 per-lane draft 開關把這段損失幾乎都補回來了。
- 一次 draft 4 個 token、4 個請求時也繼續 draft（Q 列），8 種負載都比上線設定慢。
  拿我們的 coding agent 工作實測，結果也一樣：Q 列在 1 個工作時慢 4 %，2 個工作時慢 7 %，4 個工作時快 2 %。
- 另外測了 8 種 draft 設定（draft 長度 2 到 5、忙碌 slot 上限 2、3、4、`--spec-draft-p-min`），沒有一種比上線設定快，詳見 [Draft 設定 sweep](#draft-設定-sweep2026-12-17)。

![速度階梯：官方 llama.cpp 到我們的 build](docs/img/speed-ladder.png)

## 概要

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB（RDNA4），Windows 11，Vulkan |
| 官方版 | llama.cpp release b13023（commit `7258196bf`），官方 Windows Vulkan build |
| 我們的版本 | 同一個 commit 加上 [patch](patches/README.md) 0003-0006，用 MSVC 編譯 |
| 模型 | Qwen4-35B-A3B IQ2_XXS；draft model 是 Qwen4 用的 DFlash2（`--spec-draft-n-max 3`；Q 列用 4） |
| 測法 | `llama-server`，`-np 4`，context 98304。8 種負載，正序、反序各跑一輪，每輪重複 2 次，所以每個數字 n = 4。取所有請求加總 tok/s 的中位數。 |
| 數據 | [results/2026-12-17](results/2026-12-17)（原始 JSONL、server 參數、llama-bench 輸出） |
| 品質 | UD-IQ2_XXS 對 BF16 的平均 KLD 為 0.1935、top-1 一致率 84.0 %，準確率 93.6 %（BF16 為 95.3 %，[Unsloth](https://unsloth.ai/docs/models/qwen4)）；相同設定下，我們的 build 在 4/4 個 prompt 的 greedy 輸出都和官方版完全一致。 |

## 這台 PC 的結果（Windows）

數字是所有請求加總的生成 tok/s，4 次的中位數。

| 步驟 | 1 個請求 程式碼 | 1 個請求 文章 A | 1 個請求 文章 B | 2 個請求 混合 | 4 個請求 程式碼 | 4 個請求 混合 |
|---|---|---|---|---|---|---|
| S：官方 b13023，KV f16 | 129.9 | 130.7 | 129.5 | 91.6 [1] | 288.0 | 282.9 |
| K：+ KV q5_0、embed table 放 CPU、unified KV | 128.6 | 129.8 | 128.8 | 203.3 | 286.7 | 280.5 |
| D：K + DFlash2 draft model | 172.8 | 126.8 | 106.1 | 166.9 | 206.2 | 167.3 |
| N：我們的 build，不用 draft model | 128.8 | 129.7 | 129.2 | 203.4 | 285.8 | 279.8 |
| B：我們的 build（patch 0003-0005）+ `--spec-busy-max 2` | 203.3 | 156.8 | 121.3 | 202.4 | 266.6 | 263.9 |
| Q：我們的 build（patch 0003-0006）+ `--spec-draft-n-max 4 --spec-busy-max 4` | 199.1 | 137.4 | 102.4 | 170.1 | 270.9 | 183.2 |
| **P（目前上線設定）**：我們的 build（patch 0003-0006）+ `--spec-busy-max 2` | **205.3** | **156.0** | **120.7** | **200.9** | **277.4** | **278.1** |

[1] 官方版用 KV f16、同時 2 個請求時，4 次都只有 90.6 到 92.7 tok/s。換成 unified KV（K 列）就有 203。原因還沒查。

各項改動的效果：

- **KV q5_0 + embed table 放 CPU**：省 VRAM，速度不變。16 GB 才放得下 draft model 和 4 個 98304 context 的 slot。
- **DFlash2 draft model**（官方版就有）：單一程式碼請求快 33 %。但 4 個請求時會慢 28 % 到 41 %，因為 draft 會吃掉其他請求要用的 GPU 時間。
- **Patch 0004**（上游 PR 33695）：補上 draft model 需要的特徵。加了之後，程式碼的 draft 接受率從 0.63（官方版）升到 0.84。
- **Patch 0005，`--spec-busy-max 2`**：同時有超過 2 個 slot 在忙，就不做 draft。
- **Patch 0006，per-lane draft 開關**：不做 draft 的 slot 也跳過 draft 特徵擷取，4 個請求時多拿回 11 到 14 tok/s。
- 文章的 draft 接受率低（文章 B 只有 0.29），這時開 draft 反而比不開慢 7 %。
- **一次 draft 4 個 token、4 個 slot 都 draft（Q 列）**：比 P 列慢 2 % 到 34 %。每個 draft token 的接受率變低（程式碼從 0.84 掉到 0.78，文章 B 從 0.29 掉到 0.23）。同時 3、4 個請求時，多出來的 draft 工作會吃掉其他請求的 GPU 時間。

我們的 build 不開 draft model（N）時，速度和官方版（K）一樣。所以加速來自 patch，跟編譯器無關。

### Draft 設定 sweep（2026-12-17）

負載和上表相同，取 4 次的中位數，全部用我們的 build（patch 0003-0006）。n = `--spec-draft-n-max`，b = `--spec-busy-max`，p = `--spec-draft-p-min`（預設 0）。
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

[3] R 列是另一次量測的結果，那次的 P 列是 205.9、156.2、120.7、198.7、241.5、272.2、273.0。

- 沒有任何設定在所有負載下都比上線設定快。
- 3、4 個請求時，E、H、I、J、P 這幾列彼此差不到 3 %，在每次量測的誤差範圍內。
- 有 3、4 個 slot 在忙還繼續 draft 的設定（F、R、A、G），在這些負載下會慢 15 % 到 43 %。
- F 列（b3）在 2 個混合請求時快 7 %（211.2 比 197.6），原因還沒查。
- Draft 長度 2（A、J）：單一程式碼請求慢 13 % 到 14 %。長度 4、5（E、I）：程式碼慢 4 %，文章慢 12 % 到 23 %。
- `--spec-draft-p-min 0.5`（G、H）：程式碼慢 8 %，文章慢 21 % 到 23 %。預設值 0 最好。

### llama-bench，同一個模型

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| 官方 b13023 | f16 | 2189.1 [2] | 3560.2 | 136.5 |
| 官方 b13023 | q5_0 | 3708.5 | 3645.5 | 143.4 |
| 我們的 | f16 | 3772.3 | 3864.2 | 146.7 |
| 我們的 | q5_0 | 3714.1 | 3650.9 | 144.7 |

`-fa 1 -ngl 99 -r 5`。[2] 到目前為止每次都偏低（2026-12-13 測的是 2199.7 和 2161.1）。原因還沒查。

## 品質：2-bit 量化的代價

資料來源：[Unsloth Qwen4 表格](https://unsloth.ai/docs/models/qwen4)（[unsloth_quants.csv](results/quality/unsloth_quants.csv)）、第三方 [ISTA IQ2_S GGUF](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)（[ista_iq2s_delta.csv](results/quality/ista_iq2s_delta.csv)）、我們的 `k9` `llama-perplexity` 實測（[k9_kld.csv](results/quality/k9_kld.csv)：對 `UD-Q8_K_XL`，wikitext-2，80 × 512），以及階梯測速的 SHA 記錄（[output_sha.csv](results/quality/output_sha.csv)，2026-12-13 和 2026-12-17 的 512-token greedy 輸出）。

![平均 KLD 與 top-1 一致率對 shard 1 大小](docs/img/quality-kld-vs-size.png)

16 GB 顯卡扣掉 4 × 98K KV 和 DFlash2 後，剛好放得下 `UD-IQ2_XXS`（shard 1 為 11.9 GB，engram table 放 CPU/RAM）。在 Unsloth 公布的 21 個 UD 量化比較表中，`UD-IQ2_XXS` 對 BF16 的平均 KLD 為 0.1935、top-1 一致率 84.0 %（接近原版的 `UD-Q8_K_XL` 為 0.0171 和 95.5 %）。

![相對 BF16 的分數差距與第三方 ISTA IQ2_S 比較](docs/img/quality-delta-to-og.png)

`UD-IQ2_XXS` 的準確率為 93.6 %，比 BF16（95.3 %）低 1.8 分。BFCL 相對 `UD-Q8_K_XL` 差 -1.0 分，但 95 % 信賴區間落在 -4.0 到 +2.0 之間，橫跨 0。右圖是第三方另一個 2-bit 量化（ISTA `IQ2_S` 對 BF16）的分數差距，僅供對照，不能直接和 `UD-IQ2_XXS` 混在一起看。

![我們的 k9 實測與 Unsloth 表格對照，以及 UD-IQ2_XXS 長尾分布](docs/img/quality-our-check.png)

我們用 `k9` 實測的四個量化，排序和 Unsloth 完全一樣。因為測試語料和參考模型不同，我們的 KLD（對 `UD-Q8_K_XL`，wikitext-2）都是 Unsloth 的 1.25–1.30 倍，兩者不能放在同一條軸上比絕對值。`UD-IQ2_XXS` 的誤差有明顯長尾：中位數 0.110、平均 0.242、p99 高達 2.30。

![各階梯步驟的 greedy 輸出 SHA 前綴矩陣](docs/img/quality-same-output.png)

只要 KV 格式和 draft 模式相同，我們的 build 在 4/4 個 prompt 上都會產生跟官方版完全一樣的 512-token greedy 輸出（`K = N`，`D = B = P = Q`）。2026-12-13 和 2026-12-17 兩天重跑的結果也完全一致。

## Linux 和 Windows 比較

這台 PC 只跑 Windows。Linux 那一列是別人用 RX 9070 XT 測的。
每一列都是 llama.cpp 的標準 Vulkan 測試：Llama 2 7B Q4_0，`llama-bench -fa 1`。

![Linux 和 Windows 比較，Llama 2 7B Q4_0](docs/img/linux-vs-windows.png)

| 系統 | OS | Build | pp512 | tg128 | 來源 |
|---|---|---|---|---|---|
| RX 9070 XT，這台 PC | Windows 11 | b13023，Vulkan | 4618.70 | 151.76 | 本 repo，[std7b-raw.txt](results/2026-12-13/std7b-raw.txt) |
| RX 9070 XT，daniandtheweb | Linux（RADV） | Vulkan | 6544.69 | 143.74 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879)，2026-12-01 |
| Radeon AI PRO R9700，KaiFelixBennett | Windows 11 | b12170，Vulkan | 4484.09 | 131.16 | [llama.cpp discussion 10879](https://github.com/ggml-org/llama.cpp/discussions/10879) |

處理 prompt（pp512）時，Linux RADV 快 42 %。生成（tg128）則是這台 PC 比 Linux 那列快 6 %。
各列的驅動、build、測試日期和 GPU 調校都不同，只能看出大概範圍，不算對照實驗。
關掉 flash attention 時，這台 PC 是 pp512 4365.78、tg128 146.48。

## 我們的改動

patch 放在 [patches/](patches/README.md)，每個 patch 都註明上游來源。
0001 和 0002 是實驗用的，所有數據都沒用到這兩個 patch。

## 自己重跑

1. 編譯我們的 server：步驟見 [patches/README.md](patches/README.md)。
2. 跑測速階梯（大約 35 分鐘；用 `--cells` 選要跑哪幾列，預設 `SKDNBPQ`）：
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. 畫圖：`python plots/plot_bench.py results/NEW`。

prompt 放在 [bench/prompts.json](bench/prompts.json)。

## 限制

- 只有一台 PC、一張 GPU。所有數據都是用同一組 GPU 調校測的：電壓 -60 mV、功耗上限 -30 %、VRAM 2800 MHz fast timing。
- 官方 release 用 Clang 編譯，我們的 build 用 MSVC 19.44。
- 開 draft model 時，速度要看內容：程式碼的 draft 接受率高，文章低。
- 每個請求都是 temperature 0、512 token。回答更長或有取樣時，數字可能會變。
- 之前 2026-12-13 那一輪（[results/2026-12-13](results/2026-12-13)，S 到 P 列）跟這一輪差不到 6 %。2026-12-17 上午也跑過一輪，每一列都慢了約 30 %，所以沒採用。那時 Windows 桌面合成器（dwm）占了 2.4 GB VRAM，server 有一部分記憶體被擠到共用的系統記憶體。

## 其他內容

`local_agent.py` 是搭配這個 server 使用的 coding agent harness。它在 10 個私人任務上的通過率只是 smoke test，不能拿來當 benchmark 比。
詳見 [docs/harness.md](docs/harness.md)。

## 授權

MIT，見 `LICENSE`。從上游 PR 拿來的 patch，都保留原作者署名。
