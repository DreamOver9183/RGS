# 腳本參考

一律在專案目錄（主 checkout 或任務 worktree 內皆可）執行 `python -I <core>/scripts/<name>.py …`。每個指令都在 stdout 印出一個 JSON 摘要；先看 exit code，再看摘要。

## Exit code

| code | 意義 | 該怎麼做 |
| --: | :-- | :-- |
| 0 | 成功 | 繼續 |
| 1 | 其他錯誤：找不到任務、profile 或 spec 有問題、git 指令失敗等（JSON 的 `error` 說明原因）；`doctor.py` 有 `fail` 的檢查 | 看 `error` 修正後重跑；`doctor.py` 看 `checks` 裡 `fail` 的項目 |
| 2 | 參數錯誤（argparse），或 agy 參數／模型不合規（`call_agy` 的檢查） | 修正指令；實作模型必須以 `gemini-` 開頭，審查、批次、摘要的模型可以是 `gemini-`、`gpt-oss-`、`claude-` 開頭 |
| 3 | 所有模型都額度用完 | ⚠️ 回報使用者，問要換模型或稍後再試 |
| 4 | 有檔案超出允許清單，或格式問題 | 看 `scope.outside_allowed`／`formatting`；寫修正指示，或用 `fix --allow` 擴充清單（要有理由） |
| 5 | agy 沒有可用結果（timeout、錯誤、模型不存在、空回應、guard 沒有執行、沒有改任何檔案） | 看 `agy.kind`、`agy.detail` 與 `.rgs/runs/<task>/*.err`；可重跑一次，再失敗就回報。`agy.kind` 是 `guard_failed` 時，這一輪的改動不可信：丟棄或逐行審查，先查明 hook 為什麼沒跑（`detail`）再重跑 |
| 6 | 修正輪數超過上限；`autofix` 偵測到測試被竄改或兩次失敗的樣子相同；`tamper_check.py` 偵測到竄改 | 停下來問使用者；`autofix` 看 JSON 的 `reason` |
| 7 | 偵測到機密或受保護檔案被 stage | 不要 commit；查明來源並移除 |
| 8 | rebase 衝突 | commit 仍保留在任務分支；回報使用者 |
| 9 | 建置或測試失敗（`autofix`：輪數用完仍失敗） | 看 `commands[].log`，把錯誤原文寫進修正指示 |
| 10 | push 或 `gh pr create` 被拒 | 看 `stderr`；不要 force push |

## rgs.py

| 子指令 | 用途 | 重要參數 |
| :-- | :-- | :-- |
| `prepare --task ID --spec FILE` | 開 worktree 與分支、安裝 guard、記錄 state | `--flow main\|pr`、`--branch`（pr 流程用 `feat/m1-x`）、`--base`、`--stack-on TASK` |
| `implement --task ID` | Gemini 依 spec 實作（背景執行） | `--model`、`--timeout` |
| `diff --task ID` | 把目前所有變更（含新檔）寫成 diff 檔供審查 | |
| `fix --task ID --notes FILE` | Gemini 依修正指示修改 | `--allow PATH`（擴充可改檔案）、`--fresh`（開新對話）、`--force`（超過上限仍執行）、`--model`、`--timeout` |
| `autofix --task ID` | 選用：自動做最多 `agy.auto_fix_rounds` 輪「檢查 → 從失敗輸出產生修正指示 → `fix`」（背景執行） | `--rounds N`、`--level quick\|verify`、`--model`、`--timeout`、`--allow-test-changes` |
| `check --task ID` | 範圍檢查 + profile 指令；另回報 `test_changes`（相對任務起點的測試竄改比對）與 `impact`（被刪除或改簽名、而且在改動檔以外還有使用處的符號數 `external_callers` 與名稱 `symbols`；失敗時是 `{"error": ...}`），兩者都只回報、不影響 `ok` | `--level quick\|verify\|all`、`--ignore GLOB` |
| `land --task ID --message-file F` | /rgs-main：commit、必要時 rebase 並重跑 quick、fast-forward push 到 base、同步主 checkout、移除 worktree | `--skip-tests` |
| `ship --task ID --message-file F [--title T --body-file B]` | /rgs-pr：commit、push 分支、開 PR（已有 PR 時只 push，不需要 `--title`／`--body-file`） | `--allow`、`--draft`、`--no-pr` |
| `retarget --task ID` | /rgs-pr：父任務的 PR 合併後，把堆疊的任務與它的 PR 改到 base 分支；squash／rebase 合併時先 rebase 再 `--force-with-lease` 推送 | `--force`（不檢查父 PR 是否已合併） |
| `cleanup --task ID` | 移除 worktree 與 guard | `--delete-branch` |
| `status [--task ID]` | 列出任務狀態，供中斷後續跑 | |
| `status --metrics` | 彙整 `.rgs/metrics.jsonl`：各模型的呼叫數、成功率、耗時與 token 中位數，各步驟次數，`autofix` 一次通過率與停下原因，每個任務的人工與自動修正輪數；沒有紀錄時印說明 | `--since 30d\|12h\|90m`（格式錯 exit 2）、`--json` |

`implement` 與 `fix` 的摘要欄位：

- `agy.kind`：`ok`、`timeout`、`error`、`quota`、`model_unavailable`（模型不在 `agy models` 的清單，例如已下架；和 `quota` 一樣換下一個模型，清單全部失敗時 exit 5）、`empty`、`guard_failed`（guard 沒有經手每一個工具呼叫：呼叫前自我測試失敗時 agy 沒有啟動；呼叫後才發現時 agy 已經執行過）
- `guard_failed`：只在 `agy.kind` 是 `guard_failed` 時出現，內容同 `agy.detail`
- `agy.conversation_id`、`agy.usage`
- `response_file`：Gemini 的回覆全文（看它說做不到什麼）
- `guard_denials`：被 guard 擋下的操作（Gemini 想做但被禁止的事）
- `scope`：`changed`、`outside_allowed`、`formatting`
- `main_checkout_changed_during_run`：主 checkout 在執行期間被改動（應為 false）

`implement` 與 `fix` 每次執行前，會把輸入檔（`spec.md`、`implementer-rules.md`，`fix` 另有 `fix-<k>.md`，開新對話時還有 `before-fix-<k>.diff`）從 `.rgs/runs/<task>/` 複製到 worktree 內的 `.rgs-task/`（用 `.git/info/exclude` 排除），並重寫 guard 的設定。prompt、規則與 agy 參數只出現 worktree 內的路徑（不再 `--add-dir` run dir），guard 的讀取範圍也只有這個 worktree，實作者不會因為路徑而去讀主 checkout。`check` 的範圍檢查略過 `.rgs-task/`，`land`／`ship` 也不會把它 commit 進去；worktree 移除時它會一起刪掉。run dir 仍保留所有輸入檔、agy 輸出（`<label>.prompt.md`、`.json`、`.err`、`.response.md`）與這一輪的 `<label>.guard.log`（`<label>` 是 `implement` 或 `fix-<k>`）。要改規格就改 `.rgs/runs/<task>/spec.md`，下一次 `implement`／`fix` 會複製過去。

`autofix` 的 JSON：`result`（`passed`／`stopped`）、`reason`、`rounds`（每輪的修正指示檔、錯誤指紋、失敗的指令、`agy`、`guard_denials`、`scope`）、`last_check`、`tamper`（停下時的竄改比對）、`allowed_tamper`（`--allow-test-changes` 放行的竄改）、`test_changes`、`hint`；任何一輪修正期間主 checkout 有異動時另有 `warning`。`last_check.commands[]` 的 `tail` 或整份 log 掃到像機密的字串時，`tail` 換成遮罩並加 `tail_redacted: true`，原文只在 run dir 的 log 檔。

| `reason` | exit | 意義與處理 |
| :-- | --: | :-- |
| `null`（`result: passed`） | 0 | 檢查通過；進入 Claude 審 diff |
| `scope` | 4 | 改到清單外的檔案；照範圍規則處理 |
| `test_tampering` | 6 | 修正刪了測試檔、assert 類的行變少或加了 skip（這道在跑測試之前，因為竄改常常讓測試通過）；先審 diff，確定合理才加 `--allow-test-changes` 重跑 |
| `no_commands` | 2 | profile 沒有這個 level 的指令 |
| `rounds_exhausted` | 9 | 輪數用完仍失敗；由 Claude 寫修正指示 |
| `max_fix_rounds` | 6 | 下一輪會超過 `agy.max_fix_rounds`（自動與人工修正共用輪數）；停下來問使用者 |
| `same_failure` | 6 | 這一輪的錯誤指紋（正規化路徑、行號、耗時等之後的錯誤段落與失敗的測試名稱）和上一輪相同，修正沒有改變失敗的樣子；可以 `--model gemini-4-neon-high` 再跑一次，或由 Claude 寫修正指示 |
| `secret_in_notes` | 7 | 修正指示或失敗指令的整份 log 含像機密的字串，修正指示沒有送出；`secret_hits` 只列種類、行號與來源（`notes` 或 log 檔名） |
| `fix_failed` | 修正那一輪的 exit | 修正呼叫本身失敗（額度、guard_failed、沒有改任何檔案等）；看 `rounds[-1].agy` |

修正指示寫在 run dir 的 `autofix-<k>.md`（`<k>` 和 `fix` 共用輪數），內容是每個失敗指令的錯誤段落（錯誤行的前 3 行、後 15 行，全部最多 6,000 字元；段落太多時保留前面的段落、每段至少約 200 字元並從錯誤行開始，其餘標示省略的段數）與格式問題。測試檔的範圍是 profile 的 `tests.globs`。

遙測：`rgs.py` 的 `implement`、`fix`、`autofix` 內部的修正，以及 `review.py`、`batch.py`、`digest.py` 每次呼叫 agy 後，在主 checkout 的 `.rgs/metrics.jsonl` 追加一行（`event: agy`：流程、步驟、任務、輪數、模型、結果種類、實際耗時 `wall_s`、四種 token 數、是否續寫、試過的模型）；`autofix` 結束時另寫一行 `event: autofix`（結果、停下原因、修正次數、總耗時）。續寫對話的 token 是和上一次的差值（負數記 0）。不記 prompt、回應、檔案路徑與 diff；不送到任何外部服務；寫入失敗不影響指令的輸出與 exit code。`batch.py`、`digest.py` 不在 git repo 或沒有 `.rgs` 時不寫。`agy.wall_s` 是這次呼叫的實際秒數：續寫對話時 agy 的 `duration_s` 從對話建立起算，不能當成這一次的耗時。

## review.py

```
review.py --pr N [--task ID] [--note FILE] [--ledger docs/rgs/reviews/PR-N.md] [--post]
review.py --task ID [--note FILE]                  # 尚未 commit 的任務變更（/rgs-main --gate）
review.py --diff-base REF [--head REF]             # 任意本地範圍（--head 預設 HEAD）
共用：[--spec FILE] [--model M] [--timeout 秒]
```

摘要：`verdict`（腳本依 findings 重算：有 blocker/major 就是 `CHANGES_REQUESTED`）、`model_verdict`、`counts`、`report`（Markdown）、`ledger`、`posted`／`comment_url`（`--post` 成功時）或 `post_error`（留言失敗；審查結果仍有效，exit 仍是 0）、`impact_error`（影響面索引產生失敗；審查照常進行）。exit 0 只代表審查有產出，**通過與否看 `verdict`**。

審查在 detached worktree `<repo>.rgs/review-<label>` 進行。輸入檔（`pr.diff`、`spec.md`、`note.md`、`reviewer-rules.md`、`schema.json`、`impact.md`）放在 worktree 內的 `.rgs-review/`（用 `.git/info/exclude` 排除），prompt 與 agy 參數只出現 worktree 內的路徑，guard 的讀取範圍也只有這個 worktree，審查者不會因為路徑而去讀主 checkout。審查結束後 worktree 會被移除；輸入檔副本、agy 輸出（`agy.prompt.md`、`agy.json`、`agy.err`）、`guard.log`、`review.json`、`review.md` 都留在 `.rgs/runs/<task>/review-<n>/`。

影響面索引（`impact.md`，`impact_index.py` 產生，不呼叫 agy）：從 diff 的 `-`、`+` 行找出改動到的定義（Python、Kotlin、JS／TS、Go、Java／C# 的函式與類別），分成刪除、簽名變更、新增，再用 `git grep -w` 列出每個符號在 repo 裡的使用處，改動檔以外的標 `[外部]`。範圍和 diff 相同（`--pr` 用 PR base 與 head 的 merge-base，`--task` 用任務起點與工作目錄，`--diff-base` 用指定範圍）。排除 `secrets.deny_read`、`worktree_copy` 與 profile 的 `review.exclude`；片段掃到像機密的字串時遮罩。上限：30 個符號、每個符號 20 處、全文 6 KB，被截掉的會寫明數量。審查 prompt 要求 correctness 與 architecture 先逐一檢查索引列出的使用處。索引只是起點：動態呼叫、反射、字串組出的名稱不會被列出。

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
| `workspace_modified` | 6 | 呼叫期間 repo 或工作區有變動（優先於呼叫 agy 之後的其他 status，`guard_failed` 除外） |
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
| `scope_check.py --task ID [--worktree DIR] [--allow PATH] [--ignore GLOB]` | 單獨跑範圍檢查 |
| `metrics.py` | 遙測的讀取與彙整（`load`、`summarize`、`render`、`parse_since`），由 `rgs.py status --metrics` 呼叫 |
| `impact_index.py --base REF [--head REF] [--json]` | 在目前 repo 印影響面索引（markdown，`--json` 時印結構）；不給 `--head` 時是工作目錄（含未追蹤的新檔）；exit 0；產生失敗時印 `{"error": ...}`，exit 是錯誤碼（通常 1） |
| `tamper_check.py --task ID` | 單獨跑測試竄改比對（相對任務起點）：刪掉的測試檔、assert 類的行變少、新增的 skip；有命中時 exit 6 |
| `secret_scan.py [--cwd DIR] [--files …]` | 掃描 staged diff 或指定檔案 |
| `batch.py …` | 大量資料批次，見 `delegation.md` |
| `digest.py …` | 長文件／log 摘要，見 `delegation.md` |

`doctor.py --init` 列出的權限規則是指令前綴，例如 `Bash(python -I C:/tools/rgs-core/scripts/rgs.py:*)`。`<core>` 路徑含空白時（例如 `D:/Claude Code/…`），規則裡的路徑會加上雙引號：`Bash(python -I "D:/Claude Code/…/scripts/rgs.py":*)`。這時執行腳本也要寫成 `python -I "<core>/scripts/<name>.py" …`（雙引號、正斜線），和規則一字不差，否則規則對不上，每次仍會詢問權限。

## 測試

```
python -m unittest discover -s <core>/tests
```

測試用 `tests/fake_agy.py` 代替 agy（環境變數 `RGS_AGY`），不會消耗 Gemini 額度；用 `tests/fake_gh.py` 代替 GitHub CLI（環境變數 `RGS_GH`），以本機 bare remote 模擬 PR、留言與改 base。
