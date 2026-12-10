# M12：委派遙測

> /rgs-pr 的里程碑規格（更新計畫 `docs/rgs/update-plan.md` 的 M12，舊稿編號 M3）。

| 項目 | 內容 |
| :-- | :-- |
| 對應需求 | 更新計畫第 4 節 M12；決策 1、4 的「累積數據後再檢討」 |
| 相依 | M11（堆疊在 `feat/m11-impact-index` 上：同樣改 `rgs.py`、`rgs_common.py`、`review.py`） |
| 分支 | `feat/m12-metrics` |

## 目標

決策 1（實作預設用 Hydrogen High）與決策 4（`autofix` 先做成可選）都要靠實際數據檢討。這個里程碑讓 rgs 在本機記下每次委派的結果（不含 prompt 內容與路徑），並提供彙整指令。

## 可修改的檔案

- `skills/rgs-core/scripts/rgs_common.py`：`record_metric`、`.rgs/.gitignore`、`call_agy` 記實際耗時
- `skills/rgs-core/scripts/metrics.py`（新檔）：讀取與彙整
- `skills/rgs-core/scripts/rgs.py`：`implement`、`fix`、`autofix` 寫紀錄；`status --metrics`
- `skills/rgs-core/scripts/review.py`：寫紀錄
- `skills/rgs-core/scripts/batch.py`：寫紀錄
- `skills/rgs-core/scripts/digest.py`：寫紀錄
- `skills/rgs-core/tests/test_metrics.py`（新檔）
- `skills/rgs-core/tests/test_flow.py`
- `skills/rgs-core/tests/test_batch_digest.py`
- `skills/rgs-core/tests/test_github.py`

## 設計

### 實際耗時

`call_agy` 在每個回傳路徑（包括自我測試失敗、逾時被終止）都把實際經過的秒數（`time.time()` 差值，四捨五入到 0.1）放進 `result.wall_s`；`AgyResult.__init__` 預設 `wall_s=None`，`summary()` 加 `'wall_s'`。原因：續寫的對話裡，agy 回報的 `duration_seconds` 是從對話建立起算的總時間（實測：一輪 23 秒的修正回報 573 秒），不能當成這一次的耗時。

### `rc.record_metric(repo, record)`

- 把 `record` 加上 `'time'`（`time.strftime('%Y-%m-%dT%H:%M:%S')`），以一行 JSON（`ensure_ascii=False`）追加到 `<repo>/.rgs/metrics.jsonl`。
- 用模組層級的 `threading.Lock` 保護寫入（batch、digest 會從多個執行緒呼叫）。
- 寫入失敗（`OSError`）不影響呼叫端：吞掉例外，最多在 stderr 印一行警告。
- **不寫** prompt、回應內容、檔案路徑、diff。只寫下面列出的欄位。

### `ensure_rgs_gitignore`

現在只在 `.gitignore` 不存在時寫入。改成：不存在時寫入（內容加上 `metrics.jsonl`）；存在時檢查 `state.json`、`runs/`、`metrics.jsonl` 三行，缺的補在結尾。`record_metric` 寫入前呼叫它。

### 紀錄的欄位

每次 agy 呼叫一行：

```json
{"time": "...", "event": "agy", "flow": "main|pr|review|batch|digest", "step": "implement|fix|autofix-fix|review|batch|digest",
 "task": "m12" | null, "round": 2 | null, "model": "gemini-4-hydrogen-high", "kind": "ok",
 "wall_s": 153.2, "usage": {"input_tokens": 52000, "output_tokens": 35000, "thinking_tokens": 20000, "cache_read_tokens": 129000},
 "continued": false, "models_tried": [["gemini-4-hydrogen-high", "ok"]]}
```

- `flow`：`rgs.py` 用任務的 `flow`；`review.py`、`batch.py`、`digest.py` 用腳本名稱。
- `usage`：只取這四個鍵（缺的寫 0）。**續寫的對話**（`continued: true`：這次呼叫傳了 `conversation`）要寫和上一次的差值：上一次是任務狀態裡 `last_result` 的 `usage`，而且 `last_result.conversation_id` 等於這次的 `conversation`；差值是負數時寫 0（agy 可能重設計數）。
- `step`：`autofix` 內部呼叫的修正寫 `autofix-fix`，Claude 手動執行的 `fix` 寫 `fix`。
- `models_tried`：`result.tried`（沒有時寫 `[[model, kind]]`）。

每次 `autofix` 結束（不論結果）另寫一行：

```json
{"time": "...", "event": "autofix", "flow": "pr", "task": "m12", "result": "passed|stopped", "reason": null | "...",
 "fix_rounds": 1, "wall_s": 210.5}
```

`fix_rounds` 是這次 `autofix` 實際送出的修正次數；`wall_s` 是整個 `autofix` 的耗時。

寫紀錄的位置：

- `rgs.py`：`cmd_implement` 在 `call_with_fallback` 之後寫（`step: implement`）；`run_fix`（M10 抽出）加參數 `step='fix'`，在 `call_with_fallback` 之後寫，`cmd_autofix` 呼叫 `run_fix` 時傳 `step='autofix-fix'`；`cmd_autofix` 結束時（印出 JSON 之前）寫 `event: autofix`。續寫的差值要在 `after_agy_run` 更新任務的 `last_result` **之前**算（之後 `last_result` 就是這一次的結果了）。`repo` 是主 checkout（`context()` 已取得）。
- `review.py`：agy 呼叫之後寫（`repo` 是主 checkout）。
- `batch.py`、`digest.py`：每次 agy 呼叫之後寫；`repo` 用 `rc.main_checkout('.')`，不在 git repo 裡時（`RgsError` 或沒有 `.rgs`）就不寫，也不建立 `.rgs`。

### `metrics.py`

```python
def load(repo, since_seconds=None) -> list[dict]       # 讀 .rgs/metrics.jsonl，略過壞行，依 time 篩選
def summarize(records) -> dict
def render(summary) -> str                               # 給人看的文字表格（繁體中文）
def parse_since(text) -> int                             # '30d' -> 秒；'12h'；'90m'；格式錯 -> ValueError
```

`summarize` 回傳：

```python
{'period': {'from': ..., 'to': ..., 'records': N},
 'models': {'gemini-4-hydrogen-high': {'calls': N, 'ok': N, 'ok_rate': 0.9, 'kinds': {'ok': 9, 'timeout': 1},
                                       'median_wall_s': 120.0, 'median_input_tokens': ..., 'median_output_tokens': ...,
                                       'total_input_tokens': ..., 'total_output_tokens': ...}},
 'steps': {'implement': N, 'fix': N, 'autofix-fix': N, 'review': N, 'batch': N, 'digest': N},
 'autofix': {'runs': N, 'passed': N, 'first_pass': N, 'first_pass_rate': 0.5, 'reasons': {'same_failure': 1, ...}},
 'tasks': {'m12': {'manual_fix_rounds': N, 'autofix_fix_rounds': N, 'implement_model': '...'}}}
```

- `first_pass`：`autofix` 的 `result == 'passed'` 而且 `fix_rounds <= 1`。
- 中位數用 `statistics.median`；沒有資料時是 `None`。
- `ok_rate`、`first_pass_rate` 四捨五入到 0.01；分母為 0 時是 `None`。

### `rgs.py status --metrics [--since 30d] [--json]`

`--metrics` 時不印任務清單，改印 `metrics.render(summarize(load(...)))`；加 `--json` 時印 `summarize` 的 JSON（照 rgs 慣例，一個 JSON 物件）。`--since` 格式錯 → exit 2，訊息說明格式。沒有任何紀錄時印「沒有遙測紀錄」並 exit 0。沒有 `--metrics` 時 `status` 的行為完全不變。

## 實作要點

1. 測試裡的紀錄寫在暫存 repo 的 `.rgs/`；用 fake_agy 的 usage（固定 1000／10）斷言 `usage` 欄位，續寫差值用兩次呼叫斷言（第二次的 fake usage 要和第一次不同，必要時讓 fake_agy 依呼叫次數回不同的 usage：在 fake_agy 加 `FAKE_AGY_USAGE_STEP` 之類的環境變數，或在測試裡直接改任務狀態的 `last_result`——後者不需要改 fake_agy，優先用它）。
2. 斷言紀錄**不含**路徑與 prompt：例如檢查整行文字不含暫存資料夾的路徑、不含 prompt 裡的一段特殊字串。
3. `status --metrics` 的測試直接寫一份 `metrics.jsonl` 再執行。

## 不要做

- 不要修改上面清單以外的檔案，包括 CLAUDE.md、README、`skills/rgs-core/references/`、`docs/`、`fake_agy.py`（除非實作要點 1 的替代做法行不通；那時在回報中說明）。
- 不要把紀錄送到任何外部服務；不要在 rgs-facet 寫紀錄（它在沒有 `.rgs` 的專案也要能用）。
- 寫紀錄失敗不能讓任何指令失敗或改變 exit code。

## 驗收條件

1. `implement` 之後 `metrics.jsonl` 多一行 `event: agy`、`step: implement`，欄位如上，`wall_s` 是數字，`usage` 四個鍵都在。
2. 續寫的 `fix`：`continued: true`，`usage` 是和上一次的差值；差值為負時是 0。
3. `autofix` 結束時多一行 `event: autofix`，`result`、`reason`、`fix_rounds` 正確；內部的修正呼叫是 `step: autofix-fix`。
4. `review.py`、`batch.py`、`digest.py` 各寫自己的紀錄；batch 多個批次時行數等於呼叫次數，每行都是合法 JSON。
5. 紀錄不含 prompt 內容與檔案路徑。
6. `.rgs/.gitignore` 已存在但沒有 `metrics.jsonl` 時會補上，不重複既有行。
7. 寫入失敗（例如 `.rgs/metrics.jsonl` 是資料夾）時指令的輸出與 exit code 不變。
8. `status --metrics`：各模型的呼叫數、成功率、中位數、`autofix` 一次通過率與停下原因、每個任務的人工與自動修正輪數都正確；`--since` 篩選正確；格式錯 exit 2；沒有紀錄時印說明並 exit 0；`--json` 印合法 JSON。
9. `call_agy` 的每個回傳路徑都有 `wall_s`（包括自我測試失敗與逾時）。
10. 兩個測試資料夾全部通過。

## 必要測試

| 測試檔 | 案例 | 對應驗收條件 |
| :-- | :-- | :-- |
| `test_metrics.py` | `parse_since` 正常與錯誤；`load` 略過壞行與時間篩選；`summarize` 的各欄位與空資料；`render` 不出錯 | 8 |
| `test_metrics.py` | `record_metric` 多執行緒寫入（例如 8 個執行緒各寫 20 行，最後 160 行都是合法 JSON）；寫入失敗不丟例外；`ensure_rgs_gitignore` 補行 | 4、6、7 |
| `test_flow.py` | `implement`、續寫 `fix`（差值與負數歸 0）、`autofix` 的紀錄；`status --metrics` 文字與 `--json`、`--since` 錯誤 | 1、2、3、5、8 |
| `test_batch_digest.py` | batch 多批次的紀錄行數；digest 的紀錄 | 4 |
| `test_github.py` | `review.py` 的紀錄 | 4 |
| `test_metrics.py` | `wall_s`：自我測試失敗、逾時、成功三種路徑 | 9 |

## 先前里程碑的教訓

1. 規格要求的每個行為都要有斷言（教訓 7），包括次要路徑（逾時、自我測試失敗）上的 `wall_s`。
2. 每個測試情境都要真的觸發到（教訓 6）：例如「寫入失敗不影響」要真的讓寫入失敗。
3. 錯誤案例要同時斷言種類與內容（教訓 2、9）：`--since` 格式錯要斷言 exit 2 與訊息。
4. 測試的 `setUp` 要先建立它用到的資料夾（教訓 8）。
5. 腳本只用標準函式庫；子程序的 stdin 用 `subprocess.DEVNULL`；跨平台。
6. 「拿不到資料就擋下」的檢查，要逐一列出拿不到資料的每條路徑（欄位缺少或是 None、ID 和預期不同、逾時、格式改變、讀檔失敗），每一條都決定是擋下還是放行，並各有一個測試；M8 第一版漏了三條，都是合併閘門抓到的（教訓 19）。
7. 用 `git diff` 列出改動的檔案時加 `--no-renames`：git 預設偵測改名，只列新檔名，舊檔名會被漏掉（M10 合併閘門）。
8. 會印到 stdout 或寫進 prompt 的外部輸出（測試輸出、程式碼片段）都要先用 `secret_scan.scan_text` 檢查，命中就遮罩；不能只檢查其中一條路徑（M10 合併閘門）。
9. 讀 worktree 裡的檔案（包括未追蹤的新檔）前，先用 `os.path.realpath` 確認真實路徑仍在 worktree 內，並略過符號連結；只檢查最後一段是不是連結不夠，父層資料夾也可能是連結或 junction（M10 合併閘門）。
10. 截取長文字給模型或印到 stdout 時，段落太多也要保留至少一段完整的錯誤行，不要把預算平均分到每段都只剩上下文（M10 合併閘門）。
11. 測試的斷言要精確：用前綴或子字串篩選輸出行時，確認不會匹配到其他種類的行；斷言「沒有某種結果」時，先確認合法的結果不會被一起排除（M11 有兩次修正是測試本身寫錯，用掉修正輪數）。
