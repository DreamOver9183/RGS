# M10：測試失敗自動修正＋防測試竄改

> /rgs-pr 的里程碑規格（更新計畫 `docs/rgs/update-plan.md` 的 M10，舊稿編號 M1）。

| 項目 | 內容 |
| :-- | :-- |
| 對應需求 | 更新計畫第 4 節 M10、決策 4（先做成可選）、決策 5（輪數上限 2） |
| 相依 | M9（堆疊在 `feat/m9-model-list` 上：同樣改 `rgs_common.py`、`rgs.py`） |
| 分支 | `feat/m10-autofix` |

## 目標

現在測試失敗時，是 Claude 讀測試輸出、把錯誤貼進修正指示，再交給 Gemini 修。這段可以機械化：新子指令 `rgs.py autofix` 自己跑檢查、從失敗輸出產生修正指示、呼叫既有的 `fix`，最多 N 輪。為了不讓自動修正用「改弱測試」的方式通過，同時加上防測試竄改檢查。Claude 只在兩種情況介入：檢查通過後審 diff，以及 `autofix` 停下時讀它的 JSON 摘要。

## 可修改的檔案

- `skills/rgs-core/scripts/rgs.py`：`autofix` 子指令；`check` 加 `test_changes`；`fix` 的核心抽成可重用的函式
- `skills/rgs-core/scripts/rgs_common.py`：`DEFAULT_PROFILE` 加 `tests.globs` 與 `agy.auto_fix_rounds`
- `skills/rgs-core/scripts/tamper_check.py`（新檔）：防測試竄改
- `skills/rgs-core/scripts/autofix_notes.py`（新檔）：從測試輸出產生修正指示與錯誤指紋
- `skills/rgs-core/templates/prompts/autofix.md`（新檔，若需要；見設計）
- `skills/rgs-main/SKILL.md`：說明可選的 `autofix`
- `skills/rgs-pr/SKILL.md`：說明可選的 `autofix`
- `skills/rgs-core/tests/test_tamper_check.py`（新檔）
- `skills/rgs-core/tests/test_autofix_notes.py`（新檔）
- `skills/rgs-core/tests/test_flow.py`
- `skills/rgs-core/tests/fake_agy.py`

## 設計

### profile

`DEFAULT_PROFILE` 新增：

- `'tests': {'globs': [...]}`，預設：`test_*.py`、`*_test.py`、`tests/**`、`test/**`、`*/tests/*`、`*/test/*`、`__tests__/**`、`*/__tests__/*`、`*Test.kt`、`*Test.java`、`*Tests.cs`、`*.test.ts`、`*.test.tsx`、`*.test.js`、`*.spec.ts`、`*.spec.js`、`*_test.go`、`*Tests.swift`、`*_spec.rb`。比對用 `rc.match_any`（它對完整相對路徑與檔名各做一次 `fnmatch`，`*` 會跨過 `/`）。
- `agy.auto_fix_rounds`：`2`。

### `tamper_check.py`（新模組，也可當腳本）

```python
def snapshot(worktree, globs) -> dict          # {相對路徑(正斜線): 內容字串}，只收符合 globs 的「追蹤中或未追蹤、非忽略」檔案
def snapshot_at(worktree, ref, globs) -> dict  # 同上，但內容取自 git ref（git ls-tree -r --name-only + git show ref:path）
def compare(before, after) -> dict
```

`compare` 回傳：

```python
{'hit': bool,
 'deleted': ['tests/test_a.py', ...],                       # before 有、after 沒有
 'assert_decrease': [{'file': ..., 'before': 12, 'after': 9}, ...],
 'new_skips': [{'file': ..., 'line': 'self.skipTest("later")'}, ...]}
```

- **assert 類的行**：逐行比對，一行符合下列任一個就算一行：`^\s*assert\b`、`\bassert\w*\s*\(`、`\bexpect\s*\(`、`\bXCTAssert\w*\s*\(`、`\brequire\.\w+\s*\(`、`\bt\.(Error|Errorf|Fatal|Fatalf)\s*\(`。同一檔案 after 的行數比 before 少 → 列進 `assert_decrease`（新增的檔案 before 視為 0，不會減少）。
- **skip 標記**：`unittest\.skip`、`@skip`、`\.skipTest\s*\(`、`pytest\.mark\.(skip|xfail)`、`pytest\.skip\s*\(`、`@Ignore\b`、`@Disabled\b`、`\b(it|describe|test)\.skip\s*\(`、`\bx(it|describe)\s*\(`、`\bt\.Skip\w*\s*\(`。同一檔案 after 的符合行，扣掉 before 已有的同內容行（用 `collections.Counter` 比對去掉前後空白的行），剩下的列進 `new_skips`。
- `hit` = 三個清單任一個非空。
- 讀檔用 UTF-8、`errors='replace'`；二進位檔（含 `\0`）略過。
- 當腳本執行：`python -I tamper_check.py --task <id>` 印出相對任務起點的 `compare` 結果，`hit` 時 exit 6，否則 0。

### `check` 加 `test_changes`

`cmd_check` 的 JSON 加 `test_changes`：`compare(snapshot_at(wt, merge_base, globs), snapshot(wt, globs))`，`merge_base` 用 `cmd_diff` 同樣的 `git merge-base <task base> HEAD`。**只回報，不影響 `ok` 與 exit code**；給 Claude 審 diff 時參考。

### `autofix_notes.py`（新模組）

```python
def excerpt(log_text, limit) -> (str, bool)            # 錯誤段落與是否截斷
def fingerprint(results) -> str                         # results 是 run_commands 的回傳值（只看 exit != 0 的）
def build_notes(round_no, results, formatting, limit=6000) -> str
```

- **錯誤段落**：在輸出裡找錯誤行（符合 `Traceback \(most recent call last\)`、`^(FAIL|ERROR):`、`^\w*Error\b`、`\berror\b:`、`AssertionError`、`^FAILED`、`^E\s` 任一個），每個錯誤行取前 3 行、後 15 行，重疊的範圍合併，依原本順序接起來，中間用 `...` 分隔。找不到錯誤行時取最後 60 行。
- **總長上限**：整份修正指示最多 `limit` 字元；超過時從各段的尾端截掉，並在被截的地方寫 `（以下省略 N 字元）`，`excerpt` 回傳的 bool 為真。
- **修正指示格式**（繁體中文，符合 `templates/fix-notes.md` 的精神）：標題 `# 自動修正第 {round_no} 輪`；說明「以下是檢查失敗的原始輸出，請修正產品程式碼讓它通過；**不要刪除或放寬測試、不要加 skip**，除非 spec 明確要求」；每個失敗指令一節：指令、exit code、錯誤段落（放在 ``` 內）；`formatting` 非空時另一節列出 scope_check 的格式問題（檔案與問題）。
- **錯誤指紋**：把每個失敗指令的錯誤段落正規化後，連同指令字串與失敗的測試名稱，算 `sha256` 取前 16 碼。正規化：Windows 絕對路徑（`[A-Za-z]:[\\/][^\s:'"]*`）與 POSIX 絕對路徑（`(?<![\w.])/[^\s:'"]+`）換成檔名；`line \d+`、`:\d+:`、`:\d+\)` 的數字換成 `N`；`\d+(\.\d+)?\s?(s|ms|sec|seconds)\b` 換成 `T`；`0x[0-9a-fA-F]+` 換成 `0xX`；`tmp\w+`、`rgs_\w+` 換成 `TMP`；最後把連續空白壓成一個。失敗的測試名稱取自 `^(FAIL|ERROR): (\S+) \(([^)]+)\)`（unittest 格式），排序後加入。

### `rgs.py autofix`

```
python -I rgs.py autofix --task <id> [--rounds N] [--level quick|verify] [--model M] [--timeout S] [--allow-test-changes]
```

`--rounds` 預設 `profile['agy']['auto_fix_rounds']`，`--level` 預設 `quick`。流程（迴圈最多 `rounds + 1` 次檢查、`rounds` 次修正）：

1. **檢查**：`scope_check.check(wt, allowed)`。`outside_allowed` 非空 → 停下，exit 4，`reason: scope`。只有 `formatting` 問題時不停，交給步驟 5 寫進修正指示。
2. **竄改檢查**（第一次檢查不做；從第二次起，比對「這一輪修正之前」的快照與現在）：`hit` 且沒有 `--allow-test-changes` → 停下，exit 6，`reason: test_tampering`，JSON 附 `compare` 結果。**這道放在跑測試之前**：竄改常常會讓測試通過，所以不能等測試失敗才看。
3. **跑測試**：`rc.run_commands(profile['commands'][level], ...)`，log 前綴放在 run dir（例如 `autofix-r{round}-{level}`）。沒有設定指令 → 停下，exit 2，`reason: no_commands`。全部通過且沒有 `formatting` 問題 → 結束，exit 0，`result: passed`。
4. **輪數**：已經做了 `rounds` 次修正 → 停下，exit 9，`reason: rounds_exhausted`。下一輪的 `round` 會超過 `max_fix_rounds` → 停下，exit 6，`reason: max_fix_rounds`（`fix` 本身也會擋，這裡先判斷，訊息比較清楚）。
5. **錯誤指紋**：和上一次檢查的指紋相同 → 停下，exit 6，`reason: same_failure`（上一輪的修正沒有改變失敗的樣子；JSON 附上建議：「下一步可以 `--model gemini-4-neon-high` 再跑一次，或由 Claude 寫修正指示」）。第一次檢查沒有上一次，不比。
6. **修正指示**：`build_notes(...)` 寫到 run dir 的 `autofix-{round}.md`；送出前用 `secret_scan.scan_text(notes, profile)` 檢查，有命中 → 停下，exit 7，`reason: secret_in_notes`，JSON 列出命中的種類與行號（不印出內容）。
7. **快照**：`tamper_check.snapshot(wt, globs)` 存起來，給下一次的步驟 2 比對。
8. **修正**：呼叫 `fix` 的核心（見下一節），`notes` 是步驟 6 的檔案，`model`／`timeout` 照參數，續寫或開新對話的判斷照舊。結果的 exit code 非 0（3 額度、4 範圍、5 沒有可用結果或 guard_failed、6）→ 停下，用那個 exit code，`reason: fix_failed`，附上那一輪的摘要。成功就回到步驟 1。

最後印**一個** JSON：

```json
{"task": "m10", "result": "passed" | "stopped", "reason": null | "scope" | "test_tampering" | "no_commands" | "rounds_exhausted" | "max_fix_rounds" | "same_failure" | "secret_in_notes" | "fix_failed",
 "rounds": [{"round": 3, "notes_file": "...", "fingerprint": "...", "failed_commands": ["..."], "agy": {...}, "guard_denials": [...], "scope": {...}}],
 "last_check": {"scope": {...}, "commands": [...]},
 "tamper": {...} | null,
 "test_changes": {...},
 "hint": "..." | null}
```

`test_changes` 是相對任務起點的 `compare`（和 `check` 相同），只回報。`task` 狀態的 `step` 更新為 `autofix-passed` 或 `autofix-stopped`。

### 把 `fix` 的核心抽出來

`cmd_fix` 與 `after_agy_run` 現在會直接 `rc.emit`。改成：`after_agy_run` 回傳 `(code, out)` 而不印；新函式 `run_fix(repo, profile, task_id, notes_path, model=None, timeout=None, fresh=False, allow=(), force=False)` 做現在 `cmd_fix` 的全部事情並回傳 `(code, out)`；`cmd_fix`、`cmd_implement` 呼叫它們後自己 `rc.emit(out)` 並 `return code`。**既有指令的輸出與 exit code 完全不變**（既有測試都要照常通過）。`autofix` 用 `run_fix`。

### prompt

自動修正沿用既有的 `prompts/fix.md`／`prompts/fix-fresh.md`（修正指示就是 `autofix-{round}.md`），**不需要新模板**；清單裡的 `templates/prompts/autofix.md` 只有在你判斷既有模板的措辭會誤導時才新增，新增的話要在 `run_fix` 加參數選用，並寫明原因。

### SKILL.md（決策 4：先做成可選）

- `skills/rgs-main/SKILL.md`：在「實作」那一步之後加一小段（2–4 行）：可以改跑 `python -I <core>/scripts/rgs.py autofix --task <id>`（背景執行），它會自動做最多 `auto_fix_rounds` 輪「檢查 → 從失敗輸出產生修正指示 → 修正」；exit 0 才進入 Claude 審 diff；非 0 時讀 JSON 的 `reason`：`same_failure` 可以加 `--model gemini-4-neon-high` 再跑一次或由 Claude 寫修正指示，`test_tampering` 要先審 diff 再決定，`scope`、`secret_in_notes` 照既有規則處理。Claude 審查發現的語意問題照舊由 Claude 寫修正指示。
- `skills/rgs-pr/SKILL.md`：在 `run M<n>` 的步驟 3（實作）加同樣意思的一段，措辭配合該檔。
- 兩份都不要改動其他段落。

## 實作要點

1. `fake_agy.py` 新情境 `autofix_fix`：每次呼叫依 `FAKE_AGY_AUTOFIX` 的動作清單（以 `;` 分隔，第 n 次呼叫用第 n 個，超過就用最後一個）改檔案，動作格式 `write:<相對路徑>:<內容>`（內容裡的 `\n` 換成換行）或 `noop`。用 FAKE_AGY_DIR 的呼叫次數決定 n。如果 M8 已經讓 fake_agy 寫對話紀錄，這個情境的檔案改動不用經過 hook（和既有的 `implement` 情境一樣）。
2. `test_flow.py` 的 autofix 情境用暫存 repo，profile 的 `commands.quick` 設一條 Python 指令（例如 `python -c "import sys, calc; sys.exit(0 if calc.add(1, 2) == 3 else 1)"`，或一個小的 unittest），讓測試結果由 fake_agy 寫入的內容決定。指令要能在 Windows 與 POSIX 執行（profile 的 `shell` 照既有測試的設定方式）。
3. 指紋與錯誤段落的單元測試放 `test_autofix_notes.py`，竄改檢查放 `test_tamper_check.py`，都用固定字串或暫存 git repo，不呼叫 agy。

## 不要做

- 不要修改上面清單以外的檔案，包括 CLAUDE.md、README、`skills/rgs-core/references/`、`docs/`、`workflow.md`（文件由 Claude 在交付時更新）。
- 不要把 `autofix` 寫成 rgs-main、rgs-pr 的**預設**步驟（決策 4）。
- `check` 的 `test_changes` 不能影響 `ok` 或 exit code。
- 不要改 `fix` 既有的續寫／開新對話判斷，也不要改 `max_fix_rounds` 的語意（自動與人工修正共用 `round` 計數）。

## 驗收條件

1. 第一輪測試失敗、修正後通過 → exit 0，`result: passed`，`rounds` 有一筆，`round` 計數加 1，修正指示檔含失敗指令與錯誤段落。
2. 兩次檢查的指紋相同 → exit 6，`reason: same_failure`，`hint` 提到 `gemini-4-neon-high`。
3. 修正時刪掉 assert（測試因此通過）→ exit 6，`reason: test_tampering`，`tamper.assert_decrease` 指出檔案與前後行數；加 `--allow-test-changes` 時同一情境 exit 0。
4. 修正時加了 skip → exit 6，`reason: test_tampering`，`tamper.new_skips` 有那一行；修正時刪掉測試檔 → `tamper.deleted` 有那個檔。
5. 失敗輸出含像金鑰的字串 → exit 7，`reason: secret_in_notes`，agy 沒有被呼叫（calls 資料夾），JSON 不含金鑰原文。測試裡的假金鑰在執行時組出來，不要寫成字面值。
6. 修正改到清單外的檔案 → 下一次檢查 exit 4，`reason: scope`。
7. 只有格式問題（例如結尾沒有換行）時不停下，格式問題寫進修正指示。
8. `rounds` 用完仍失敗 → exit 9，`reason: rounds_exhausted`；下一輪會超過 `max_fix_rounds` → exit 6，`reason: max_fix_rounds`。
9. 修正呼叫失敗（fake 的 `error` 情境）→ exit 5，`reason: fix_failed`。
10. `check` 的 JSON 有 `test_changes`；即使 `hit` 為真，`ok` 與 exit code 也和沒有這個欄位時相同。
11. `excerpt`：抓得到 Traceback、unittest 的 `FAIL:`／`ERROR:` 段落；超過上限時有「以下省略」說明；找不到錯誤行時取最後 60 行。
12. `fingerprint`：只差在絕對路徑、行號、耗時、記憶體位址、暫存資料夾名稱的兩份輸出，指紋相同；失敗的測試名稱不同時指紋不同。
13. 既有的 `implement`、`fix` 測試全部照常通過（輸出與 exit code 不變）；兩個測試資料夾全部通過。

## 必要測試

| 測試檔 | 案例 | 對應驗收條件 |
| :-- | :-- | :-- |
| `test_flow.py` | autofix：失敗→通過、同指紋、刪 assert（含 `--allow-test-changes`）、加 skip、刪測試檔、金鑰、清單外、只有格式問題、輪數用完、超過 `max_fix_rounds`、修正呼叫失敗 | 1–9 |
| `test_flow.py` | `check` 的 `test_changes` 不影響 `ok` | 10 |
| `test_autofix_notes.py` | `excerpt` 三種輸出與截斷；`fingerprint` 的正規化與測試名稱 | 11、12 |
| `test_tamper_check.py` | `compare` 的三種偵測；新檔不算減少；同內容的既有 skip 不算新增；`snapshot_at` 讀 git ref；二進位檔略過 | 3、4 |

每個停下的情境都要斷言 exit code、`reason` 與 JSON 裡對應的細節欄位（教訓 2、7、9）。

## 先前里程碑的教訓

1. 錯誤案例要同時斷言種類與內容（教訓 2、9）；每個 `reason` 都要有自己的測試。
2. 每個測試情境都要真的觸發到（教訓 6）：例如「agy 沒有被呼叫」要用 fake_agy 的 calls 資料夾斷言。
3. 多個提早結束的分支不要各自以長參數列收尾；用一個結果 dict 集中印出（教訓 10）。`autofix` 有九種停下的原因，特別注意這條。
4. 測試裡的假金鑰在執行時組出來，不要寫成字面值（知識庫機密規則）。
5. 測試的 `setUp` 要先建立它用到的資料夾（教訓 8）。
6. 判斷規則（錯誤行、assert、skip 的正規表示式）先用真與假的案例清單想一遍再寫（教訓 14）：例如 `self.assertEqual(` 與 `assert x == 1` 要算，`assertion_count = 0` 這種變數名稱不能算；`@skip` 要算，`skip_list = []` 不能算。測試要包含這些反例。
7. 腳本只用標準函式庫；子程序的 stdin 用 `subprocess.DEVNULL`；直譯器用 `sys.executable`；跨平台，不依賴 bash。
8. 「拿不到資料就擋下」的檢查，要逐一列出拿不到資料的每條路徑（欄位缺少或是 None、ID 和預期不同、逾時、格式改變、讀檔失敗），每一條都決定是擋下還是放行，並各有一個測試；M8 第一版漏了三條，都是合併閘門抓到的（教訓 19）。
