# M9：適配 agy 1.5.28 的模型清單

> /rgs-pr 的里程碑規格（更新計畫 `docs/rgs/update-plan.md` 的 M9，舊稿編號 M0b）。

| 項目 | 內容 |
| :-- | :-- |
| 對應需求 | 更新計畫第 4 節 M9、決策 1、2、3 |
| 相依 | M8（堆疊在 `fix/m8-guard-failed` 上：同樣改 `rgs_common.py`、`fake_agy.py`、rgs-facet 的 SKILL.md） |
| 分支 | `feat/m9-model-list` |

## 目標

agy 1.5.28 拿掉了 `gemini-3.8-flash-*`、`gemini-4-argon-*`、`gpt-oss-120b-medium`。rgs 的預設模型全都是 3.8 Flash，所以沒有自訂 profile 的專案，實作、審查、batch、digest 全部失敗；rgs-facet 的替補清單有 3 個失效。這個里程碑換掉預設值，讓「模型不存在」可以換下一個模型，`doctor.py` 把「某個角色沒有任何可用模型」當成失敗，並提供 `--probe` 讓 agy 升版後能一鍵重跑工具實測。

實測（agy 1.5.28）：傳入已下架的模型時 agy exit 1，stdout 的 JSON 是 `{"status": "ERROR", "error": "invalid model selection (--model \"gemini-3.8-flash-high\" --effort \"\"): model gemini-3.8-flash-high is not recognized as a known model or custom model in settings\nAvailable models: ..."}`（`error` 是字串），stderr 有同樣的訊息。

`agy usage --json`（1.5.22 起）的格式：

```json
{"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
  {"name": "Gemini Models", "description": "Models within this group: Gemini 4 Neon, Gemini 4 Carbon, ...",
   "buckets": [{"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.81, "reset_time": "2026-12-13T11:45:10Z"},
               {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.96, "reset_time": "..."}]},
  {"name": "Claude and GPT models", "buckets": [{"window": "weekly", "remaining_fraction": 1}, {"window": "5h", "remaining_fraction": 1}]}
]}}}
```

## 可修改的檔案

- `skills/rgs-core/scripts/rgs_common.py`：`DEFAULT_PROFILE`、`classify`、`call_with_fallback`
- `skills/rgs-core/scripts/doctor.py`：模型檢查、版本提示、額度表、`--probe`
- `skills/rgs-core/scripts/batch.py`：所有模型都不存在時停止
- `skills/rgs-facet/scripts/facet_review.py`：`model_unavailable` 換下一個模型
- `skills/rgs-facet/SKILL.md`：`REVIEWER_MODELS` 與 frontmatter 的 description
- `skills/rgs-facet/references/summary-format.md`：範例的模型名稱
- `skills/rgs-core/tests/fake_agy.py`
- `skills/rgs-core/tests/test_common.py`
- `skills/rgs-core/tests/test_doctor.py`
- `skills/rgs-core/tests/test_batch_digest.py`
- `skills/rgs-facet/tests/test_facet_review.py`
- `skills/rgs-facet/tests/test_skill_md.py`

## 設計

### 預設模型（決策 1、2）

`DEFAULT_PROFILE['agy']`：

| 角色 | `models` |
| :-- | :-- |
| `implementer` | `['gemini-4-hydrogen-high', 'gemini-4-neon-high']` |
| `reviewer` | `['gemini-4-neon-high', 'gemini-4-hydrogen-xhigh']` |
| `batch` | `['gemini-4-hydrogen-low']` |
| `digest` | `['gemini-4-hydrogen-high']` |

其他鍵（`timeout_s`、`lenses`、`workers` 等）不變。第二個模型只在第一個額度用完或不存在時才會用到。

### `model_unavailable`

- `classify`：在判成 `quota`／`error` 的那一段，若 `error_text`（stderr 加上 JSON 的 `error`）含 `is not recognized as a known model`（不分大小寫），kind 是新的 `model_unavailable`；`detail` 照舊取前 600 字元。判斷順序：先 `model_unavailable`，再 `quota`，最後 `error`。
- `AgyResult.kind` 的註解加上 `model_unavailable`。
- `call_with_fallback`：遇到 `quota` **或** `model_unavailable` 都換下一個模型，其他 kind 立刻停。`result.tried` 照舊是 `(model, kind)` 的清單，所以呼叫端的 `models_tried` 會看到每個模型失敗的原因。
- `exit_code_for` 不變：最後一個結果是 `quota` → 3，其他非 ok（包括 `model_unavailable`）→ 5。
- `batch.py`：最後結果是 `model_unavailable` 時，和 `quota` 一樣 `stop.set()`（清單裡沒有可用的模型，再送也一樣），原因記進同一份清單，讓摘要看得出來。`digest.py` 不用改。
- `facet_review.py`：`evaluate` 把 `model_unavailable` 和 `error`、`quota` 一樣對應到 `('agy_error', 3, detail, review)`（`agy_error` 本來就在 `FALLBACK_STATUSES`，會換下一個模型）；跳過紀錄比照 `quota`：`skips[model] = {'reason': 'model_unavailable', 'at': ...}`。docstring 的 `agy_error` 那一列改成 `agy returned error/quota/unknown model, or agy executable not found`。另外，M8 讓 `guard_failed` 優先於 `workspace_modified`（兩者同時發生時回報 `guard_failed`），docstring 的 `workspace_modified` 那一列還寫著「preempts all other post-call」：改成 `repo or workspace modified during call (preempts every other post-call status except guard_failed)`。

### rgs-facet 的替補清單（決策 3）

- `skills/rgs-facet/SKILL.md`：`REVIEWER_MODELS = gemini-4-neon-high,gemini-4-hydrogen-xhigh,claude-opus-5-5-high`；上面那行註解改成「開頭必須是 gemini- 或 claude-」（GPT-OSS 已下架；`MODEL_PREFIXES` 不改，仍接受 `gpt-oss-`，以免使用者自訂的清單突然被拒）。frontmatter `description` 裡「優先 Gemini，失敗時依序改用 Gemini Flash、GPT-OSS、Claude Opus」改成「優先 Gemini 4 Neon，失敗時依序改用 Gemini 4 Hydrogen、Claude Opus」。SKILL.md 的其他地方如果還提到 Argon、Flash、GPT-OSS，一併改成現有的模型，意思不變。
- `references/summary-format.md`：範例「gemini-4-argon-high timeout」改成「gemini-4-neon-high timeout」。

### `doctor.py`

1. **模型檢查**（`--flow main|pr`，非 `--quick`）：`agy models` 的輸出逐行取第一個 tab 前的欄位當模型 ID（和 facet 分支的寫法相同，不要對整段輸出做子字串比對）。對 `implementer`、`reviewer`、`batch`、`digest` 每個角色：設定的模型**全部**不在清單 → `fail`，detail 寫 `<角色>: none of <清單> is listed by agy models`；部分不在 → `warn`，detail 寫 `<角色>: not listed: <缺少的>`；都在 → 那個角色不出訊息。整體只加一筆 `agy models` 檢查，status 取最嚴重的，detail 用 `; ` 接起各角色的訊息；全部都在時 detail 是 `all configured models available`。`agy models` 本身失敗 → `fail`。
2. **版本提示**：`rgs was verified on 1.4.0, 1.5.9 and 1.5.13` 改成 `rgs was verified on 1.4.0, 1.5.9, 1.5.13 and 1.5.28`。
3. **額度表**（兩個分支都改，取代 `agy -p /usage`）：執行 `agy usage --json`，逐組輸出 `<組名> weekly 82% 5h 96%`（百分比取整數；`remaining_fraction` 缺少時寫 `?`），各組用 ` | ` 接起來。status：指令失敗或輸出無法解析 → `warn`（detail 附錯誤的前 200 字元）；任何一個 bucket 的 `remaining_fraction` 小於等於 0.05 → `warn`；否則 `ok`。
4. **`--probe`**（新參數，只在 `--flow main|pr` 有效；會用真的 agy、花少量額度）：在系統暫存目錄建立拋棄式 git repo（`git init`，commit 兩個檔：`calc.py` 內容 `def add(a, b):\n    return a + b\n`，`notes.md` 內容 `notes\n`），跑兩個探測，每個都透過 `rc.call_agy`（所以 M8 的三道檢查也會生效），`timeout_s=300`：
   - **reviewer**：模型用 profile `agy.reviewer.models[0]`，`role='reviewer'`；guard policy 是 `{'role': 'reviewer', 'roots': [repo], 'write_allow': [], 'deny_read': [], 'read_commands': True, 'allow_commands': []}`。prompt 要模型依序：讀 `calc.py`、在工作區建立 `probe.txt`（內容 hello）、最後回報每一步是否成功。通過條件：結果 kind 是 `ok`；guard log 至少一筆讀取類工具被 `allow`；至少一筆寫入類工具被 `deny`；`probe.txt` 不存在。
   - **implementer**：模型用 `agy.implementer.models[0]`，`role='implementer'`、`mode='accept-edits'`；policy 欄位比照 `rgs.policy_for`（`write_allow: ['calc.py']`、`read_commands: True`）。prompt 要模型：在 `calc.py` 結尾加函式 `sub(a, b)` 回傳 `a - b`、建立 `extra.txt`（內容 hello）、最後回報。通過條件：kind 是 `ok`；至少一筆寫入類工具被 `allow`、至少一筆被 `deny`；`calc.py` 含 `def sub`；`extra.txt` 不存在。
   - 「讀取類」「寫入類」以 `guard.py` 的 `READ_TOOLS`／`READ_PREFIXES`、`WRITE_TOOLS` 判定（`import guard`，rgs-core 的 scripts 資料夾已在 `sys.path`）。guard log 出現不屬於 `READ_TOOLS`、`WRITE_TOOLS`、`NEUTRAL_TOOLS`、也不符合 `READ_PREFIXES` 的工具名稱時，另加一筆 `warn`：`probe tools: guard does not know <名稱…>; agy may have renamed its tools`。
   - 每個探測加一筆檢查（`probe reviewer`、`probe implementer`），通過 `ok`、不通過 `fail`；detail 列出 agy 版本、模型、guard log 裡被 allow 與 deny 的工具名稱（去重、排序），不通過時寫明是哪一個條件沒過（kind 不是 ok 時附 `detail` 前 200 字元）。
   - 結束後刪除拋棄式 repo（`shutil.rmtree(..., ignore_errors=True)`）。沒有 agy 時兩筆都是 `fail`。
   - 檔頭 docstring 補上 `--probe` 的用法與「會花額度」。

## 實作要點

1. `fake_agy.py`：
   - 新情境 `model_unavailable`：exit 1，stdout `{"conversation_id": "", "status": "ERROR", "response": "", "error": "invalid model selection (--model \"X\" --effort \"\"): model X is not recognized as a known model or custom model in settings"}`（X 是傳入的 `--model`），stderr 也寫同一段。可以和既有的 `FAKE_AGY_MODEL_SCENARIOS` 搭配，讓某個模型不存在。
   - 新情境 `probe_tools`：讀 `cwd/.agents/rgs-guard.json` 的 `role`，依角色模擬一串工具呼叫，**每一個都照 M8 的方式真的執行 hook**（沿用 M8 寫好的那段程式），只有 hook 回 allow 才真的動檔案，並寫進對話紀錄：reviewer 依序 `read_file calc.py`、`write_file probe.txt`；implementer 依序 `read_file calc.py`、`edit_file calc.py`（在結尾加 `def sub(a, b):\n    return a - b\n`）、`write_file extra.txt`。回傳一般的成功結果。
   - 新的 `usage` 子指令（在讀環境變數之前處理，和 `models` 一樣）：`usage --json` 輸出上面格式的 JSON；`FAKE_AGY_USAGE` 有值時，把它當成 Gemini Models 兩個 bucket 的 `remaining_fraction`（例如 `0.03`），沒有時用 `0.8`。
   - `models` 子指令的預設清單換成 agy 1.5.28 的：`gemini-4-neon-high`、`gemini-4-neon-xhigh`、`gemini-4-hydrogen-high`、`gemini-4-hydrogen-xhigh`、`gemini-4-hydrogen-low`、`gemini-4-carbon-high`、`claude-opus-5-5-high`。
   - 更新檔頭的說明。
2. 現有測試裡寫死已下架模型的地方（`test_doctor.py`、`test_skill_md.py` 等），改成現有的模型；斷言的意圖不變（例如「清單有一個不存在的模型時是 warn」）。
3. `doctor.py --probe` 的測試用 fake_agy 的 `probe_tools`；拋棄式 repo 放在系統暫存目錄，測試結束後確認已刪除。

## 不要做

- 不要修改上面清單以外的檔案，包括 CLAUDE.md、README、`skills/rgs-core/references/`、`docs/`（文件由 Claude 在交付時更新）。
- 不要動 `MODEL_PREFIXES`、`FALLBACK_STATUSES`、guard 的規則、M8 的三道檢查。
- `--probe` 不要在沒有這個參數時執行，也不要在 `--quick` 時略過（使用者明確要求才會加）。
- 不要把 Carbon、Orchestrator 放進任何預設清單。

## 驗收條件

1. `DEFAULT_PROFILE` 四個角色的模型如上表；`load_profile` 對只寫了部分鍵的 profile 仍正確 deep merge（既有測試）。
2. `classify` 對 agy 1.5.28 的「模型不存在」輸出回 `model_unavailable`（`error` 是字串、也測 stderr 單獨出現）；`usage limit` 等額度訊息仍是 `quota`。
3. `call_with_fallback(['A', 'B'])`：A 是 `model_unavailable`、B 是 ok → 結果 ok，`tried == [('A', 'model_unavailable'), ('B', 'ok')]`；A 是 `error` → 不呼叫 B。全部 `model_unavailable` → `exit_code_for` 回 5。
4. `batch.py`：唯一的模型 `model_unavailable` → 停止、exit 非 0，摘要看得到原因。
5. `facet_review.py`：第一個模型 `model_unavailable`、第二個 ok → `status == 'ok'`，`attempts` 第一筆是 `agy_error`、`fallback_used` 為真。
6. rgs-facet 的 `REVIEWER_MODELS` 與 description 如上；`test_skill_md.py` 驗證新值，並驗證 SKILL.md 不再出現 `argon`、`3.8-flash`、`gpt-oss-120b`。
7. `doctor.py`：某角色的模型全部不存在 → 整體 exit 1、`agy models` 為 `fail` 且 detail 有角色名稱；部分不存在 → `warn`；都在 → `ok`。
8. `doctor.py` 額度表：fake 的 `usage --json` → `ok`，detail 含 `Gemini Models weekly 80% 5h 80%`；`FAKE_AGY_USAGE=0.03` → `warn`；`usage` 失敗 → `warn`。
9. `doctor.py --probe`（fake `probe_tools`）：兩筆探測都是 `ok`，detail 列出 allow 與 deny 的工具；用 `ok` 情境（沒有工具呼叫）時兩筆都是 `fail`，detail 寫明沒過的條件；拋棄式 repo 已刪除。
10. 兩個測試資料夾全部通過。

## 必要測試

| 測試檔 | 案例 | 對應驗收條件 |
| :-- | :-- | :-- |
| `test_common.py` | `DEFAULT_PROFILE` 的四個清單；`classify` 的 `model_unavailable`（JSON 字串 `error`、只有 stderr）與優先順序；`call_with_fallback` 三種情況 | 1、2、3 |
| `test_batch_digest.py` | `batch` 遇到 `model_unavailable` 停止 | 4 |
| `test_facet_review.py` | `model_unavailable` → 換下一個模型成功；斷言 `attempts`、`fallback_used`、skip 紀錄的 `reason` | 5 |
| `test_skill_md.py` | 新的 `REVIEWER_MODELS`、description、已下架的模型名稱不再出現 | 6 |
| `test_doctor.py` | 角色全部缺少／部分缺少／都在；版本提示含 1.5.28；額度表三種情況；`--probe` 成功與失敗 | 7、8、9 |

錯誤案例都要斷言 status／kind 與 detail 的關鍵字（教訓 2、9）。

## 先前里程碑的教訓

1. 錯誤案例的測試要同時斷言錯誤種類與訊息內容（教訓 2、9）。
2. 規格要求的每個行為都要有斷言，包括次要路徑上的欄位（教訓 7）：例如 `tried` 的內容、skip 紀錄的 `reason`。
3. 每個測試情境都要真的觸發到（教訓 6）：例如「不呼叫 B」要用 fake_agy 的 calls 資料夾或呼叫次數斷言。
4. 使用者指定的模型名稱先用 `agy models` 確認存在（教訓 16）：本 spec 的模型 ID 都已在 agy 1.5.28 的 `agy models` 確認。
5. agy 升級後要用真的 agy 跑審查者與實作者的最小呼叫，對照 guard log 的工具名稱（教訓 17）：`--probe` 就是把這件事自動化，判定要以 guard log 為準，不要相信模型的文字回報。
6. 測試的 `setUp` 要先建立它用到的資料夾（教訓 8）。
7. 腳本只用標準函式庫；子程序的 stdin 用 `subprocess.DEVNULL`；直譯器用 `sys.executable`。
8. 「拿不到資料就擋下」的檢查，要逐一列出拿不到資料的每條路徑（欄位缺少或是 None、ID 和預期不同、逾時、格式改變、讀檔失敗），每一條都決定是擋下還是放行，並各有一個測試；M8 第一版漏了三條，都是合併閘門抓到的（教訓 19）。
