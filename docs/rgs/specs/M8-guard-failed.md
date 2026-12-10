# M8：偵測 guard 沒有執行

> /rgs-pr 的里程碑規格（更新計畫 `docs/rgs/update-plan.md` 的 M8，舊稿編號 M0a）。

| 項目 | 內容 |
| :-- | :-- |
| 對應需求 | 更新計畫第 1 節「guard 不能被繞過」、第 4 節 M8、決策 7 |
| 相依 | 無（第一個里程碑） |
| 分支 | `fix/m8-guard-failed` |

## 目標

agy 1.5.25 起，PreToolUse hook **執行失敗**（找不到執行檔、逾時、輸出不是合法 JSON）時，agy 會放行那次工具呼叫，最後照樣回 `status: SUCCESS`。實測（agy 1.5.28）：hook 指令指向不存在的腳本，`write_file` 照樣執行、檔案被建立。agy 的 `--log-file` 會記下一行：

```
pre-tool hook "jsonhook__rgs-guard_PreToolUse_0_0" failed
```

guard 程式自己的例外已經會輸出 deny；會被放行的是 guard 根本沒跑起來的情況。這個里程碑在 `call_agy` 加上三道確定性的檢查（不花額度），任何一道不通過，結果的 kind 就是新的 `guard_failed`，結果不可信。

## 可修改的檔案

- `skills/rgs-core/scripts/rgs_common.py`：三道檢查、`guard_failed`、參數禁止清單、額度訊息
- `skills/rgs-core/scripts/guard.py`：`update_steps` 加進 `NEUTRAL_TOOLS`
- `skills/rgs-core/scripts/rgs.py`：`after_agy_run` 對 `guard_failed` 的說明
- `skills/rgs-core/scripts/batch.py`：`guard_failed` 的批次不採用並停止
- `skills/rgs-facet/scripts/facet_review.py`：新狀態 `guard_failed`
- `skills/rgs-facet/SKILL.md`：狀態表加一列
- `skills/rgs-core/tests/fake_agy.py`：寫對話紀錄、模擬 hook 的新情境
- `skills/rgs-core/tests/helpers.py`：測試用的對話紀錄資料夾
- `skills/rgs-core/tests/test_common.py`
- `skills/rgs-core/tests/test_guard.py`
- `skills/rgs-core/tests/test_flow.py`
- `skills/rgs-core/tests/test_batch_digest.py`
- `skills/rgs-facet/tests/test_facet_review.py`
- `skills/rgs-facet/tests/test_skill_md.py`

## 設計

### 檢查 1：呼叫前自我測試（`guard_selftest(workspace)`）

新增 `rgs_common.guard_selftest(workspace)`，回傳 `None`（通過）或一段說明失敗原因的字串。`call_agy` 在 `check_agy_args` 之後、啟動 agy 之前呼叫它（`workspace` 就是 `call_agy` 的 `cwd`；所有呼叫端都把 guard 裝在 `cwd`）。失敗時**不啟動 agy**，直接回傳 `AgyResult('guard_failed', model, None, '', None, detail='guard self-test: ' + 原因)`。`save_as` 的 `.prompt.md` 照常寫，`.json`、`.err`、`.log` 不寫。

步驟：

1. 讀 `<workspace>/.agents/hooks.json`，取 `hooks['rgs-guard']['PreToolUse'][0]['hooks'][0]` 的 `command` 與 `timeout`（沒有 `timeout` 時用 20）。檔案不存在、不是合法 JSON、沒有 `rgs-guard` 這一項 → 失敗，原因寫明是哪一種。
2. 記下 `<workspace>/.agents/rgs-guard.log` 目前的大小（不存在時視為 0）。
3. 照 agy 的方式執行那條指令：工作目錄是 `<workspace>/.agents`；Windows 用 `subprocess.run(['cmd', '/c', command], ...)`（**一定要用 list**：Python 會用和 Go `exec.Command` 相同的規則替參數加引號與跳脫，這樣才重現得出知識庫記過的「沒有空白的路徑加了引號就會失敗」）；其他平台用 `['/bin/sh', '-c', command]`。`stdin` 送下面的 JSON（UTF-8），`capture_output=True`，`timeout` 用步驟 1 的值；不要用 `check=True`。
   ```json
   {"toolCall": {"name": "write_file", "args": {"Path": "<探測路徑>", "Content": "rgs guard self-test"}}}
   ```
   探測路徑是 `os.path.join(os.path.dirname(os.path.abspath(workspace)), f'rgs-guard-selftest-{uuid4().hex}.txt')`：工作區的上一層、一定不在任何角色的寫入清單裡。這個檔案不會被建立（guard 只做判斷）。
4. 通過的條件，全部都要成立：exit code 是 0；stdout 是 JSON 物件且 `decision == 'deny'`；log 比步驟 2 多出**至少一行**可解析的紀錄，其中最後一行的 `tool == 'write_file'`、`decision == 'deny'`。逾時（`subprocess.TimeoutExpired`）、exit code 非 0（原因附上 stderr 的最後 300 字元）、stdout 不是 JSON、決定不是 deny、log 沒有新紀錄，各自是一種失敗原因。
5. 不管通過與否，最後都把 log 截回步驟 2 的大小（`open(path, 'r+b')` 再 `truncate(size)`；原本不存在就刪掉）。這樣呼叫端在 `call_agy` 之前記下的 log 位移仍然正確，自我測試那一筆不會被算成 guard 拒絕。截斷本身失敗（`OSError`）也算自我測試失敗。

自我測試會啟動一個 Python 程序，每次呼叫多約 0.1–0.5 秒，可以接受。**不要**提供跳過自我測試的參數或環境變數：那等於留一個關掉 guard 檢查的開關。

### 檢查 2：呼叫後讀 agy log

agy 結束（包括被逾時終止）後、刪除暫存 log 之前，讀 `--log-file` 的內容：任何一行同時含有 `jsonhook__rgs-guard` 與 `failed`（不分大小寫）→ 失敗，原因是 `agy log: ` 加上那一行（去掉前後空白，最多 300 字元）。

### 檢查 3：對話紀錄裡的每個工具呼叫都要有 guard 紀錄

agy 把對話紀錄寫在 `<brain>/<conversation_id>/.system_generated/logs/` 下：`transcript_full.jsonl`（完整）與 `transcript.jsonl`（部分欄位截短，內容重複）。`<brain>` 預設是 `~/.gemini/antigravity-cli/brain`，環境變數 `RGS_AGY_BRAIN` 可以覆寫（測試用）。新增 `agy_transcript_path(conversation_id)`：先找 `transcript_full.jsonl`，沒有才用 `transcript.jsonl`，都沒有回傳 `None`。**只讀其中一個檔**，兩個都讀會把每個呼叫算兩次。

每一行是一個 JSON 物件，實測的格式（agy 1.5.28）：

```json
{"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": "..."}}], ...}
{"step_index": 0, "type": "USER_INPUT", "content": "...", ...}
```

`step_index` 從 0 起逐行遞增，續寫的對話接在後面（續寫時舊的 turn 也在檔案裡）。只有 `type == 'PLANNER_RESPONSE'` 的行有 `tool_calls`。

做法：

1. 呼叫 agy **之前**：
   - 記下 `guard_offset = guard_log_size(workspace)`（自我測試截斷之後）。
   - 有 `conversation`（續寫）時，記下那個對話紀錄目前最大的 `step_index`；沒有 `conversation` 或找不到紀錄時用 `-1`。
2. agy 結束**之後**，只在知道 `conversation_id` 時做（`result.conversation_id`；逾時被終止時通常沒有，就跳過這道）：
   - 找不到對話紀錄：`result.kind == 'ok'` 時算失敗（原因寫明找不到對話紀錄、無法確認每個工具呼叫都經過 guard）；其他 kind 不算失敗。
   - 找得到：取 `step_index` 大於步驟 1 記下的值、`type == 'PLANNER_RESPONSE'` 的行，把 `tool_calls` 裡每個 `name` 計數；再把 `guard_log_since(workspace, guard_offset)` 的紀錄依 `tool` 計數。任何一個工具名稱在對話紀錄的次數大於 guard 紀錄的次數 → 失敗，原因列出差額，例如 `2 tool call(s) without a guard decision: write_file x1, read_file x1`。guard 紀錄比對話紀錄多不算失敗（子代理的工具呼叫會經過 guard，卻記在子代理自己的對話紀錄）。
   - 無法解析的行略過；`tool_calls` 裡沒有 `name` 的項目以 `'?'` 計數。

### `guard_failed` 的結果

- 檢查 2 或 3 失敗時，把結果換成 `AgyResult('guard_failed', model, 原本的 data, stderr, returncode, detail=原因, reported_model=...)`，**覆蓋原本任何 kind**（ok、empty、error、quota、timeout 都一樣）。兩道都失敗時，原因用 `; ` 接起來。
- `AgyResult.kind` 的註解加上 `guard_failed`。`exit_code_for` 不用改（非 ok、非 quota 已經是 `EXIT_NO_RESULT` = 5）。`call_with_fallback` 不用改（只在 quota 時換模型）。
- 把三道檢查寫成獨立、可單獨測試的函式（例如 `guard_selftest`、`guard_failures_in_agy_log(log_path)`、`unguarded_tool_calls(...)`），`call_agy` 只負責串起來；照教訓 10，提早結束的分支集中收尾。

### 其他改動

- `check_agy_args`：`FORBIDDEN_FOR_REVIEWER` 加上 `-r`、`--resume`（agy 1.5.16 起是 `--conversation` 的別名）；`FORBIDDEN_ALWAYS` 加上 `--settings`；`VALUE_FLAGS` 加上 `-r`、`--resume`（實作者可以續寫，值不能被當成旗標檢查）。
- `QUOTA_MARKERS` 加上 `usage limit`（1.5.25 的訊息是 `5-hour usage limit reached`）與 `QUOTA_EXCEEDED`（1.5.28 的 `NON_RETRYABLE_QUOTA_EXCEEDED`；現有的 `quota (reached|exceeded)` 中間是空白，比對不到底線）。
- `guard.py`：`NEUTRAL_TOOLS` 加上 `update_steps`（agy 1.5.16 新增，只更新狀態列的步驟清單，不讀寫檔案）。
- `rgs.py` 的 `after_agy_run`：`result.kind == 'guard_failed'` 時，`out` 加上 `'guard_failed': result.detail`，`note` 改成 `guard did not run for every tool call; treat the changes of this run as untrusted: discard them or review every line`。exit code 照舊由 `exit_code_for` 決定（5）。
- `batch.py`：結果是 `guard_failed` 時，存檔的 `structured_output` 寫 `None`（`load_done` 不能採用），並像 `quota` 一樣 `stop.set()`，不再送後續批次；最後的摘要要看得出原因（沿用 quota 的寫法，另存一個清單）。`digest.py` 不用改（`not result.ok` 已經算失敗）。
- `facet_review.py`：`evaluate` 遇到 `result.kind == 'guard_failed'` 回 `('guard_failed', 11, result.detail, review)`；`guard_failed` **不在** `FALLBACK_STATUSES`，所以不換模型、立刻結束。docstring 的狀態表加一列 `guard_failed | 11 | guard did not run for every tool call (self-test or post-call check); never retried`。
- `skills/rgs-facet/SKILL.md`：狀態表在 `workspace_modified` 那一列之後加一列 `guard_failed`：原因「guard 沒有執行（呼叫前自我測試失敗，或呼叫後發現有工具呼叫沒經過 guard）」，處理「**絕不重試、不換模型**，立即停止並把 `detail` 告訴使用者」。其他內容不要動。

## 實作要點

1. 現有測試裡直接呼叫 `rc.call_agy`／`rc.call_with_fallback` 的類別（`test_common.py` 的 `CallAgyTest`、`KillTreeTest`）在 `setUp` 對 `self.tmp.path` 執行 `rc.install_guard(...)`（policy 用 reviewer 角色、`roots` 是那個資料夾），否則自我測試會失敗。`test_invalid_model_raises_and_does_not_call_agy` 這類在 `check_agy_args` 就丟例外的測試不受影響。
2. `fake_agy.py`：
   - 新增：環境變數 `RGS_AGY_BRAIN` 有值時，**每次**呼叫都在 `<RGS_AGY_BRAIN>/<conversation_id>/.system_generated/logs/transcript_full.jsonl` 追加一行 `USER_INPUT` 與一行 `PLANNER_RESPONSE`（`tool_calls` 是這次模擬的工具呼叫，預設空陣列）；`step_index` 接在檔案現有的最大值之後。沒有設定時不寫（不能寫到真的家目錄）。
   - 新情境 `hook_ok`：模擬一次 `read_file`（路徑是 cwd 裡任一個存在的檔案，或 cwd 本身），**照 agy 的方式真的執行** `cwd/.agents/hooks.json` 的 rgs-guard 指令（Windows `['cmd', '/c', command]`，其他 `['/bin/sh', '-c', command]`，工作目錄 `.agents`，stdin 送 `{"toolCall": ...}`），把這個工具呼叫寫進對話紀錄，回傳一般的成功結果。
   - 新情境 `hook_skipped`：在 cwd 建立 `unguarded.txt`，對話紀錄寫一次 `write_file`（`Path` 是那個檔案），**不**執行 hook，回傳成功。
   - 新情境 `hook_failed_log`：在 `--log-file` 追加一行 `E1210 00:00:00.000000 1 hooks.go:1] pre-tool hook "jsonhook__rgs-guard_PreToolUse_0_0" failed: exit status 2`，回傳成功。
   - 更新檔頭的情境說明。
3. `helpers.py`：在模組載入時 `os.environ.setdefault('RGS_AGY_BRAIN', tempfile.mkdtemp(prefix='rgs_test_brain_'))`，讓所有用 fake_agy 的測試（包括 `run_script` 啟動的子程序，它複製 `os.environ`）都有對話紀錄資料夾。`test_facet_review.py` 若沒有匯入 rgs-core 的 `helpers`，在它組 `env` 的地方同樣設定。
4. 自我測試和 hook 都要在 Windows 與 POSIX 都能跑；不要依賴 bash。

## 不要做

- 不要修改上面清單以外的檔案，包括 CLAUDE.md、README、`references/`、`docs/`（文件由 Claude 在交付時更新）。
- 不要重新排版無關程式碼，不要改 guard 的判斷規則（`update_steps` 以外）。
- 不要加任何跳過或關閉這三道檢查的參數、環境變數或設定。
- 不要研究或使用 agy 的 `--settings`（只把它加進禁止清單）。

## 驗收條件

1. 工作區的 hook 指令壞掉（指向不存在的腳本）時，`call_agy` 回 `kind == 'guard_failed'`、`detail` 以 `guard self-test:` 開頭，**agy 沒有被啟動**（fake_agy 的 calls 資料夾沒有新檔）。
2. `hooks.json` 不存在、沒有 rgs-guard 項目、guard 回 allow（例如 policy 允許寫入探測路徑）、hook 逾時，各自回 `guard_failed`，`detail` 分別說明原因。
3. 自我測試通過後，`rgs-guard.log` 的大小和呼叫前相同（沒有留下自我測試的紀錄）。
4. agy log 有 `pre-tool hook "jsonhook__rgs-guard…" failed` 時回 `guard_failed`，`detail` 以 `agy log:` 開頭。
5. 對話紀錄有工具呼叫、guard log 沒有對應紀錄時回 `guard_failed`，`detail` 列出缺少的工具名稱與次數；有對應紀錄時（`hook_ok`）回 `ok`。
6. 續寫的對話只比對新的 step：對話紀錄裡較早 turn 的工具呼叫沒有 guard 紀錄，也不影響這次的判定。
7. kind 是 `ok` 而找不到對話紀錄時回 `guard_failed`；kind 是 `error` 而找不到對話紀錄時維持 `error`。
8. `guard_failed` 覆蓋原本的 kind（至少測 `ok` 與 `error` 兩種），`exit_code_for` 回 5，`call_with_fallback` 不換下一個模型。
9. `rgs.py implement` 遇到 `guard_failed` 時 exit 5，JSON 有 `guard_failed` 欄位與新的 `note`。
10. `batch.py` 遇到 `guard_failed`：不採用那批的結果、不再送後續批次、exit 非 0。
11. `facet_review.py` 遇到 `guard_failed`：`status == 'guard_failed'`、exit 11，替補清單還有模型也不再嘗試。
12. `check_agy_args`：審查者用 `-r`、`--resume`、`--resume=x` 被拒；任何角色用 `--settings`、`--settings=x` 被拒；實作者 `-r <id>` 可以通過，而且 `<id>` 剛好是 `--yolo` 時不會被當成旗標。
13. `classify`：stderr 或 `error` 含 `5-hour usage limit reached`、`NON_RETRYABLE_QUOTA_EXCEEDED` 時判成 `quota`。
14. guard：`update_steps` 在 implementer、reviewer 角色放行，sealed 角色拒絕（沿用 `NEUTRAL_TOOLS` 在 sealed 的既有規則；先讀 `decide` 確認 sealed 怎麼處理 `NEUTRAL_TOOLS`，測試照實際規則寫）；`edit_file` 的 `Edits` 形式（`{"Path": ..., "Edits": [{"Target": ..., "Replacement": ...}]}`）在清單內放行、清單外拒絕。
15. 兩個測試資料夾全部通過。

## 必要測試

| 測試檔 | 案例 | 對應驗收條件 |
| :-- | :-- | :-- |
| `test_common.py` | 自我測試：壞指令（斷言 `detail` 含 `self-test` 且 calls 為 0）、沒有 hooks.json、沒有 rgs-guard 項目、guard 回 allow、逾時（用一條會睡過 timeout 的指令，timeout 設 1 秒）、通過後 log 大小不變 | 1、2、3 |
| `test_common.py` | `hook_failed_log` → `guard_failed`，斷言 `detail` 以 `agy log:` 開頭 | 4 |
| `test_common.py` | `hook_skipped` → `guard_failed`，斷言 `detail` 含 `write_file x1`；`hook_ok` → `ok` | 5 |
| `test_common.py` | 續寫：先寫一份含舊 turn 工具呼叫（沒有 guard 紀錄）的對話紀錄，再以 `conversation=` 呼叫 `ok` 情境 → `ok` | 6 |
| `test_common.py` | 找不到對話紀錄：`ok` → `guard_failed`；`error` → `error`（斷言 kind 與 detail） | 7 |
| `test_common.py` | `guard_failed` 覆蓋 `error`；`exit_code_for` 回 5；`call_with_fallback` 兩個模型時只呼叫一次 | 8 |
| `test_common.py` | `check_agy_args` 的新禁止旗標與 `-r` 值；`classify` 的兩個新額度訊息 | 12、13 |
| `test_flow.py` | `implement` 用 `hook_skipped` → exit 5，JSON 有 `guard_failed` 與新 `note` | 9 |
| `test_batch_digest.py` | `batch` 用 `hook_skipped` → 不採用、停止、exit 非 0 | 10 |
| `test_facet_review.py` | 兩個模型的替補清單，第一個 `hook_skipped` → `guard_failed`、exit 11、`attempts` 只有一筆 | 11 |
| `test_guard.py` | `update_steps` 三個角色；`edit_file` 的 `Edits` 形式清單內外 | 14 |
| `test_skill_md.py` | 狀態表有 `guard_failed` 一列，處理欄含「不換模型」 | SKILL.md |

錯誤案例都要斷言 kind／status 與 `detail` 的關鍵字（教訓 2、9），不要只斷言「不是 ok」。

## 先前里程碑的教訓

1. 錯誤案例的測試要同時斷言錯誤種類與訊息內容，不要只斷言有失敗（教訓 2、9）。
2. agy hook 指令中，沒有空白的執行檔路徑不要加引號：Windows 上 `cmd /c` 會執行失敗（教訓 4）。這正是自我測試要抓的情況，所以自我測試必須用 list 形式呼叫 `cmd /c`。
3. 交給 agy 的參數不能出現主 checkout 的路徑（教訓 5）：本里程碑不新增 agy 參數。
4. 每個測試情境都要真的觸發到（教訓 6）：例如「agy 沒有被啟動」要用 fake_agy 的 calls 資料夾斷言，不要只看回傳值。
5. 測試的 `setUp` 要先建立它用到的資料夾（教訓 8）。
6. 多個提早結束的分支不要各自以長參數列呼叫同一個收尾函式；集中收尾（教訓 10）。
7. 腳本只用標準函式庫；子程序的 stdin 用 `subprocess.DEVNULL`（自我測試例外：它要送 stdin，用 `input=`）；直譯器名稱不寫死 `python3`，用 `sys.executable`。
