# M11：合併閘門審查附上影響面索引

> /rgs-pr 的里程碑規格（更新計畫 `docs/rgs/update-plan.md` 的 M11，舊稿編號 M2）。

| 項目 | 內容 |
| :-- | :-- |
| 對應需求 | 更新計畫第 3 節（`rgs-audit` 改成強化 `review.py`）、第 4 節 M11 |
| 相依 | M10（堆疊在 `feat/m10-autofix` 上：同樣改 `rgs.py` 的 `check`、`rgs_common.py` 的 `DEFAULT_PROFILE`） |
| 分支 | `feat/m11-impact-index` |

## 目標

`review.py` 的審查者能讀整個 repo，但不知道該先看哪裡：diff 改了一個函式的簽名，呼叫它的檔案不在 diff 裡，審查者很容易漏看。這個里程碑新增一份確定性的「改動到的定義 → 在 repo 裡的使用處」索引（純 Python 加 `git grep`，不呼叫 agy、不花額度），附進合併閘門審查的輸入，並在 `rgs.py check` 回報「被刪除或改簽名、而且在改動檔以外還有使用處」的符號數，讓 rgs-main 決定要不要跑 `--gate`。

## 可修改的檔案

- `skills/rgs-core/scripts/impact_index.py`（新檔）
- `skills/rgs-core/scripts/review.py`：產生 `impact.md` 放進審查輸入
- `skills/rgs-core/templates/prompts/review.md`：要求 correctness、architecture 先檢查索引
- `skills/rgs-core/scripts/rgs.py`：`check` 的 `impact`
- `skills/rgs-core/scripts/rgs_common.py`：`DEFAULT_PROFILE` 加 `review.exclude`
- `skills/rgs-main/SKILL.md`：`--gate` 的建議規則
- `skills/rgs-core/tests/test_impact_index.py`（新檔）
- `skills/rgs-core/tests/test_flow.py`
- `skills/rgs-core/tests/test_github.py`（`review.py` 的既有測試所在處；若在別的檔案，改那個檔案）

## 設計

### `impact_index.py`

```python
def changed_definitions(repo, base, head=None) -> list[dict]
def usages(repo, symbol, exclude, ref=None) -> list[str]
def build(repo, base, head=None, exclude=(), limits=LIMITS) -> dict
def render(index) -> str          # markdown
```

`head=None` 表示工作目錄（包含尚未 commit 的改動，也包含未追蹤的新檔；做法：`git diff <base>` 加上 `git ls-files --others --exclude-standard` 列出的新檔內容當成「新增」）。`head` 是 ref 時用 `git diff <base>...<head>`。

**找改動到的定義**：讀 unified diff（`git -c core.quotepath=off diff --no-color --no-renames -U0`；`--no-renames` 讓改名的檔案拆成刪除與新增，舊檔的定義才會出現在 `-` 行），對 `-`、`+` 行套用定義的正規表示式，取出符號名稱：

| 語言／形式 | 正規表示式（`name` 群組） |
| :-- | :-- |
| Python | `^\s*(?:async\s+)?def\s+(?P<name>\w+)\s*\(`、`^\s*class\s+(?P<name>\w+)\b` |
| Kotlin | `\bfun\s+(?:<[^>]*>\s*)?(?:\w+\.)?(?P<name>\w+)\s*\(`、`\b(?:class|interface|object)\s+(?P<name>\w+)\b` |
| JS／TS | `\bfunction\s*\*?\s*(?P<name>\w+)\s*\(`、`\b(?:const|let|var)\s+(?P<name>\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>`、`\b(?:class|interface)\s+(?P<name>\w+)\b` |
| Go | `^\s*func\s+(?:\([^)]*\)\s*)?(?P<name>\w+)\s*\(`、`\btype\s+(?P<name>\w+)\s+(?:struct|interface)\b` |
| Java／C# | `\b(?:class|interface|struct|enum|record)\s+(?P<name>\w+)\b` |

每個符號依它在 diff 裡出現的情況分類：

- **刪除**（`removed`）：只出現在 `-` 行。
- **簽名變更**（`changed`）：`-` 與 `+` 行都有，而且整行（去掉前後空白）不同。
- **新增**（`added`）：只出現在 `+` 行。
- `-`、`+` 行完全相同（只是搬動）不列。
- 名稱少於 3 個字元、或是 `__init__` 這類以雙底線開頭結尾的名稱，不列（太常見，`git grep` 會得到大量雜訊）。

每個項目：`{'symbol': ..., 'kind': 'removed'|'changed'|'added', 'files': [定義所在的檔案]}`，依 `removed`、`changed`、`added`，再依符號名稱排序。

**找使用處**：`git grep -n -w -I -e <symbol>`（`ref` 是 None 時搜工作目錄並加 `--untracked`，否則搜那個 ref）。結果每行 `路徑:行號: 片段`，片段去掉前後空白、最多 160 字元。排除：

- 符合 `exclude` 的路徑（`rc.match_any`）；`exclude` 由呼叫端組成：profile 的 `secrets.deny_read`、`worktree_copy`，加上新的 `review.exclude`。
- 定義那一行本身（同檔同行、內容符合定義的正規表示式）。

**片段掃描機密**：每個使用處的片段在放進結果前用 `secret_scan.scan_text(片段, profile)` 檢查（`build` 加參數 `profile=None`，`None` 時用 `rc.DEFAULT_PROFILE`），命中就把片段換成 `<redacted: possible secret>`，路徑與行號照列。索引會寫進給 agy 的輸入，也會印到 stdout（`--json`）。

`git grep` 只搜 git 追蹤或 `--untracked` 列出的檔案，不會跟著符號連結進入資料夾。未追蹤新檔的內容由 `changed_definitions` 自己讀檔、每行當成 `+` 行；讀檔前用 `os.path.realpath` 確認真實路徑在 repo 內、檔案本身不是符號連結、而且不符合 `exclude`，否則略過（教訓 9）。不要用 `git diff --no-index` 或 `/dev/null`。為此 `changed_definitions` 加參數 `exclude=()`，`build` 往下傳。

**上限**（`LIMITS = {'symbols': 30, 'per_symbol': 20, 'bytes': 6144}`）：最多列 30 個符號（`removed`、`changed` 優先）、每個符號最多 20 處、`render` 的全文最多 6 KB。被截掉的要寫明：符號超過時最後寫 `另有 N 個符號未列出`；某個符號的使用處超過時寫 `另有 N 處未列出`；全文超過時在截斷處寫 `（索引超過 6 KB，以下省略）`。

**`build` 回傳**：

```python
{'base': ..., 'head': ... or 'WORKTREE',
 'symbols': [{'symbol', 'kind', 'files', 'usages': [...], 'usages_total': N, 'external': N}],
 'omitted_symbols': N,
 'external_callers': N}
```

`external` 是使用處中、路徑不在「這次改動的檔案」裡的筆數；`external_callers` 是 `kind` 為 `removed` 或 `changed`、而且 `external > 0` 的符號數。

**`render`**：markdown，開頭說明「這份索引由 `git grep` 產生，只是審查的起點：動態呼叫、反射、字串組出的名稱不會被列出，索引外仍可能有使用處」；接著每個符號一節：`### <symbol>（刪除／簽名變更／新增；定義在 <files>）`，下面列使用處（每行一個 code span），改動檔以外的使用處前面標 `[外部]`。

**當腳本執行**：`python -I impact_index.py --base <ref> [--head <ref>] [--json]`：在目前 repo 執行，印 markdown（`--json` 時印 `build` 的結果）。exit 0。

### `review.py`

組審查輸入時，用和 diff 相同的範圍產生索引：

- `--pr`：`base` 是 PR 的 base。做法：
  - 現有的 `gh pr view` 欄位加上 `baseRefName`（只多要一個欄位，其他不變）。
  - `git rev-parse --verify <remote>/<baseRefName>` 失敗時，先 `git fetch -q <remote> <baseRefName>` 再試一次，仍失敗就算索引失敗（見下）。
  - `base` 用 `git merge-base <remote>/<baseRefName> <headRefOid>`；`head` 是 `headRefOid`。
- `--task`（沒有 `--diff-base`）：`base` 是 `git merge-base <task base> HEAD`（在任務 worktree 算），`head=None`、`repo` 用任務 worktree。
- `--diff-base`：`base` 是 `--diff-base`，`head` 是 `--head` 解析出的 commit。

結果 `render` 後放進 `inputs['impact.md']`（和其他輸入一起寫進 `.rgs-review/` 與 run dir）。`exclude` 照上面組成。索引產生的整段（取得 base、`build`、`render`）包在一個 `try`，`except Exception`；失敗（例如 `git grep` 出錯、拿不到 base、`baseRefName` 缺少）時不要讓審查失敗：`impact.md` 寫一行「索引產生失敗：<錯誤前 200 字元>」，摘要 JSON 加 `impact_error`。

`templates/prompts/review.md` 的輸入清單加一項「影響面索引：`{{impact}}`」，步驟 1 的子代理分工後面加一句：correctness 與 architecture 兩個子代理要**先逐一檢查索引列出的使用處**（特別是標 `[外部]` 的），確認它們和新的定義相容，結論附 `file:line`；索引只是起點，不是完整清單。`review.py` 傳入 `impact=ref('impact.md')`。

### `rgs.py check`

`cmd_check` 的 JSON 加 `impact: {'external_callers': N, 'symbols': [只列 removed、changed 且 external > 0 的符號名稱]}`，用任務 worktree、`base` 同 `test_changes` 的 merge-base、`head=None`。**只回報，不影響 `ok` 與 exit code**。索引失敗時 `impact` 是 `{'error': '...'}`。

### profile

`DEFAULT_PROFILE` 加 `'review': {'exclude': []}`。（本 repo 的 profile 之後由 Claude 設成 `["docs/origins/**"]`，不在這個里程碑。）

### `skills/rgs-main/SKILL.md`

在提到 `--gate` 的那一步（「選用 `--gate`（使用者指定，或變更涉及安全、資料遷移等高風險）」）補上：`check` 的 `impact.external_callers` 大於 0（有被刪除或改簽名的定義在改動檔以外還有使用處）時，也建議跑 `--gate`，並把 `impact.symbols` 告訴使用者。只改那一句附近，不要動其他段落。

## 實作要點

1. 測試用暫存 git repo（`helpers.make_repo` 或自己 `git init`），commit 一個 `lib.py`（定義 `def compute(a, b)`、`class Helper`）與一個 `app.py`（呼叫 `compute(1, 2)`、使用 `Helper()`），再改工作目錄做各種情境。
2. `git grep` 在 Windows 的路徑分隔是 `/`；輸出用 `rc.decode_output` 或 `encoding='utf-8', errors='replace'` 讀。
3. 不要依賴 `git grep` 的 `-P`（有些 Git for Windows 沒有 PCRE）；`-w` 加 `-e` 就夠。
4. `review.py` 的測試用既有的 fake gh／fake agy，斷言 `.rgs-review/impact.md` 有寫出（可以從 run dir 的副本讀）、prompt 含 `impact.md` 的路徑。

## 不要做

- 不要修改上面清單以外的檔案，包括 CLAUDE.md、README、`skills/rgs-core/references/`、`docs/`、本 repo 的 `.rgs/profile.json`。
- 不要呼叫 agy 產生索引；不要讓索引影響 `check` 的 `ok`。
- 不要為了索引改 `review.py` 既有的 diff 取得方式、worktree 建立方式與輸出欄位（只新增 `impact_error`）。

## 驗收條件

1. 改名：`compute` 改成 `calculate` → `compute` 是 `removed`、`calculate` 是 `added`；`compute` 的使用處列出 `app.py:<行號>`，`external_callers` 為 1。
2. 改簽名：`def compute(a, b)` 改成 `def compute(a, b, c)` → `changed`，使用處列出 `app.py`，`external_callers` 為 1。
3. 刪除函式 → `removed`；只搬動位置（同一行內容）→ 不列。
4. 使用處在 `secrets.deny_read`、`worktree_copy` 或 `review.exclude` 符合的路徑 → 不列。
5. 上限：超過 30 個符號、某符號超過 20 處、全文超過 6 KB，各自有對應的省略說明，數字正確。
6. 未追蹤的新檔裡的定義會被列為 `added`。
7. `review.py --task` 的審查輸入有 `impact.md`，prompt 含它的路徑；索引失敗時審查照常進行，摘要有 `impact_error`。
8. `rgs.py check` 的 JSON 有 `impact.external_callers`；值大於 0 時 `ok` 與 exit code 不受影響。
9. 兩個測試資料夾全部通過。

## 必要測試

| 測試檔 | 案例 | 對應驗收條件 |
| :-- | :-- | :-- |
| `test_impact_index.py` | 改名、改簽名、刪除、搬動、排除、上限（三種）、未追蹤新檔、短名稱與雙底線名稱不列、`render` 的說明文字與 `[外部]` 標記、`--json`、片段含像金鑰的字串時遮罩（假金鑰在執行時組出來） | 1–6 |
| `test_github.py`（或 `review.py` 的既有測試檔） | `--task` 有 `impact.md`；`--pr` 也有 `impact.md`（fake gh 的 `baseRefName`）；索引失敗（例如把 `impact_index.build` 換成會丟例外的版本，或傳入不存在的 base）時有 `impact_error` | 7 |
| `test_flow.py` | `check` 的 `impact` 欄位，`external_callers > 0` 時 `ok` 不變 | 8 |

## 先前里程碑的教訓

1. 錯誤案例要同時斷言種類與內容（教訓 2、9）。
2. 規格要求的每個行為都要有斷言（教訓 7），包括上限說明裡的數字。
3. 測試的 `setUp` 要先建立它用到的資料夾（教訓 8）。
4. 判斷規則（定義的正規表示式、分類規則）先用真與假的案例想一遍（教訓 14）：例如 `def compute(` 要抓，`# def compute` 這種註解行可以接受被抓到（索引寧可多列），但 `undefined(` 不能被當成 `def`。
5. 腳本只用標準函式庫；子程序的 stdin 用 `subprocess.DEVNULL`；跨平台，不依賴 bash。
6. 「拿不到資料就擋下」的檢查，要逐一列出拿不到資料的每條路徑（欄位缺少或是 None、ID 和預期不同、逾時、格式改變、讀檔失敗），每一條都決定是擋下還是放行，並各有一個測試；M8 第一版漏了三條，都是合併閘門抓到的（教訓 19）。
7. 用 `git diff` 列出改動的檔案時加 `--no-renames`：git 預設偵測改名，只列新檔名，舊檔名會被漏掉（M10 合併閘門）。
8. 會印到 stdout 或寫進 prompt 的外部輸出（測試輸出、程式碼片段）都要先用 `secret_scan.scan_text` 檢查，命中就遮罩；不能只檢查其中一條路徑（M10 合併閘門）。
9. 讀 worktree 裡的檔案（包括未追蹤的新檔）前，先用 `os.path.realpath` 確認真實路徑仍在 worktree 內，並略過符號連結；只檢查最後一段是不是連結不夠，父層資料夾也可能是連結或 junction（M10 合併閘門）。
10. 截取長文字給模型或印到 stdout 時，段落太多也要保留至少一段完整的錯誤行，不要把預算平均分到每段都只剩上下文（M10 合併閘門）。
