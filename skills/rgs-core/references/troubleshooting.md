# 疑難排解

## agy

| 現象 | 原因 | 做法 |
| :-- | :-- | :-- |
| `agy.kind: timeout`，response 是空的 | `--print-timeout` 到期；agy 仍回報 SUCCESS | 看 `.rgs/runs/<task>/*.err`。實作任務太大就拆小 spec；確實需要更久時用 `--timeout` |
| rgs-facet 回 `timeout`，`agy.log` 最後一筆 `streamGenerateContent` 之後就沒有紀錄 | 模型還在思考，不是當掉；Gemini 4 Neon High、Helium XHigh、Hydrogen XHigh 一次審查通常 1–3 分鐘，但同一個模型的思考量可能突然變多（Argon High 在 2026-10-25 曾從 1–2 分鐘變成 5–8 分鐘） | 腳本會自動換下一個模型；回 `timeout` 表示最後一個模型也逾時。看 agy 對話紀錄的 `output_tokens`（位置見 `agy-cli.md`）。同樣設定重跑通常會再逾時，要用更長的 `--timeout` 重跑 |
| rgs-facet 的 `attempts` 有 `agy_error`，detail 是 `The stream was interrupted` | 伺服器串流停住 5 分鐘，agy 自動重試；就算重試成功也回 ERROR | 腳本已改用下一個模型；整條清單都失敗才會停下來問使用者 |
| rgs-facet 的 `fallback_used` 一直是 `true`、`skipped` 有第一個模型 | 第一個模型在這個 session 額度用完或逾時，2 小時內先跳過 | 看 `<run-dir>/model-skips.json`；額度恢復後刪掉該模型的紀錄，或等 2 小時 |
| `agy.kind: empty`，response 說「在等子代理」 | 主代理沒等子代理回報就結束 | 重跑一次；仍失敗就換模型（`--model`），或減少 lenses |
| `agy.kind: quota`（exit 3） | 額度用完；fallback 鏈也用完 | ⚠️ 回報使用者。`doctor.py` 會顯示額度表；可在 profile 的 `models` 加備援模型 |
| `agy.kind: error`，detail 是 `Authentication expired` | agy 登入過期 | 請使用者在終端機執行 `agy` 重新登入 |
| `guard_denials` 有東西 | Gemini 想做被禁止的事 | 看 reason：要改清單外的檔案（判斷是否合理，合理就 `fix --allow`）、要跑指令（由 Claude 跑並把結果寫進修正指示）、要讀機密（不允許） |
| Gemini 宣稱完成，但 `scope.changed` 是空的（exit 5） | 寫入被擋，或模型只是描述沒動手 | 看 `guard_denials` 與 response_file，修正 spec 後重跑 |
| `guard_denials` 全是 `<工具>: tool not allowed in this run`，連讀檔、寫清單內的檔案都被擋 | agy 升級後工具改名（1.5.9：`read_file`、`write_file`、`edit_file`；1.5.12 沿用），guard 不認得 | 更新 rgs skills；仍發生時，照 `agy-cli.md`「工具名稱與參數」把新名稱加進 `guard.py` 並補測試。不要放行能執行程式或連網的工具 |
| 審查者或實作者的 `guard_denials` 有多行 PowerShell（`$變數`、`foreach`、`;`），之後又有成功的 `Get-ChildItem`、`rg` | agy 1.5.13 起模型會把相關的 shell 指令串成一條；guard 只放行單一唯讀指令 | 正常現象，模型被擋後會改用單一指令。只有任務因此沒完成時才需要處理：在 spec 寫明要讀的檔案。不要放寬 guard |
| 審查者的 `guard_denials` 有看起來單純的 `git grep -n` 或 `rg -n` | 樣式裡有 `\|`、`<`、`>`、`;` 等字元，引號內也會被擋；`guard.log` 只留指令前 200 字元，那個字元可能在後段 | 正常現象，模型會改寫後重送。審查規則已要求用重複的 `-e` 代替 `\|`。不要放寬 guard |
| 合併閘門意見的行號不準 | agy 1.6.1 起 `read_file` 不附行號，模型用數的 | 更新 rgs skills（審查規則要求用 `git grep -n` 查行號）；專案有自訂的 `.rgs/templates/reviewer-rules.md` 時，把第 7 條一併更新 |
| rgs-facet 的 finding 幾乎都是 `evidence_found: false` | 審查模型把多段引用接在同一個 `evidence`（Gemini 4 Hydrogen 的習慣），逐字比對失敗 | 審查 prompt 已要求只放一段連續的原文；仍發生時 Claude 自己到計畫裡找對應段落，找不到才駁回 |
| `main_checkout_changed_during_run: true` | 有東西寫進了主 checkout | 立刻檢查 `git status`。可能是使用者自己在改，也可能是 guard 失效，查明前不要繼續 |
| 修正輪很慢、很貴 | 續寫的對話累積了大量 tokens | `fix --fresh` 開新對話（超過門檻時會自動開） |
| 同樣的錯一直出現 | 規則或 spec 不夠明確 | 寫進 spec 的「先前的教訓」和知識庫；修正指示要指出檔案、行號與正確寫法 |

## git 與 worktree

| 現象 | 原因 | 做法 |
| :-- | :-- | :-- |
| worktree 放在 `%TEMP%` 時測試顯示「總計 0」 | Smart App Control 擋下暫存資料夾裡的測試 DLL，0 個測試看起來像通過 | 預設 worktree 在 `<repo>.rgs/`；不要把 `worktree_root` 設到 Temp。`doctor.py` 會警告 |
| `land` exit 8（rebase 衝突） | 遠端 main 在任務期間有人改到同一處 | commit 仍在 `rgs/<task>` 分支上。回報使用者；必要時把衝突內容寫進新的修正指示 |
| `land` exit 10（push 被拒） | 分支保護、沒有權限，或遠端又前進了 | 重跑 `land`。若是分支保護，改用 /rgs-pr。**不要 force push** |
| 堆疊的 PR 被自動關閉 | 父 PR 還沒合併就刪除了父分支（合併後才刪，GitHub 會自動改 base，不會關閉） | 在 GitHub 還原父分支後 reopen；不行就在任務 state 清掉 `pr`，`retarget` 後重新 `ship` 開新 PR |
| 子 PR 合併後變更沒有進 base | 父 PR 合併後沒有 retarget，子 PR 仍指向父分支 | 父 PR 合併後一律 `rgs.py retarget --task <子任務>`；已經合進父分支的話，從父分支再開一個 PR 到 base |
| `retarget` exit 8 | squash／rebase 合併後，子任務的 commit 與 base 衝突 | 已 `rebase --abort`，分支沒變。回報使用者，把衝突寫進修正指示 |
| 移除 worktree 時出現 `Filename too long` | Windows 路徑長度限制 | `git config core.longpaths true`；手動刪除時用 `\\?\` 前綴 |
| `main_checkout_changed_during_run` 為 true | Claude 在等待 agy 時自己改了主 checkout（例如 `merged` 的知識沉澱 commit、寫 ledger），或 agy 越界 | 對照 `git status`／`git log` 與自己做過的事；不是自己改的，再看 `guard_denials` 並停下回報 |
| 主 checkout 不是乾淨的，`land` 後沒有同步 | 使用者有自己的改動，或不在 base 分支上 | 正常現象，告訴使用者手動 `git pull --ff-only` |
| `git worktree prune` 被權限系統擋下 | 自動模式分類器把它當成破壞性操作 | 用 `rgs.py cleanup`（`git worktree remove`），不需要 prune |

## Windows 與 shell

| 現象 | 做法 |
| :-- | :-- |
| 中文亂碼、`UnicodeDecodeError: 'cp950'` | 讀寫檔案一律指定 `encoding='utf-8'`；腳本已 reconfigure stdout。`python -I` 會忽略 `PYTHONIOENCODING` |
| Git Bash 把 `/usage` 變成 `C:/Program Files/Git/usage` | 設 `MSYS_NO_PATHCONV=1`（腳本已設定） |
| 用 Bash heredoc 寫的檔案反斜線少一半 | 含反斜線的內容用 Write 工具寫檔 |
| PowerShell 中 native 指令的 stderr 變成 NativeCommandError | 用 Bash 執行腳本，或不要重新導向 stderr |
| 指令太長被截斷 | 內容放進檔案，傳路徑（腳本已這樣做） |
| profile 指令在 Windows 上找不到 `./gradlew` | `shell` 設 `bash`（Git Bash），或指令改成 `gradlew.bat …` 並把 `shell` 設成 `cmd` |

## Claude Code 權限

| 現象 | 做法 |
| :-- | :-- |
| 把程式碼送給 agy 被當成「資料外洩」擋下 | 由使用者把 `doctor.py --init` 列出的規則加進 `.claude/settings.json` 的 `permissions.allow`（Claude 不能修改自己的設定） |
| `gh pr merge` 被擋 | 設計如此：/rgs-pr 由使用者手動合併 |
| `land` 的 push 被擋 | 請使用者允許，或由使用者自己執行 `rgs.py land` |
| Claude 用量達上限、session 中斷 | 用量恢復後執行 `/rgs-main status` 或 `/rgs-pr status`，從 `.rgs/state.json` 的步驟接著做 |
