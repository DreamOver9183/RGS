# 腳本參考

一律在專案目錄（主 checkout 或任務 worktree 內皆可）執行 `python -I <core>/scripts/<name>.py …`。每個指令都在 stdout 印出一個 JSON 摘要；先看 exit code，再看摘要。

## Exit code

| code | 意義 | 該怎麼做 |
| --: | :-- | :-- |
| 0 | 成功 | 繼續 |
| 2 | 參數錯誤（argparse），或 agy 參數／模型不合規（`call_agy` 的檢查） | 修正指令；實作模型必須以 `gemini-` 開頭，審查、批次、摘要的模型可以是 `gemini-`、`gpt-oss-`、`claude-` 開頭 |
| 3 | 所有模型都額度用完 | ⚠️ 回報使用者，問要換模型或稍後再試 |
| 4 | 有檔案超出允許清單，或格式問題 | 看 `scope.outside_allowed`／`formatting`；寫修正指示，或用 `fix --allow` 擴充清單（要有理由） |
| 5 | agy 沒有可用結果（timeout、錯誤、模型不存在、空回應、guard 沒有執行、沒有改任何檔案） | 看 `agy.kind`、`agy.detail` 與 `.rgs/runs/<task>/*.err`；可重跑一次，再失敗就回報。`agy.kind` 是 `guard_failed` 時，這一輪的改動不可信：丟棄或逐行審查，先查明 hook 為什麼沒跑（`detail`）再重跑 |
| 6 | 修正輪數超過上限 | 停下來問使用者 |
| 7 | 偵測到機密或受保護檔案被 stage | 不要 commit；查明來源並移除 |
| 8 | rebase 衝突 | commit 仍保留在任務分支；回報使用者 |
| 9 | 建置或測試失敗 | 看 `commands[].log`，把錯誤原文寫進修正指示 |
| 10 | push 或 `gh pr create` 被拒 | 看 `stderr`；不要 force push |

## rgs.py

| 子指令 | 用途 | 重要參數 |
| :-- | :-- | :-- |
| `prepare --task ID --spec FILE` | 開 worktree 與分支、安裝 guard、記錄 state | `--flow main\|pr`、`--branch`（pr 流程用 `feat/m1-x`）、`--base`、`--stack-on TASK` |
| `implement --task ID` | Gemini 依 spec 實作（背景執行） | `--model`、`--timeout` |
| `diff --task ID` | 把目前所有變更（含新檔）寫成 diff 檔供審查 | |
| `fix --task ID --notes FILE` | Gemini 依修正指示修改 | `--allow PATH`（擴充可改檔案）、`--fresh`（開新對話）、`--force`（超過上限仍執行） |
| `check --task ID` | 範圍檢查 + profile 指令 | `--level quick\|verify\|all`、`--ignore GLOB` |
| `land --task ID --message-file F` | /rgs-main：commit、必要時 rebase 並重跑 quick、fast-forward push 到 base、同步主 checkout、移除 worktree | `--skip-tests` |
| `ship --task ID --message-file F [--title T --body-file B]` | /rgs-pr：commit、push 分支、開 PR（已有 PR 時只 push，不需要 `--title`／`--body-file`） | `--allow`、`--draft`、`--no-pr` |
| `retarget --task ID` | /rgs-pr：父任務的 PR 合併後，把堆疊的任務與它的 PR 改到 base 分支；squash／rebase 合併時先 rebase 再 `--force-with-lease` 推送 | `--force`（不檢查父 PR 是否已合併） |
| `cleanup --task ID` | 移除 worktree 與 guard | `--delete-branch` |
| `status [--task ID]` | 列出任務狀態，供中斷後續跑 | |

`implement` 與 `fix` 的摘要欄位：

- `agy.kind`：`ok`、`timeout`、`error`、`quota`、`model_unavailable`（模型不在 `agy models` 的清單，例如已下架；和 `quota` 一樣換下一個模型，清單全部失敗時 exit 5）、`empty`、`guard_failed`（guard 沒有經手每一個工具呼叫：呼叫前自我測試失敗時 agy 沒有啟動；呼叫後才發現時 agy 已經執行過）
- `guard_failed`：只在 `agy.kind` 是 `guard_failed` 時出現，內容同 `agy.detail`
- `agy.conversation_id`、`agy.usage`
- `response_file`：Gemini 的回覆全文（看它說做不到什麼）
- `guard_denials`：被 guard 擋下的操作（Gemini 想做但被禁止的事）
- `scope`：`changed`、`outside_allowed`、`formatting`
- `main_checkout_changed_during_run`：主 checkout 在執行期間被改動（應為 false）

`implement` 與 `fix` 每次執行前，會把輸入檔（`spec.md`、`implementer-rules.md`，`fix` 另有 `fix-<k>.md`，開新對話時還有 `before-fix-<k>.diff`）從 `.rgs/runs/<task>/` 複製到 worktree 內的 `.rgs-task/`（用 `.git/info/exclude` 排除），並重寫 guard 的設定。prompt、規則與 agy 參數只出現 worktree 內的路徑（不再 `--add-dir` run dir），guard 的讀取範圍也只有這個 worktree，實作者不會因為路徑而去讀主 checkout。`check` 的範圍檢查略過 `.rgs-task/`，`land`／`ship` 也不會把它 commit 進去；worktree 移除時它會一起刪掉。run dir 仍保留所有輸入檔、agy 輸出（`<label>.prompt.md`、`.json`、`.err`、`.response.md`）與這一輪的 `<label>.guard.log`（`<label>` 是 `implement` 或 `fix-<k>`）。要改規格就改 `.rgs/runs/<task>/spec.md`，下一次 `implement`／`fix` 會複製過去。

## review.py

```
review.py --pr N [--task ID] [--note FILE] [--ledger docs/rgs/reviews/PR-N.md] [--post]
review.py --task ID [--note FILE]                  # 尚未 commit 的任務變更（/rgs-main --gate）
review.py --diff-base REF [--head REF]             # 任意本地範圍
```

摘要：`verdict`（腳本依 findings 重算：有 blocker/major 就是 `CHANGES_REQUESTED`）、`model_verdict`、`counts`、`report`（Markdown）、`ledger`、`posted`／`comment_url`（`--post` 成功時）或 `post_error`（留言失敗；審查結果仍有效，exit 仍是 0）。exit 0 只代表審查有產出，**通過與否看 `verdict`**。

審查在 detached worktree `<repo>.rgs/review-<label>` 進行。輸入檔（`pr.diff`、`spec.md`、`note.md`、`reviewer-rules.md`、`schema.json`）放在 worktree 內的 `.rgs-review/`（用 `.git/info/exclude` 排除），prompt 與 agy 參數只出現 worktree 內的路徑，guard 的讀取範圍也只有這個 worktree，審查者不會因為路徑而去讀主 checkout。審查結束後 worktree 會被移除；輸入檔副本、agy 輸出（`agy.prompt.md`、`agy.json`、`agy.err`）、`guard.log`、`review.json`、`review.md` 都留在 `.rgs/runs/<task>/review-<n>/`。

## facet_review.py

完成**一次送審**（一份計畫、一個角度、一輪），把結果整理成一行 JSON 印在 stdout，並在 run 目錄留下完整紀錄。換模型在這裡做（design D-22）：依 `--models` 的順序呼叫，前一個模型回 `timeout`、`agy_error`、`empty_output`、`parse_error`、`schema_error` 才換下一個；`workspace_modified` 與呼叫 agy 之前就發現的錯誤立刻結束。多輪迴圈由 SKILL.md 負責，腳本回非 `ok` 時 SKILL.md 不再重試。

### 用法

```text
python -I <facet>/scripts/facet_review.py --plan-file <計畫檔> --lens logic|gaps|verifiability --round <N> --models <M1,M2,...>
                                         [--timeout 900] [--session <ID>] [--run-dir <資料夾>] [--repo <專案資料夾>] [--prior-stdin]
```

### 參數表

| 參數 | 說明 |
| :-- | :-- |
| `--plan-file` | 必填。計畫檔；只送出 `<!-- facet:appendix -->` 之前的內容 |
| `--lens` | 必填。`prompt.LENSES` 之一（`logic`、`gaps`、`verifiability`） |
| `--round` | 必填。從 1 起算的整數 |
| `--models` | 必填（`--model` 是別名）。以逗號分隔的替補清單，依序嘗試；每個 ID 都必須以 `gemini-`、`gpt-oss-` 或 `claude-` 開頭，有一個不合規就回 `forbidden_flag`、不呼叫 agy。重複與空白會被去掉 |
| `--timeout` | 秒，預設 900。正整數，每個模型各自計算。一次審查可能超過 Bash 前景 10 分鐘的上限，SKILL.md 一律在背景執行 |
| `--session` | 預設取環境變數 `CLAUDE_SESSION_ID`，沒有時用 `'manual'`。只允許英數、`-`、`_`、`.`，不能是 `.` 或 `..` |
| `--run-dir` | 預設 `os.path.join(tempfile.gettempdir(), 'rgs-facet', <session>)` |
| `--repo` | 預設目前工作目錄。用來做呼叫前後的快照比對 |
| `--prior-stdin` | 第二輪起必須加：從 stdin 讀前輪處置 JSON |

### status 與 exit code

回報的是最後一個嘗試的模型的結果；會換模型的 status 出現在最終結果，代表清單裡每個模型都失敗了。

| status | exit | 說明 |
| :-- | --: | :-- |
| `ok` | 0 | 拿到合法的 verdict |
| `timeout` | 2 | agy 執行逾時 |
| `agy_error` | 3 | agy 回報錯誤、quota 用盡或模型不存在；或找不到 agy |
| `empty_output` | 4 | agy 沒有回傳 structured_output |
| `parse_error` | 5 | structured_output 是字串且解析 JSON 失敗 |
| `schema_error` | 5 | verdict schema 驗證失敗 |
| `workspace_modified` | 6 | 呼叫期間 repo 或工作區有變動（優先於呼叫 agy 之後的所有其他 status） |
| `guard_failed` | 11 | guard 沒有經手每一個工具呼叫（呼叫前自我測試失敗，或呼叫後讀 agy log、對照對話紀錄時發現）；不換模型 |
| `secret_suspected` | 7 | 計畫內容疑含機密；不呼叫 agy |
| `forbidden_flag` | 8 | agy 參數不合規，或清單中有審查者不能用的模型；不呼叫 agy |
| `plan_too_long` | 9 | 計畫內容組出之 prompt 超過長度限制；不呼叫 agy |
| `usage_error` | 10 | 命令列參數錯誤、檔案不存在或前輪資料格式錯誤；不呼叫 agy |

### call 目錄的檔案

每次呼叫的紀錄放在 `<run-dir>/r<N>-<lens>/`：

- `prompt.md`：送給審查者的 prompt 全文
- `prior.json`：前輪處置資料（第二輪起由 `--prior-stdin` 讀入）
- `schema.json`：該輪審查使用的 JSON schema（第二輪起將 `resolved` 設為必填）
- `agy.prompt.md`：實際傳給 agy 的 prompt
- `agy.json`：agy 的 stdout 輸出
- `agy.err`：agy 的 stderr 輸出
- `agy.log`：agy 的 log 檔副本（解析出的模型 label）
- `agy-2.*`、`agy-3.*`…：換到第 2、3…個模型時的同一組檔案（對應 `attempts[].raw`）
- `guard.log`：sealed 工作區中的 guard 決策紀錄
- `meta.json`：本次呼叫的完整中繼資料（狀態、exit code、模型清單與每次嘗試、耗時、快照變更等）

`<run-dir>/model-skips.json` 記錄同一個 session 中額度用完或逾時的模型：之後的送審在 2 小時內先跳過它們（逾時只在這次的 `--timeout` 不大於當時的值時跳過）；全部都會被跳過時就不跳過。成功後刪除該模型的紀錄。

### stdout 的欄位（除了 verdict 與 findings）

| 欄位 | 說明 |
| :-- | :-- |
| `requested_model` | 最後一個嘗試的模型，`ok` 時就是產出 verdict 的模型 |
| `reported_model` | 這個模型在 agy log 中的 label（agy 用戶端解析，伺服器端未確認），沒有時是 `null` |
| `models` | 這次的替補清單 |
| `attempts` | 每次嘗試：`model`、`status`、`detail`、`reported_model`、`duration_s`、`raw`（檔名前綴） |
| `skipped` | 因先前失敗而跳過的模型與原因（`quota`／`model_unavailable`／`timeout`） |
| `fallback_used` | `requested_model` 不是清單第一個時為 `true` |
| `cross_model` | `requested_model` 是 `claude-` 開頭時為 `false`：這個角度不是跨模型審查 |

## 其他

| 腳本 | 用途 |
| :-- | :-- |
| `doctor.py [--quick] [--flow main\|pr\|facet] [--models <M1,M2,...>] [--init] [--probe] [--json]` | 環境檢查（含 git 身分：沒有 user.name／user.email 時 `land`／`ship` 無法 commit）；`agy models` 逐一檢查 `implementer`、`reviewer`、`batch`、`digest` 的模型：某個角色全部不在清單時 fail，部分不在時 warn；額度表來自 `agy usage --json`，任一額度小於等於 5% 時 warn；`--probe`（`--flow main|pr`，用真的 agy、花少量額度）在拋棄式 repo 跑審查者與實作者的最小呼叫，guard 沒有放行讀取、沒有擋下清單外的寫入，或出現 guard 不認得的工具名稱時回報；`--init` 產生 `.rgs/profile.json` 草稿並列出可加的權限規則；`--flow facet --models <M1,M2,...>`（`--model` 是別名）不需要 git repo，檢查 Python、agy、模型 ID 與額度，給 rgs-facet 用：模型前綴不合規或清單中沒有任何模型出現在 `agy models` 時 fail，只有部分替補模型不在清單時 warn |
| `scope_check.py --task ID` | 單獨跑範圍檢查 |
| `secret_scan.py [--cwd DIR] [--files …]` | 掃描 staged diff 或指定檔案 |
| `batch.py …` | 大量資料批次，見 `delegation.md` |
| `digest.py …` | 長文件／log 摘要，見 `delegation.md` |

`doctor.py --init` 列出的權限規則是指令前綴，例如 `Bash(python -I C:/tools/rgs-core/scripts/rgs.py:*)`。`<core>` 路徑含空白時（例如 `D:/Claude Code/…`），規則裡的路徑會加上雙引號：`Bash(python -I "D:/Claude Code/…/scripts/rgs.py":*)`。這時執行腳本也要寫成 `python -I "<core>/scripts/<name>.py" …`（雙引號、正斜線），和規則一字不差，否則規則對不上，每次仍會詢問權限。

## 測試

```
python -m unittest discover -s <core>/tests
```

測試用 `tests/fake_agy.py` 代替 agy（環境變數 `RGS_AGY`），不會消耗 Gemini 額度；用 `tests/fake_gh.py` 代替 GitHub CLI（環境變數 `RGS_GH`），以本機 bare remote 模擬 PR、留言與改 base。
