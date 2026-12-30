[English](README.md) · **繁體中文**

# rx9070xt-llm-speed

一張 RX 9070 XT（16 GB）在 Windows 上用 llama.cpp + Vulkan 跑 35B 模型，到底能跑多快？
官方版（b13023）一次只跑一個寫程式的請求時是 125.8 tok/s，修改一個 50 行 Python 檔案時是 115.6 / 190.3 tok/s（1 / 2 個請求）。
換上新編譯版（[patches/kit6](patches/README.md)）、公開版 DFlash2 draft model 和 n-gram draft（M 列）後，程式碼來到 221.4 tok/s（+76 %），改碼則有 332.9 / 486.5 tok/s（+188 % / +156 %）。
我實際在跑的 L 列則是換成自己微調的 K18 draft model（不公開）。但在這組測試題目上，M 和 L 的差距落在誤差範圍內，所以你用 M 就能重現一樣的速度。

![2026-12-25 改碼速度：官方版 116 與 190 tok/s，M 列 333 與 486，L 列 336 與 489](docs/img/long-edit.png)

![2026-12-25 速度階梯：六種負載下的 S、P、M 長條與 L 標記](docs/img/speed-ladder.png)

*灰色是官方 b13023，淺橘是我 2026-12-17 的上線版本（P 列），橘色是新的公開版 drafter 設定（M 列），黑色短線標記 L 列（私有 K18）。Qwen4-35B-A3B IQ2_XXS，temperature 0，生成 512 token（改碼上限 1600），2026-12-25 實測。*

## 直接複製 server 指令（M 列，PowerShell）

```powershell
$env:GGML_VK_SUBALLOCATION_BLOCK_SIZE = "268435456"
.\llama-server.exe -m QWEN4.gguf -ngl 99 -np 4 -c 163840 -fa on -ctk q5_0 -ctv q5_0 -kvu --jinja --reasoning auto --lazy-mode on --load-mode none -ot per_layer_token_embd=CPU --spec-type draft-dflash2,ngram-mod -md DFLASH2-tap.gguf --spec-draft-n-max 3 --spec-busy-max 2 --spec-ngram-busy-max 2 --spec-ngram-mod-n-match 48 --spec-ngram-mod-n-min 16 --spec-ngram-mod-n-max 64
```

draft model 記得下載**公開的 `-tap` 版**（`dzannotti Qwen4-35B-A3B-DFlash2 Q8_0`），這一版有標 feature layer 名稱。
在新的 llama.cpp 版本上，沒有 feature layer 名稱的 DFlash2 GGUF 一樣載得進去，但程式碼的接受率會從 0.795 掉到 0.656，速度從 221 掉到 186 tok/s（見 [results/2026-12-25](results/2026-12-25) 的 X 列）。

## 2026-12-25 實測結果

表中是所有請求加總起來的生成 tok/s，取中位數（`S`、`M`：n = 4；`P`、`L`：兩輪合計 n = 8）。`edit1` / `edit2` 是請模型把 50 行 Python 檔案裡的某個函式改名，再整段輸出回來，分別測同時 1 個和 2 個請求。

| 列 | 版本 | 1 程式碼 | 1 文章 A | 1 文章 B | 2 混合 | 4 程式碼 | 4 混合 | edit1 | edit2 |
|---|---|---|---|---|---|---|---|---|---|
| S | 官方 b13023，預設參數 | 125.8 | 126.0 | 126.5 | 90.8 | 279.6 | 272.6 | 115.6 | 190.3 |
| P | 2026-12-17 上線版（patch 0003-0006） | 199.4 | 150.1 | 118.2 | 187.8 | 249.1 | 241.6 | 196.1 | 251.4 |
| **M** | **kit6 + 公開 DFlash2（`-tap`）+ n-gram** | **221.4** | **146.6** | **97.5** | **186.1** | **251.9** | **239.7** | **332.9** | **486.5** |
| L | M + 私有 K18（目前上線） | 209.7 | 146.2 | 97.0 | 184.9 | 251.3 | 241.3 | 336.0 | 489.4 |

看這張表要注意幾件事：

- **只有改碼贏過 P 列。** 寫新的程式碼和文章時，L 跟 P 打平，有時還更慢（文章 B：97.0 對 118.2）。
- **4 個請求同時跑時，我們的版本全都比官方版慢 10 % 左右**（程式碼 251 對 280）。
- **每次跑的落差不小。** L 列的 `edit1` 介於 263.8 到 405.2 tok/s 之間。
- **測試條件：** temperature 0，每請求 512 token，改碼上限 1600 token；context 設 163840（P 與 S 為 98304）。

16k prompt 的 prefill 在 163840 context 下約 3000-3200 tok/s，專屬 VRAM 峰值 14.6 GB。
同時開 Chrome 播本機 AV1 影片加 ffmpeg 1080p60 AMF 編碼（模擬看影片＋分享螢幕）時，12-24 上線版在 1-2 個請求的加權速度約 154 tok/s、影片幾乎沒掉幀（只掉 0.05 %）；沒有這些負載時約 157。

## draft 是怎麼運作的

draft model 會先猜接下來幾個 token，大模型再一次驗完。GPU 上已經塞了 3、4 個請求時，再猜下去只會拖慢所有人，所以我們加了 patch，忙碌中的請求一多就不 draft 了：

```mermaid
flowchart TD
  R["某個請求要生成下一批 token"] --> B{"同時超過 2 個請求在忙？"}
  B -->|否| D["draft 3 個 token，一次驗完"]
  B -->|"是（patch 0005 / kit6 0001）"| N["不開始新的 draft"]
  N --> F["draft model 要用的特徵也不擷取"]
```

在 `patches/kit6`（基於上游 `30b3543c9`）中，`0001` 加上 `--spec-busy-max`，`0002`、`0003` 最佳化 RDNA3/4 的 Vulkan mat-vec shader，`0004` 加上 `--spec-ngram-busy-max`，並按 draft 類型分開統計，讓 `ngram-mod` 改碼時能直接沿用原文。
**n-gram draft**（12-24 配對測試，temperature 0.3，6 輪）：採用 match 48 / min 16 / max 64 後，長改碼 **+84.3 % / +77.4 %**，短改碼 **+25.2 % / +29.8 %**（1 / 2 個請求），程式碼（-1.0 % / -0.7 %）、文章（+0.2 % / +0.2 %）、tool call（-0.4 % / +0.1 %）和重跑 agent 實際對話（-0.1 % / -0.4 %）幾乎不動。
**新編譯版＋drafter**（12-22，8 輪配對中位數）：K18 配新版，單一請求時程式碼 +16.6 %、文章 +19.5 %、agent 文字 +13.2 %（2 請求 +4.1 / +4.5 / +12.6 %；4 請求約 -1 %）；換成舊的公開 drafter，單一請求則是 +3.8 / +5.9 / +10.5 %。

## 哪些嘗試沒用

| 做法 | 結果 | 決定 |
|---|---|---|
| n-gram 視窗 24/4/32 與 32/16/32 | 24/4/32 重跑 agent 實際對話 -5.1 % / -6.1 %；32/16/32 為 -0.7 % / -2.3 % | 放棄 |
| `-b 1024` | 長改碼 +0.5 %，2 請求 tool call -5.4 %，只省 41 MB VRAM | 放棄 |
| DFlash2 整個 block 一次 draft（上游 PR 35503） | 改碼 -28.4 %、程式碼 -2.5 %、文章 -2.7 %（drafter 用的是因果注意力，多算那幾列只是白花時間） | 跑一輪就停 |
| `GGML_VK_ENABLE_MEMORY_PRIORITY=1` | 空載 +0.15 %，影音負載下 -0.3 % | 放棄 |
| 影音專用縮小設定（64k ctx、2 slot） | 最多 +0.55 %，4 請求卻 -13 % | 放棄 |
| 少了 feature layer 名稱的 DFlash2 GGUF | 照樣能載入，但程式碼接受率 0.795 -> 0.656，速度 221 -> 186 tok/s | 請用 `-tap` 檔 |

完整表格（包括原本放在這裡的 2026-12-17 階梯表、參數掃描和 `llama-bench` 數據）放在 [docs/sweep.zh-TW.md](docs/sweep.zh-TW.md)。

## 2026-12-30 更新（`llama-bench` 重測）

[`vk-amd-kit`](https://github.com/Hydr0neFN/vk-amd-kit) 的 patch `0005`–`0007` 配 `-ub 1024`，`Qwen4-35B-A3B-UD-IQ2_XXS` 在 RX 9070 XT 上量到：

| 測試 | 未加 patch（`-ub 512`） | 加 patch（`-ub 1024`） | 差距 |
|---|---:|---:|---:|
| `pp512` | 4329.2 | 4634.6 | +7.1 % |
| `pp4096` | 4208.8 | 4718.4 | +12.1 % |
| `tg128` | 151.1 | 150.9 | -0.1 % |

`pp4096` 只把 `-ub` 調成 1024 就有 4499.2，在相同 `-ub` 下 patch 再加 4.9 %。英文版先前寫的 +32 % 有誤：當時拿來比的 stock 值來自該次 session 的第一輪 `llama-bench`（log 只把其中的 `pp512` 標成冷啟動），之後冷測也重現不出來。原始資料在 [results/2026-12-30](results/2026-12-30) 的 `rebench*.jsonl`。

上面指令已拿掉 `GGML_VK_DISABLE_CODEGEN=1`。2026-12-25 表格的 L、M 兩列（和 `results/2026-12-25` 裡的 X 列）是開著這個變數量的；之後在較新的 build（`kit13`）測到它會拖慢 decode，`kit6` 上沒有重測。

## 為什麼用 2-bit 量化

16 GB 顯卡要同時裝下權重、KV cache 和 draft model。`UD-IQ2_XXS`（GPU 上 11.9 GB）三樣都放得下，engram（Qwen4 的 n-gram embedding table）留在 CPU 和 RAM。
換大一點的量化檔，部分 expert 就得搬到 CPU，吞吐量跟著掉。

| quant | ncmoe（放在 CPU 的 expert 層數） | c1 通過（滿分 36） | c4 通過（滿分 36） | c1 中位數秒數/題 | c1 題/小時 | gen tok/s c1 |
|---|---|---|---|---|---|---|
| `UD-IQ2_XXS` | 0 | 28 + 31 | 29 + 31 | 6.9 / 9.3 | 271.1 / 294.2 | 116.3 / 110.1 |
| `UD-IQ2_S` | 2 | 23 + 25 | 29 + 27 | 12.8 / 12.1 | 172.1 / 187.0 | 78.1 / 80.3 |
| `UD-IQ3_XXS` | 10 | 28 + 29 | 27 + 26 | 43.4 / 38.2 | 58.4 / 58.8 | 24.8 / 26.5 |
| `UD-Q4_K_XL` | 20 | 28 + 28 | 28 + 27 | 59.5 / 54.4 | 43.3 / 42.5 | 16.5 / 17.3 |

任務是 36 道不公開的 agent 題目，跑 2 輪（兩輪都列出），同時 1 個請求（c1）或 4 個（c4）。資料：[task_run.csv](results/quality/task_run.csv)、[llama_bench_by_quant.csv](results/quality/llama_bench_by_quant.csv)。
`UD-IQ2_XXS` 每小時完成的 c1 題數是 `UD-Q4_K_XL` 的 6.6 倍（283 對 43），通過數差不多（72 次裡 59 對 56）。

代價是品質會差一點。在 Unsloth 公布的表格中（基準為原始 BF16 模型），`UD-IQ2_XXS` 的平均 KL divergence 是 0.1935，首選 token 一致率 84.0 %，準確率低 1.8 分。
相關圖表、static 量化比較與我們自己的驗證放在 [docs/quality.zh-TW.md](docs/quality.zh-TW.md)。

## patch 和 n-gram 會改變回答嗎？

n-gram draft 的做法本來就不會影響模型能輸出什麼，因為每個 token 都要經過大模型驗證。在 40 道不公開的高難度題目上，新版通過 16 題、舊版 12 題（p = 0.22），沒有證據顯示兩者有差異。
在 2026-12-17 的測試中，拿 4 個 prompt 用 greedy 各生成 512 token，只要 KV 格式和 draft 模式一樣，我們版本的輸出就和官方 b13023 完全相同（`K = N`、`D = B = P = Q`）。細節見 [docs/quality.zh-TW.md](docs/quality.zh-TW.md#patch-一致性)。

## 跟 Linux 比

這台 PC 只跑 Windows，Linux 那筆數據是別人用他的 RX 9070 XT 跑的。兩邊跑的都是 llama.cpp 的標準測試（Llama 2 7B Q4_0，`llama-bench -fa 1`）。

![標準 llama-bench 測試：Linux 處理 prompt 較快，這台 Windows PC 生成略快](docs/img/linux-vs-windows.png)

Linux（RADV）處理 prompt（pp512）快 42 %，生成（tg128）則是這台 PC 快 6 %。驅動、build、日期、GPU 調校全都不一樣，抓個大概就好，不能當成嚴格的對照。
數字和出處見 [docs/sweep.zh-TW.md](docs/sweep.zh-TW.md#linux-和-windows)。

## 自己重跑

1. 編譯 `patches/kit6`（或 P 列用的舊版 0003-0006）：見 [patches/README.md](patches/README.md)。
2. 跑測速階梯（`SPM` 約 20 分鐘）：
   ```
   python bench/ladder.py --stock DIR --ours DIR --specbusy DIR --kit DIR --model QWEN4.gguf --draft DFLASH2.gguf --kit-draft DFLASH2-tap.gguf --cells SPM --skip-bench --out results/NEW --no-guard
   ```
3. 畫圖：`python plots/plot_bench.py results/NEW`（要另外畫舊版結果可加 `results/2026-12-17 --out DIR`）。

prompt 放在 [bench/prompts.json](bench/prompts.json)，改碼範本放在 [bench/edit_source.txt](bench/edit_source.txt)。

## 限制

- 只有一台 PC、一張卡。所有數據都用同一組 GPU 調校：電壓 -60 mV、功耗上限 -30 %、VRAM 2800 MHz fast timing。
- 官方 b13023 用 Clang 編譯，我們的版本用 MSVC 19.44。
- draft 能加速多少很看內容：改碼和寫程式效果好，寫文章就很差。
- 階梯測試為 temperature 0、每請求 512 token（改碼上限 1600）。開取樣或輸出更長時數字會變動；n-gram 配對測試採用 temperature 0.3。
- 較早的測試資料留在 [results/2026-12-13](results/2026-12-13) 與 [results/2026-12-17](results/2026-12-17)。2026-12-17 上午那一輪因為 Windows dwm 占了 2.4 GB VRAM 而未列入。

## 這個 repo 還有什麼

`local_agent.py` 是搭配這個 server 用的 coding agent 執行器。它跑 10 個不公開任務的通過率，只能當 smoke test 看：[docs/harness.md](docs/harness.md)。

## 授權

MIT，詳見 `LICENSE`。從上游 PR 拿來的 patch 保留原作者署名。
