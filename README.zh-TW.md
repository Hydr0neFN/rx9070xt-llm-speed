[English](README.md) · **繁體中文**

# rx9070xt-llm-speed

一張 RX 9070 XT（16 GB）在 Windows 上用 llama.cpp + Vulkan 跑 35B 模型，到底能跑多快？
官方版處理單一請求是每秒 130 個 token，加上 draft model 和幾個 server patch 之後是 205（+58 %）。
4 個請求同時跑時還是略輸一點：寫程式的負載，官方版 288，我的版本 277（-4 %）。
能追到這麼近已經不容易，因為只加 draft model 的話，4 個請求會比官方版慢 28 % 到 41 %。

![速度階梯：單一請求時官方 llama.cpp 130 tok/s，上線設定 205](docs/img/speed-ladder.png)

*灰色是官方 release（深灰是同一個執行檔換設定），橘色是我們的 build。Qwen4-35B-A3B IQ2_XXS，每次生成 512 token，temperature 0，2026-12-17 量測。*

## draft model 幫得了一個請求，卻拖累四個

draft model 是個小模型，先猜接下來幾個 token，大模型再一次驗完。猜中的話，算一次就拿到好幾個 token。
猜錯，或 GPU 正忙著處理其他請求，這些工就全是白做的。

所以我加了兩個 server patch，決定什麼時候該 draft：

```mermaid
flowchart TD
  R["某個請求要生成下一批 token"] --> B{"同時超過 2 個請求在忙？"}
  B -->|否| D["draft 3 個 token，一次驗完"]
  B -->|"是（patch 0005）"| N["不開始新的 draft"]
  N --> F["draft model 要用的特徵也不擷取（patch 0006）"]
```

- **Patch 0005（`--spec-busy-max 2`）**：超過 2 個請求在忙就停止 draft。4 個請求時掉的速度大部分靠它救回來：程式碼從 206 回到 267 tok/s，程式碼加文章混合從 167 回到 264。
- **Patch 0006（每個請求各自的 draft 開關）**：不做 draft 的請求，連 draft model 要用的特徵擷取也跳過。4 個請求時再多 11 到 14 tok/s。
- **Patch 0004**（[上游 PR 33695](patches/README.md)）：補上 DFlash2 draft model 需要的特徵。程式碼的 draft 接受率在我們的 build 是 0.84，官方版是 0.63。

4 個請求時，光是載入 draft model 還是有代價：最後的設定比完全不載入的版本（N 列）最多慢 3 %。
文章很難猜（其中一個 prompt 的接受率只有 0.29），那種情況開 draft 反而比不開慢 7 %。
受益最大的是單一程式碼請求：就算用官方版，加 draft model 也快 33 %。

## 每一步的數字

所有請求加總的生成 tok/s，取 4 次的中位數。「上線設定」指的是量測當天實際在用的設定。

| 步驟 | 1 個請求 程式碼 | 1 個請求 文章 A | 1 個請求 文章 B | 2 個請求 混合 | 4 個請求 程式碼 | 4 個請求 混合 |
|---|---|---|---|---|---|---|
| S：官方 b13023，KV f16 | 129.9 | 130.7 | 129.5 | 91.6 [1] | 288.0 | 282.9 |
| K：+ KV q5_0、embed table 放 CPU、unified KV | 128.6 | 129.8 | 128.8 | 203.3 | 286.7 | 280.5 |
| D：K + DFlash2 draft model | 172.8 | 126.8 | 106.1 | 166.9 | 206.2 | 167.3 |
| N：我們的 build，不用 draft model | 128.8 | 129.7 | 129.2 | 203.4 | 285.8 | 279.8 |
| B：我們的 build（patch 0003-0005）+ `--spec-busy-max 2` | 203.3 | 156.8 | 121.3 | 202.4 | 266.6 | 263.9 |
| Q：我們的 build（patch 0003-0006），draft 長度 4、busy-max 4 | 199.1 | 137.4 | 102.4 | 170.1 | 270.9 | 183.2 |
| **P，上線設定**：我們的 build（patch 0003-0006）+ `--spec-busy-max 2` | **205.3** | **156.0** | **120.7** | **200.9** | **277.4** | **278.1** |

[1] 官方版用 KV f16、同時跑 2 個請求時，4 次都只落在 90.6 到 92.7 tok/s。換成 unified KV（K 列）就有 203。原因還沒查。

- **KV q5_0 加上 embedding table 放 CPU**：省下 VRAM，速度不掉。16 GB 因此裝得下 draft model，再加一個 4 個 slot 共用的 98304 token context 池。
- **N 列和 K 列一樣快**，可見加速來自 patch，跟編譯器無關。
- **Q 列原本看起來很有希望**（一次 draft 更長、4 個請求時也照樣 draft），實測 8 種負載全部輸給 P 列，慢 2 % 到 34 %。每個 draft token 的接受率下降（程式碼從 0.84 掉到 0.78，文章從 0.29 掉到 0.23）。拿 coding agent 的工作實測，1 個工作時慢 4 %，2 個工作時慢 7 %，4 個工作時快 2 %。
- **另外掃過 8 種 draft 設定**，沒有一種能在所有負載都贏過 P 列。完整表格和 `llama-bench` 數字在 [docs/sweep.zh-TW.md](docs/sweep.zh-TW.md)。

量測方式：

- GPU：RX 9070 XT 16 GB（RDNA4），Windows 11，Vulkan。
- 官方版：llama.cpp release b13023（commit `7258196bf`），官方下載的 Windows Vulkan 版。
- 我們的版本：同一個 commit 加上 [patch](patches/README.md) 0003-0006，用 MSVC 編譯。0001 和 0002 是實驗用的，一律不開。
- 模型：Qwen4-35B-A3B IQ2_XXS，draft model 用 Qwen4 專用的 DFlash2（`--spec-draft-n-max 3`，Q 列用 4）。
- `llama-server -np 4`，context 98304。8 種負載，正序、反序各跑一輪，每輪重複 2 次，所以每個數字 n = 4。
- 原始 JSONL、server 參數和 `llama-bench` 輸出：[results/2026-12-17](results/2026-12-17)。

## 為什麼用 2-bit 量化

16 GB 顯卡要同時裝下權重、KV cache 和 draft model。`UD-IQ2_XXS`（GPU 上 11.9 GB）三樣都放得下，engram（Qwen4 的 n-gram embedding table）留在 CPU 和 RAM。
換大一點的量化檔，部分 expert 就得搬到 CPU，吞吐量跟著掉。

![36 道 agent 任務：UD-IQ2_XXS 每小時 283 題，UD-Q4_K_XL 43 題，通過率相近](docs/img/quality-speed-vs-quality.png)

| quant | ncmoe（放在 CPU 的 expert 層數） | c1 通過（滿分 36） | c4 通過（滿分 36） | c1 中位數秒數/題 | c1 題/小時 | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

任務是 36 道不公開的 agent 題目，跑 2 輪（兩輪都列出），同時 1 個請求（c1）或 4 個（c4）。資料：[task_run.csv](results/quality/task_run.csv)、[llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv)。
`UD-IQ2_XXS` 每小時完成的 c1 題數是 `UD-Q4_K_XL` 的 6.6 倍（283 對 43），通過數差不多（72 次裡 59 對 56）。

代價是品質。Unsloth 公布的表格以原始 BF16 模型為基準，`UD-IQ2_XXS` 的平均 KL divergence 是 0.1935（token 機率分布偏掉多少，0 代表完全相同），首選 token 一致的比例是 84.0 %，準確率低 1.8 分。
相關圖表、static 量化比較和我們自己的驗證放在 [docs/quality.zh-TW.md](docs/quality.zh-TW.md)。

## patch 會改變回答嗎？

KV 格式和 draft 模式相同時，我們的 build 在 4 個 prompt 上產生的 512-token greedy 輸出和官方版一字不差（`K = N`，`D = B = P = Q`），兩次量測日都是如此。
細節和 KLD 檢查見 [docs/quality.zh-TW.md](docs/quality.zh-TW.md#patch-一致性)。

## 跟 Linux 比

這台 PC 只跑 Windows，Linux 那筆數據是別人用他的 RX 9070 XT 跑的。大家跑的都是 llama.cpp 的標準測試（Llama 2 7B Q4_0，`llama-bench -fa 1`）。

![標準 llama-bench 測試：Linux 處理 prompt 較快，這台 Windows PC 生成略快](docs/img/linux-vs-windows.png)

Linux（RADV）處理 prompt（pp512）快 42 %，生成（tg128）則是這台 PC 快 6 %。驅動、build、日期、GPU 調校全都不同，當成大致範圍看就好，不算嚴格對照。
數字和出處見 [docs/sweep.zh-TW.md](docs/sweep.zh-TW.md#linux-和-windows)。

## 自己重跑

1. 編譯我們的 server：看 [patches/README.md](patches/README.md)。
2. 跑測速階梯（約 35 分鐘；`--cells` 選要跑哪些列，預設 `SKDNBPQ`）：
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --model QWEN4.gguf --draft DFLASH2.gguf --out results/NEW --no-guard
   ```
3. 畫圖：`python plots/plot_bench.py results/NEW`，品質圖用 `python plots/plot_quality.py`。

prompt 放在 [bench/prompts.json](bench/prompts.json)。

## 限制

- 只有一台 PC、一張卡。所有數據都用同一組 GPU 調校：電壓 -60 mV、功耗上限 -30 %、VRAM 2800 MHz fast timing。
- 官方 release 用 Clang 編譯，我們的 build 用 MSVC 19.44。
- draft 能快多少要看內容，程式碼好猜，文章難猜。
- 測試都是 temperature 0、每個請求 512 token。輸出更長或開取樣，數字可能不同。
- 前一輪（[results/2026-12-13](results/2026-12-13)，S 到 P 列）和這次相差在 9 % 以內。2026-12-17 上午那一輪每一列都慢約 30 %，所以不列入：當時 Windows 桌面合成器（dwm）占了 2.4 GB VRAM，server 有一部分記憶體被擠到共用系統記憶體。

## 這個 repo 還有什麼

`local_agent.py` 是搭配這個 server 用的 coding agent 執行器。它在 10 個不公開任務上的通過率只能當 smoke test：[docs/harness.md](docs/harness.md)。

## 授權

MIT，詳見 `LICENSE`。從上游 PR 拿來的 patch 保留原作者署名。
