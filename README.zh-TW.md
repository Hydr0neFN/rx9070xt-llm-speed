[English](README.md) · **繁體中文**

# rx9070xt-llm-speed

這個 repo 記錄 llama.cpp 在一張 AMD Radeon RX 9070 XT（16 GB）上的速度，環境是 Windows 11 + Vulkan。
從官方 release 開始，每一步只加一項改動，看速度怎麼變。
patch、原始數據、測速腳本和畫圖腳本都放在這裡。

**結果（Qwen4-35B-A3B IQ2_XXS，每次生成 512 token，temperature 0）：**

- 單一請求：官方版 129 tok/s，換成我們的 build 和設定，就是 201 tok/s（+56 %）。
- 4 個請求同時跑：官方版 271 tok/s，我們的是 266 tok/s（-2 %）。
  只加 draft model 的話，4 個請求時會慢 16 %；我們的 per-lane draft 開關把這段損失幾乎都補回來了。

![速度階梯：官方 llama.cpp 到我們的 build](docs/img/ladder.png)

**2026-12-17 更新：** 實際使用的設定改成一次 draft 4 個 token，4 個請求時也繼續 draft（`--spec-draft-n-max 4 --spec-busy-max 4`）。同一個 build、同一輪測試裡，比 P 列快 +4 % 到 +45 %。上面的階梯圖是 2026-12-13 測的。細節見[2026-12-17 更新](#2026-12-17-更新draft-長度改成-44-個請求時也繼續-draft)。

![P 列對 Q 列，2026-12-17](docs/img/draft4.png)

## 概要

| | |
|---|---|
| GPU | AMD Radeon RX 9070 XT 16 GB（RDNA4），Windows 11，Vulkan |
| 官方版 | llama.cpp release b13023（commit `7258196bf`），官方 Windows Vulkan build |
| 我們的版本 | 同一個 commit 加上 [patch](patches/README.md) 0003-0006，用 MSVC 編譯 |
| 模型 | Qwen4-35B-A3B IQ2_XXS；draft model 是 Qwen4 用的 DFlash2（`--spec-draft-n-max 3`；2026-12-17 起改成 4，見下方更新） |
| 測法 | `llama-server`，`-np 4`，context 98304。8 種負載，正序、反序各跑一輪，每輪重複 2 次，所以每個數字 n = 4。取所有請求加總 tok/s 的中位數。 |
| 數據 | [results/2026-12-13](results/2026-12-13)（原始 JSONL、server 參數、llama-bench 輸出） |

## 這台 PC 的結果（Windows）

數字是所有請求加總的生成 tok/s，4 次的中位數。

| 步驟 | 1 個請求 程式碼 | 1 個請求 文章 A | 1 個請求 文章 B | 2 個請求 混合 | 4 個請求 程式碼 | 4 個請求 混合 |
|---|---|---|---|---|---|---|
| S：官方 b13023，KV f16 | 128.7 | 128.0 | 127.7 | 93.6 [1] | 271.2 | 266.2 |
| K：+ KV q5_0、embed table 放 CPU、unified KV | 129.8 | 130.7 | 131.2 | 206.9 | 276.2 | 272.6 |
| D：K + DFlash2 draft model | 169.8 | 123.8 | 102.8 | 166.1 | 226.8 | 176.2 |
| N：我們的 build，不用 draft model | 130.6 | 130.3 | 128.7 | 206.1 | 276.1 | 269.9 |
| B：我們的 build（patch 0003-0005）+ `--spec-busy-max 2` | 204.2 | 151.1 | 117.0 | 196.9 | 255.6 | 254.8 |
| P：我們的 build（patch 0003-0006），2026-12-16 前實際使用的設定 | **200.8** | **151.4** | 116.6 | **197.0** | **266.3** | **266.0** |

[1] 這格的數字很分散，4 次分別是 94.9、92.3、84.5、200.4 tok/s。

各項改動的效果：

- **KV q5_0 + embed table 放 CPU**：省 VRAM，速度不變。16 GB 才放得下 draft model 和 4 個 98304 context 的 slot。
- **DFlash2 draft model**（官方版就有）：單一程式碼請求快 32 %。但 4 個請求時會慢 16 % 到 34 %，因為 draft 會吃掉其他請求要用的 GPU 時間。
- **Patch 0004**（上游 PR 33695）：補上 draft model 需要的特徵。加了之後，程式碼的 draft 接受率從 0.63（官方版）升到 0.84。
- **Patch 0005，`--spec-busy-max 2`**：同時有超過 2 個 slot 在忙，就不做 draft。
- **Patch 0006，per-lane draft 開關**：不做 draft 的 slot 也跳過 draft 特徵擷取，4 個請求時再拿回最後 10 tok/s。
- 文章的 draft 接受率低（文章 B 只有 0.29），這時開 draft 反而比不開慢 9 %。

我們的 build 不開 draft model（N）時，速度和官方版（K）一樣。所以加速來自 patch，跟編譯器無關。

### llama-bench，同一個模型

| Build | KV | pp512 | pp4096 | tg128 |
|---|---|---|---|---|
| 官方 b13023 | f16 | 2199.7 [2] | 3546.2 | 133.7 |
| 官方 b13023 | q5_0 | 3676.9 | 3625.2 | 140.3 |
| 我們的 | f16 | 3752.2 | 3834.2 | 143.5 |
| 我們的 | q5_0 | 3687.4 | 3630.2 | 141.4 |

`-fa 1 -ngl 99 -r 5`。[2] 分開跑兩次都偏低（第二次是 2161.1），原因還沒查。

## 2026-12-17 更新：draft 長度改成 4，4 個請求時也繼續 draft

2026-12-17 起實際使用的設定改成 `--spec-draft-n-max 4 --spec-busy-max 4`（Q 列）。
P 列是之前的設定（`--spec-draft-n-max 3 --spec-busy-max 2`）。
build 跟上表的 P 列相同（commit `dee56a46e`，patch 0003-0006），測法也相同，兩列在同一輪裡測完。
指令：`python bench/ladder.py ... --cells PQ --skip-bench`。數據：[results/2026-12-17](results/2026-12-17)。

| 負載 | P tok/s | Q tok/s | 變化 | draft 接受率 P / Q |
|---|---|---|---|---|
| 1 個請求 程式碼（c1） | 140.1 | 155.4 | +11 % | 0.84 / 0.78 |
| 1 個請求 程式碼（c3） | 139.1 | 164.2 | +18 % | 0.78 / 0.75 |
| 1 個請求 文章 A | 109.9 | 117.7 | +7 % | 0.50 / 0.41 |
| 1 個請求 文章 B | 84.8 | 92.6 | +9 % | 0.29 / 0.23 |
| 2 個請求 混合 | 133.9 | 154.2 | +15 % | 0.59 / 0.54 |
| 3 個請求 混合 | 138.1 | 176.2 | +28 % | 不 draft / 0.54 |
| 4 個請求 程式碼 | 140.7 | 203.3 | +45 % | 不 draft / 0.66 |
| 4 個請求 混合 | 140.8 | 147.0 | +4 % | 不 draft / 0.43 |

- 8 種負載 Q 都比較快。3、4 個請求時差最多：busy-max 設成 4，每個 slot 都會繼續 draft。
- 一次 draft 4 個 token，接受率會低一點，但每一步產出的 token 比較多。
- **限制：** 這天整台 PC 都比 2026-12-13 慢。P 列 1 個程式碼請求只有 140 tok/s，上表是 201。
  llama-bench tg128（我們的 build，KV q5_0）是 129.6，上次是 141.4，原因還沒查到。
  測的時候 Windows 桌面合成器（dwm）占了 2.4 GB VRAM。P、Q 兩列只能互相比，不要拿去跟 2026-12-13 的表比。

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
2. 跑測速階梯（大約 30 分鐘）：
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

## 其他內容

`local_agent.py` 是搭配這個 server 使用的 coding agent harness。它在 10 個私人任務上的通過率只是 smoke test，不能拿來當 benchmark 比。
詳見 [docs/harness.md](docs/harness.md)。

## 授權

MIT，見 `LICENSE`。從上游 PR 拿來的 patch，都保留原作者署名。
