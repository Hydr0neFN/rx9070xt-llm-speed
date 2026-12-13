[English](README.md) · **繁體中文**

# local-agent

local-agent 讓 [OpenCode](https://opencode.ai) 寫程式 agent 接本機 LLM，在 repo 的拋棄式副本上做事，做完再跑檢查、稽核有沒有寫到範圍外的檔案。

## 一覽

| | |
|---|---|
| 問題 | 本機模型寫草稿不花錢，但 agent 可能動到任務範圍外的檔案；跑到一半被切掉的 run，程式其實寫完了，看起來卻像失敗。 |
| 做了什麼 | 包住 `opencode run` 的 Python 執行器：拋棄式 git 工作副本、shell 白名單、檢查指令、寫入稽核、被 timeout 砍掉的 run 會再檢查一次（rescue），還有批次模式（`bakeoff`）。 |
| 成果 | 10 題私有寫程式題過 9 題（7 題全過、2 題接近全過），總共 2013 秒；模型是 Qwen4-35B-A3B IQ2_XXS，單張 RX 9070 XT。同一個模型在下面的 harness 修正之前只過 3 題。 |
| 技術 | Python 3.10+（只用標準函式庫）、OpenCode CLI、llama.cpp `llama-server`（Vulkan）、Windows 11 |
| 狀態 | 持續開發中（2026-12）。 |

## 運作方式

```
 task.md + --src repo
        |
        v
 [copy] ---> scratch/work  (git baseline, protected files saved)
        |
        v
 [opencode run] <--> llama-server (OpenAI-compatible, local GPU)
        |   shell allowlist, step cap, timeout, stop after first green test
        v
 [check] --check command + optional verify.py
        |
        v
 [audit] files written since start outside scratch
        |
        v
 result.json: status, check tail, denied commands, escapes, patch
```

工作副本用完就丟。patch 要自己看過再套。
設定 `LOCAL_AGENT_LOWIL=1` 時，agent 以 Low integrity level 執行，scratch 目錄以外的寫入由 Windows 直接擋掉。

## 通過率是怎麼拉上來的

測試集是 10 題私有寫程式題，每題都有公開測試和隱藏測試。
「接近全過」的定義：run 正常結束、公開測試全過、隱藏測試至少過 90 %。

| 步驟 | 改了什麼 | 通過（全過 + 接近） | 總時間 |
|---|---|---|---|
| 起點 | 輸出上限 3000 tokens | 3 / 10 | |
| 1 | 輸出上限 16384、context 65536 | 6 / 10（嚴格評分） | |
| 2 | compaction 預留摘要空間，做摘要時關掉 thinking | 10 / 10（6 + 4） | 4123 s |
| 3 | 第一次測試全綠後很快停下（目前預設） | 9 / 10（7 + 2） | 2013 s |

這幾步之間模型檔都沒換。一開始會失敗，是因為回應被輸出上限截斷，compaction 摘要也沒有空間寫完。
第 3 步少了一題接近全過，換來總時間減半。

## 速度

執行器連的 server，單一串流的 decode 速度如下：

| 環境 | 模型、量化 | tok/s |
|---|---|---|
| 本專案：RX 9070 XT 16 GB、Vulkan、開 draft model | Qwen4-35B-A3B IQ2_XXS | 218 |
| Radeon AI PRO R9700（同一顆 RDNA4 晶片，32 GB）、Vulkan、沒有 draft [1] | Qwen3-30B-A3B Q4_K_M | 183.5 |
| RTX 5090、CUDA、開 MTP [2] | Qwen4-35B-A3B UD-IQ4_NL | 198 到 239 |

各列的量化和模型不同，數字只能當大概參考，沒辦法拿來排名。2-bit 量化每個 token 讀的資料量比 4-bit 少。

[1] https://github.com/ggml-org/llama.cpp/discussions/19890
[2] https://akitaonrails.com/en/2026/12/04/llm-open-source-benchmark-qwen-4-35b-the-new-champion/

## 建置與執行

需求：Windows 10 或 11、Python 3.10+、Git、OpenCode CLI（`npm install -g opencode-ai`，或設定 `OPENCODE_BIN`），以及 `llama-server` 這類 OpenAI 相容 server。

```
python local_agent.py run --no-lq --endpoint http://127.0.0.1:8080/v1 \
    --src path/to/repo --prompt-file task.md --job demo \
    --check "python -m pytest -q"
```

`run` 的其他選項：`--setup`、`--verify`、`--results-dir`、`--protect`（job 不能改的檔案）、`--scratch-root`、`--keep`、`--timeout`（秒，預設 900）。
`print-config --port N` 會印出 OpenCode 設定。`bakeoff --jobs DIR --results-dir DIR` 會跑每個 `DIR/*/job.json`，寫出 `bakeoff.json` 和 `bakeoff.md`。

沒加 `--no-lq` 時，執行器會從 `LQ_BIN` 或腳本目錄載入選用的 `lq_common`、`lq_queue`、`lq_server` 模組，用來啟動本機 server 和排隊。這些模組不在這個 repo 裡。

測試：

```
python -m pytest -q -p no:cacheprovider tests
```

## 設定

| 變數 | 作用 |
|---|---|
| `LOCAL_AGENT_LOWIL=1` | agent 以 Low integrity level 執行（見 `run --help`） |
| `LOCAL_AGENT_MAX_STEPS` | 每個 job 的模型步數上限（預設 40） |
| `LOCAL_AGENT_OPTS` | 額外模型選項，JSON 物件 |
| `LOCAL_AGENT_OC_FIX=0` | 關掉 compaction 設定 |
| `LOCAL_AGENT_RESCUE=0` | 關掉 rescue：被 timeout 切掉的 run 不再檢查 |
| `LOCAL_AGENT_WATCH` | 稽核根目錄，用 `os.pathsep` 分隔（取代預設值） |
| `LOCAL_AGENT_AUDIT_EXCLUDE` | 稽核額外略過的路徑 |
| `LOCAL_AGENT_LOG`、`LOCAL_AGENT_APPROVALS` | log 和核准紀錄檔的路徑 |
| `OPENCODE_BIN` | OpenCode 執行檔路徑 |

機器專屬設定放在腳本旁邊的 `local_agent.site.json`（選用，範例見 `local_agent.site.example.json`）：`scratch_root`、`watch_roots`、`always_check`、`app_writer_globs`。
不認得的 key 或格式錯的值會直接報錯。run 期間 site 檔被改、被刪或被換成連結，稽核都會記下來。

## 限制與未解項目

- shell 白名單和寫入稽核只多一層防線，算不上沙箱。agent 自己寫的腳本可以執行任何程式碼。真正擋得住的是 Low integrity level 模式。
- 稽核比對的是修改時間。在稽核路徑下建 junction，或把檔案時間改回去，都可能漏掉。
- 這個通過率只是 10 題私有題跑出來的結果，不能跟 SWE-bench 或 Aider polyglot 的分數比。
- `run` 和 `bakeoff` 只支援 Windows。

## 授權

MIT，見 `LICENSE`。
