# 設計與計畫：rgs-facet 併入 RGS

> 單一事實來源。每個里程碑合併後由 Claude 更新「狀態總覽」「追溯矩陣」「教訓清單」。

| 項目 | 內容 |
| :-- | :-- |
| 版本 | v1（修訂歷史見文末） |
| 需求 | `docs/rgs/requirements.md` |
| 查證基準 | agy 1.4.0（Windows 11，2026-10-17），D-23 另以 agy 1.5.9（2026-11-15）實測，D-24 以 agy 1.5.12／1.5.13（2026-11-21）實測，D-25 起以 agy 1.5.27／1.5.28（2026-12-10）實測，D-30 以 agy 1.6.1（2026-12-20）實測；`skills/rgs-core/references/agy-cli.md`；Facet 的預檢結果與設計（`docs/origins/facet/`）；Claude Code 官方文件 skills、hooks |

M1–M6 依序對應使用者核准計畫中的 F1–F6。M8–M12 依序對應 `docs/rgs/update-plan.md`（2026-12-10 使用者核准；舊稿編號 M0a、M0b、M1、M2、M3）。

## 狀態總覽

| 里程碑 | 狀態 | 分支／PR | 測試數 | 備註 |
| :-- | :-- | :-- | :-- | :-- |
| M1 | 已合併 | `feat/m1-facet-modules`／#1 | rgs-core 84、rgs-facet 61 | 搬入 rgs-facet 專屬模組；Claude 審查 0 輪修正；合併閘門 PASS，無意見 |
| M2 | 已合併 | `feat/m2-call-agy-hardening`／#2 | rgs-core 96 | `call_agy` 強化；Claude 審查 1 輪修正（`--log-file` 不能指向主 checkout）；合併閘門第 1 輪 PASS、5 個次要意見採納 4 條（fix-2），第 2 輪 PASS；sandbox 真 agy 實測通過 |
| M3 | 已合併 | `feat/m3-sealed-snapshot-doctor`／#3（M2 合併後已 retarget 到 main） | rgs-core 122 | 封閉唯讀、快照、doctor；Claude 審查 1 輪修正（`SnapshotTest.setUp` 少建資料夾）；真 agy sealed 實測通過；合併閘門第 1 輪 PASS、2 個次要意見都採納（fix-2），第 2 輪 PASS |
| M4 | 已合併 | `feat/m4-facet-review`／#4（M3 合併後合併最新 main、retarget 到 main） | rgs-core 127、rgs-facet 86 | `facet_review.py`；Claude 審查 0 輪修正；真 agy（Gemini 4 Argon）實測通過；合併閘門第 1 輪 2 個次要意見都採納（`--session` 的 `.`、`..`；多餘 import），第 2 輪 PASS |
| M5 | 已合併 | `feat/m5-facet-skill`／#5（M4 合併後合併最新 main、retarget 到 main） | rgs-core 127、rgs-facet 105 | rgs-facet skill 本體、安裝；Claude 審查 1 輪修正（指令寫死模型、doctor 路徑）；`install.ps1` 實跑通過；合併閘門 PASS，1 個次要意見延後到 M7 |
| M6 | 已合併 | `feat/m6-facet-docs`／#6（M5 合併後合併最新 main、retarget 到 main） | rgs-core 127、rgs-facet 105 | 文件與 RGS 整合；Claude 審查 0 輪修正（README 權限說明措辭由 Claude 直接修正）；合併閘門 PASS，無意見 |
| M7 | 已合併 | `fix/m7-guard-hook-docs`／#7 | rgs-core 127、rgs-facet 105 | 依本機驗收修正：guard hook 改用 `$HOME` 路徑、guard 攔下子 shell 與 command／eval 等前綴、README 權限說明與已驗證範圍；Claude 審查 0 輪修正；合併閘門第 1、2 輪各 1 個 major（引號內 `/agy` 誤擋、路徑加參數漏擋）都採納（fix-1、fix-2），第 3 輪 PASS |
| M8 | 已推送 main（未開 PR） | `fix/m8-guard-failed` | rgs-core 151、rgs-facet 124 | 偵測 guard 沒有執行（D-25）；Claude 審查 0 輪修正；真 agy 驗收三種情況通過；合併閘門第 1 輪（Neon High）3 個 major、5 個次要意見全部採納（fix-1），第 2 輪（Hydrogen High）PASS |
| M9 | 已推送 main（未開 PR） | `feat/m9-model-list`（疊在 M8） | rgs-core 172、rgs-facet 126 | 適配 agy 1.5.28 的模型清單（D-26）；Claude 審查 0 輪修正；真 agy 驗收：`doctor.py --probe`、batch、digest、已下架模型換下一個；合併閘門第 1 輪（Neon High）1 個 major、7 個次要意見全部採納（fix-1），第 2 輪（Hydrogen High）PASS，1 個次要意見不採納 |
| M10 | 已推送 main（未開 PR） | `feat/m10-autofix`（疊在 M9） | rgs-core 213、rgs-facet 126 | 選用的 `autofix` 與防測試竄改（D-27）；Claude 審查 1 輪修正（fix-1）；真 agy 驗收：兩個測試失敗，第 1 輪 18 秒改好；合併閘門第 1 輪（Hydrogen High，額度不足時改用）4 條全部採納（fix-2），第 2 輪（Neon High）3 個 major、8 個次要意見採納 10 條（fix-3），第 3 輪（Neon High）PASS，5 個次要意見採納 3 條（fix-4，Claude 審查） |
| M11 | 已推送 main（未開 PR） | `feat/m11-impact-index`（疊在 M10） | rgs-core 241、rgs-facet 126 | 合併閘門審查附上影響面索引（D-28）；Claude 審查 1 輪修正（fix-1）；合併閘門第 1 輪（Neon High）6 個 major、5 個次要意見全部採納（fix-2、fix-3），第 2 輪（Neon High）2 個 major、6 個次要意見全部採納（fix-4、fix-5；第 5 輪超過 `max_fix_rounds`，經使用者同意加 `--force`），第 3 輪（Hydrogen High，確認輪）PASS |
| M12 | 已推送 main（未開 PR） | `feat/m12-metrics`（疊在 M11） | rgs-core 266、rgs-facet 126 | 本機遙測與 `status --metrics`（D-29）；Claude 審查 1 輪修正（fix-1）；合併閘門第 1 輪（Neon High）1 個 major、7 個次要意見全部採納（fix-2），第 2 輪確認輪（Hydrogen High）PASS，1 個次要意見不採納 |
| helium-defaults（`/rgs-main`） | 已推送 main（未開 PR） | `rgs/helium-defaults` | rgs-core 278、rgs-facet 126 | 預設模型加入 Gemini Helium，適配 agy 1.6.1（D-30）；Claude 審查 0 輪修正；合併閘門第 1 輪（Neon High）PASS、1 個次要意見採納（fix-1：`doctor.py --probe` 改為會換替補），第 2 輪確認輪（Hydrogen High）PASS，沒有意見；推送前以真 agy 跑完端到端檢查 |

狀態只用：未開始、實作中、審查中、待合併、已合併、延後。

## 已查證事實

| 項目 | 結果 | 對實作的影響 |
| :-- | :-- | :-- |
| rgs-core 的 agy 呼叫點 | 全部經過 `rgs_common.call_with_fallback` → `call_agy`。`rgs.py` 的 implement／fix 傳 `mode='accept-edits'`，fix 另外傳 `conversation`；`review.py`、`batch.py`、`digest.py` 不傳 `mode`、`conversation`、`add_dirs` | R-4 的角色檢查：實作角色只有 implement／fix，其餘都是審查角色 |
| `call_agy` 的逾時 | `subprocess.run(..., timeout=timeout_s + 180)`，逾時時只結束 agy 本身 | R-4(a) 改用 `Popen` 並終止程序樹；外部終止的緩衝時間要能設定（rgs-facet 用 15 秒） |
| rgs-core 測試用的模型名稱 | `test_common.py` 用 `m1`、`m2`，`test_flow.py`、`test_github.py` 用 `m-impl`、`m-review` | R-4(b) 要求 `gemini-` 開頭後，這些測試資料要改名 |
| guard 的角色 | `implementer` 可寫清單內的檔案；`reviewer` 放行讀檔、唯讀 `run_command`、`invoke_subagent`、`send_message` 等中性工具；未知工具一律拒絕，例外也拒絕（工具名稱隨 agy 版本改變，1.5.9 的新名稱見 D-23） | R-5 新增 `sealed`：只放行 `finish`、`wait` |
| `isolated_workspace` | 建立空的暫存資料夾、寫入指定檔案、裝上 reviewer guard；batch 與 digest 使用 | R-5 加選用參數，預設行為不變 |
| `doctor.py` | 一定要有 git repo（沒有就 fail）；`--flow main\|pr` | R-6 新增 `--flow facet` 與 `--model` |
| `secret_scan.py` | 只掃 staged 內容或檔案；內建 8 種樣式，可由 profile 追加 | R-3 新增 `scan_text(text)`；Facet 原本的樣式長度門檻和 rgs-core 不同，以 rgs-core 為準 |
| rgs-core 測試 | 79 個，全部跑一次約 4.6 分鐘（含建立暫存 repo 的整合測試） | quick 與 verify 都跑完整測試；跑在背景 |
| `install.ps1` | 目標已存在且不是指向本 repo 的連結時，只警告、不覆蓋 | R-10 不需要另寫名稱衝突腳本 |
| agy `--json-schema`（Facet 預檢 A5c） | `type`、`properties`、`required`、`enum`、`items` 組成的 schema 可用；結果在 `structured_output`；`response` 是兩段 JSON 接在一起 | schema 只用這個子集；只讀 `structured_output` |
| agy 寫檔行為（Facet 預檢 A5b） | 使用者的 agy 設定是 `toolPermission: always-proceed`；不加防護時能寫到工作目錄以外；`--sandbox`、`--mode plan` 擋不住；工作區 `.agents/hooks.json` 的 PreToolUse hook 能擋下寫檔工具與 `run_command`，hook 失敗也算拒絕 | 唯讀保障靠 guard |
| 模型（Facet 預檢 A2、A3） | ID 帶強度後綴（`gemini-3.8-flash-high`、`gemini-4-argon-high`）；使用者的 agy 預設模型是 Claude Opus；JSON 輸出沒有模型欄位，`--log-file` 有 `label="Gemini 4 Argon (High)"` 這類 agy 用戶端解析結果；`agy models` 沒有 JSON 輸出，每行是「ID〔Tab〕顯示名稱」 | R-4(b)(c)、R-6 |
| 傳入方式與耗時（Facet 預檢 A4、A6） | 放在 `-p` 參數最快最便宜；Windows 命令列上限約 32K 字元；一次審查 43–155 秒 | 計畫放在 `-p`，prompt 上限 30,000 字元；`AGY_TIMEOUT = 300` |
| 逾時行為（agy-cli.md） | `--print-timeout` 到期時 exit 0、`status: SUCCESS`、`response` 為空，stderr 有 `print timeout` | `classify` 已處理，判為 `timeout` |
| Claude Code skill（官方文件） | frontmatter 有 `allowed-tools`（只在呼叫 skill 的那一回合有效）與 `hooks`（skill 被呼叫後整個 session 有效）；skill 目錄可以是 symlink／junction；同名時企業層 > 個人層 > 專案層 | R-8、R-9；A7 在本機驗收時實測 |
| Claude Code PreToolUse hook（官方文件） | stdin 有 `tool_name`、`tool_input.command`；拒絕時 stdout 回 `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": …}}` 並 exit 0 | R-9 的輸入輸出格式 |

## 決策紀錄

| 編號 | 決策 | 理由與替代方案 | 日期 |
| :-- | :-- | :-- | :-- |
| D-1 | rgs-facet 是 RGS 的第三個入口，共用 rgs-core；入口獨立，不做成 rgs-main／rgs-pr 的子指令 | 執行環境不同（Plan 模式、只寫計畫檔、一次 ExitPlanMode），也要能用在非 RGS 專案。沒採用：維持獨立 repo（兩份 agy 程式碼會漂移，agy 改版要重驗兩次）；做成 rgs-pr 子指令（觸發詞混雜、需要 profile） | 2026-10-17 |
| D-2 | 名稱 `rgs-facet` | 使用者決定；在 `/` 選單和 rgs-main、rgs-pr 排在一起 | 2026-10-17 |
| D-3 | 程式跨平台，安裝沿用 `install.ps1`（只支援 Windows），macOS／Linux 列為未驗證 | 使用者決定。Facet 原本的 D7 要求跨平台安裝；agy 在 POSIX 上執行 hook 的方式本來就無法在這台機器驗證 | 2026-10-17 |
| D-4 | 在 RGS repo 用 /rgs-pr 開發；profile、知識庫與合併後的知識沉澱直接 commit 到 main，push 前由使用者確認 | 使用者決定；符合「Claude 不寫產品程式碼」 | 2026-10-17 |
| D-5 | verdict schema 只用 `type`、`properties`、`required`、`enum`、`items`（原 Facet D-1） | 已在 agy 1.4.0 驗證；驗證器只需支援這些 | 2026-10-17 |
| D-6 | `resolved` 在 schema 選填，「第二輪起必填」由 `validate(..., round_no)` 檢查；`facet_review.py` 第二輪起寫出把 `resolved` 設為必填的暫存 schema 給 agy（原 Facet D-2） | 一份 schema 供每一輪使用 | 2026-10-17 |
| D-7 | `VerdictError`、`PromptError` 帶 `kind`，直接對應 `facet_review.py` 的 status（原 Facet D-3） | 不用再翻譯錯誤種類 | 2026-10-17 |
| D-8 | 審查者唯讀：`isolated_workspace(..., sealed=True)` 裝上 `sealed` guard（只放行 `finish`、`wait`），加上呼叫前後的 repo 快照比對與工作區新檔檢查（原 Facet D-4） | 計畫放在 prompt 裡，審查者不需要任何工具；hook 實測有效且 fail-closed。改放在 rgs-core，batch／digest 日後也能用 | 2026-10-17 |
| D-9 | （已由 D-22 取代）`REVIEWER_MODEL = gemini-4-argon-high`；rgs-facet 直接呼叫 `call_agy`，不走 `call_with_fallback`（原 Facet D-5） | Facet 的原則是失敗不偷換模型；Gemini 4 的額度和 RGS 實作用的 3.8 分開 | 2026-10-17 |
| D-10 | （已由 D-21 取代）`AGY_TIMEOUT = 300` 秒：`--print-timeout 300s`，外部在 300 + 15 秒時終止程序樹；Claude 呼叫 Bash 時 `timeout` 設 360,000 毫秒（原 Facet D-6） | 預檢最慢 155 秒 | 2026-10-17 |
| D-11 | 計畫放在 `-p` 參數；整個 prompt 超過 30,000 字元時回報 `plan_too_long`，不送出（原 Facet D-7） | 最快最便宜；Windows 命令列上限約 32K | 2026-10-17 |
| D-12 | rgs-facet 的原始輸出放在系統暫存目錄 `<temp>/rgs-facet/<session>/`，路徑寫在計畫附錄；`roles.md` 規則 7 加註例外 | Plan 模式只能寫計畫檔；rgs-facet 要能用在沒有 `.rgs/` 的專案。沒採用：寫進 `.rgs/runs/`（會在非 RGS 專案建立 `.rgs/`） | 2026-10-17 |
| D-13 | `facet_review.py` 的 status 與 exit code：`ok` 0、`timeout` 2、`agy_error` 3、`empty_output` 4、`parse_error`／`schema_error` 5、`workspace_modified` 6、`secret_suspected` 7、`forbidden_flag` 8、`plan_too_long` 9、`usage_error` 10（原 Facet PLAN §4.3 與 D-12）。環境檢查改由 `doctor.py --flow facet` 負責，不再有 `--self-check` | 沿用已核准的表；argparse 預設的 exit 2 會和 `timeout` 撞號，所以用法錯誤自行處理 | 2026-10-17 |
| D-14 | agy 參數依角色檢查（`call_agy` 新增 `role`，預設 `reviewer`；implement／fix 傳 `implementer`）。所有角色禁止 `--dangerously-skip-permissions`、`--yolo`、`-i`、`--prompt-interactive`、`--remote-control`、`--sandbox`；審查角色另外禁止 `--mode`、`--add-dir`、`--conversation`、`-c`、`--continue`；實作角色的 `--mode` 只能是 `accept-edits`。`--model` 必傳且以 `gemini-` 開頭（2026-11-07 起審查角色的模型前綴由 D-22 放寬）。違反時不呼叫 agy，丟出 `RgsError` | 參數由程式組出來，這是防止程式改錯的最後一道關；模型前綴則防止 profile 設成 Claude（使用者的 agy 預設就是 Claude） | 2026-10-17 |
| D-15 | 終止程序樹：`Popen` 啟動；Windows 用 `CREATE_NEW_PROCESS_GROUP`，逾時時 `taskkill /PID <pid> /T /F`；POSIX 用 `start_new_session=True`，逾時時 `os.killpg` 先送 SIGTERM，10 秒後 SIGKILL。`call_agy` 新增 `grace_s`（預設 180，維持現行行為） | agy 會在背景重試、消耗額度（agy issue #594）；只結束父程序會留下子程序 | 2026-10-17 |
| D-16 | 測試替身一律用 `RGS_AGY`；rgs-facet 的測試共用 `rgs-core/tests/fake_agy.py`，需要的新情境加在那裡 | 不維護第二個替身；原 Facet 的 `FACET_AGY_BIN` 取消 | 2026-10-17 |
| D-17 | 不另寫名稱衝突檢查腳本：`install.ps1` 已不覆蓋非本 repo 的資料夾，再加上 `~/.claude/commands/rgs-facet.md` 的警告 | 原 Facet M6 的大部分工作已經存在 | 2026-10-17 |
| D-18 | Claude 端 guard（`guard_agy.py`）只放在 rgs-facet | rgs 的腳本用 subprocess 呼叫 agy，不經過 Bash 指令字串，不受影響；先在 rgs-facet 驗證 | 2026-10-17 |
| D-19 | 里程碑依序執行，同一時間只有一個 Gemini；相依的里程碑在前一個未合併時堆疊 | agy 同時多個會卡住（agy issue #573）；所有里程碑共用本檔的狀態 | 2026-10-17 |
| D-20 | M1 的搬檔方式：`prepare` 之後，Claude 把 Facet 已合併的 M1／M2 檔案與 M3 worktree 的 3 個檔案原樣複製進任務 worktree（不改內容），所有調整交給 Gemini；Claude 審查時讀完全部內容 | 讓 Gemini 重打上千行既有程式容易出錯；原樣複製不算撰寫產品程式碼。M3 的檔案從沒審過，所以要全文審查 | 2026-10-17 |
| D-21 | 取代 D-10：`AGY_TIMEOUT = 900` 秒（`facet_review.py` 的 `--timeout` 預設同步改為 900）；SKILL.md 一律用 Bash 的 `run_in_background` 送審，不再設前景 `timeout`；`timeout` 不自動重試，停下來讓使用者選擇「逾時加倍重跑這個角度一次」「不經審查交付」或「中止」；審查 prompt 改為明說用 `finish` 交出結果 | 2026-10-25 起 Gemini 4 Argon High 對同一份 prompt 的思考量變成 3–10 倍，實測一次 314–485 秒，300 秒必定逾時，原本兩次審查共 5 次嘗試（含重試）全部逾時；Bash 前景上限 10 分鐘，改成 540 秒只剩約 10% 餘裕。舊 prompt 的「不要使用任何工具」和 `finish` 矛盾，模型有時先用文字輸出，被 agy 要求後再重產一次。沒採用：改用 `gemini-4-argon-medium`（34 秒，但漏掉全部真問題）、`--effort`（和模型 ID 的強度後綴是同一個設定） | 2026-10-25 |
| D-22 | 取代 D-9，放寬 D-14 的模型前綴：rgs-facet 的 `REVIEWER_MODELS = gemini-4-argon-high,gemini-3.8-flash-high,gpt-oss-120b-medium,claude-opus-5-5-high`，`facet_review.py --models` 依序替補。一個模型回 `timeout`、`agy_error`、`empty_output`、`parse_error`、`schema_error` 就換下一個；`workspace_modified` 與呼叫前的錯誤立刻結束；腳本回非 `ok` 時 SKILL.md 不再重試（取消「同模型重試 1 次」）。額度用完或逾時的模型寫進 `<run-dir>/model-skips.json`，同一個 session 2 小時內先跳過（逾時只在 `--timeout` 不大於當時的值時跳過），全部都會被跳過時就不跳過。模型前綴改為依角色：`implementer` 只能 `gemini-`，`reviewer` 可以 `gemini-`、`gpt-oss-`、`claude-`。輸出加上 `models`、`attempts`、`skipped`、`fallback_used`、`cross_model`；`cross_model` 為 `false`（Claude 審查）時摘要必須寫明不是跨模型審查 | 使用者要求：Gemini 4 塞車或額度用完時，三個角度的審查不該整個停下來。替補順序由使用者指定；GPT-OSS 在 agy 只有 medium（`--effort high` 會被拒絕），所以用 `gpt-oss-120b-medium`。換模型放在腳本裡而不是 SKILL.md，結果可測試，也不用多花 Claude 的回合。跳過紀錄避免 Gemini 4 每個角度都先逾時 900 秒。實作模型維持只有 Gemini，保留「Gemini 寫、Claude 審」的分工。沒採用：同模型先重試再換（塞車時多等一輪、逾時時多等 900 秒）；在 SKILL.md 由 Claude 換模型（狀態容易記錯、多一個回合） | 2026-11-07 |
| D-23 | 適配 agy 1.5.9 與 Gemini 4 Hydrogen：(a) guard 新舊檔案工具名稱都認得：`READ_TOOLS` 加 `read_file`，`WRITE_TOOLS` 加 `write_file`、`edit_file`（路徑參數 `Path`），1.5.9 新增的 `run_workflow`、`swarm`、`schedule`、`search_web`、`define_subagent`、`manage_task`、`ask_question` 維持拒絕；(b)（已由 D-24 修改）修改 D-22 的清單：`REVIEWER_MODELS = gemini-4-hydrogen-high,gemini-4-argon-high,gemini-3.8-flash-high,gpt-oss-120b-medium,claude-opus-5-5-high`；(c) 審查 prompt 要求 `evidence` 只放一段連續的原文；(d) 實作、合併閘門審查、batch、digest 的預設模型不變（`gemini-3.8-flash-*`），`AGY_TIMEOUT` 維持 900 | (a) agy 1.5.9 把檔案工具改名，舊 guard 全部拒絕，任何模型都無法實作或讀檔審查；只加實測到的三個名稱，不用 `read_` 這類前綴比對，避免放行日後出現的連網工具。(b) Hydrogen High 一次審查 40–55 秒就交出有效 verdict，Argon High 要 5–8 分鐘；Hydrogen 和 3.8 Flash 共用額度，所以額度另計的 Argon 排第二。沒採用 `-xhigh` 當預設：約 2 分鐘、輸出 token 約 3 倍，需要時改一行即可。(c) Hydrogen 會把多段引用接在一起，`evidence_found` 全是 `false`；改 prompt 後 8 條都對得上。沒採用：放寬 `evidence_found` 的比對（會讓「引用不存在的內容」更難發現）。(d) Hydrogen 當實作者只跑過一次小任務的 prepare → implement → check（29 秒、無拒絕），修正輪與里程碑大小的任務還沒驗證；要用時在 profile 的 `agy.implementer.models` 指定即可；Argon 仍在清單裡，逾時上限要留給它 | 2026-11-15 |
| D-24 | 適配 agy 1.5.12／1.5.13 與 Gemini 4 Neon：(a) 修改 D-23(b) 的清單：`REVIEWER_MODELS = gemini-4-neon-high,gemini-4-hydrogen-xhigh,gemini-4-argon-high,gemini-3.8-flash-high,gpt-oss-120b-medium,claude-opus-5-5-high`；(b) guard 不變：1.5.13 的檔案工具仍是 `read_file`、`write_file`、`edit_file`；(c) 實作、合併閘門審查、batch、digest 的預設模型不變（`gemini-3.8-flash-*`），`AGY_TIMEOUT` 維持 900；(d) `doctor.py` 的版本提示加上 1.5.13 | (a) 使用者指定前兩順位：Neon High、Hydrogen XHigh。實測（同一份約 1,500 字元的計畫）Neon High 106–131 秒、輸出 1.3–1.6 萬 token，Hydrogen XHigh 107 秒，都經由 `finish` 交出有效 verdict，15 條 finding 的 `evidence_found` 全是 `true`，sealed guard 無拒絕、快照無變動；900 秒的上限仍留給第三順位的 Argon。Neon 和 Hydrogen、3.8 Flash 應同屬「Gemini Models」額度（`/usage` 沒有 Neon 自己的一池），額度用完時會一起失效，所以額度另計的 Argon 排第三。(b) 用真的 agy 跑審查者與實作者的最小呼叫（`gemini-4-neon-high`），guard 紀錄的工具名稱與 1.5.9 相同，判定正確。(c) Neon 當實作者只跑過最小呼叫（約 40 秒、只改了清單內的檔案），里程碑大小的任務還沒驗證；要用時在 profile 的 `agy.implementer.models` 指定即可 | 2026-11-21 |

| D-25 | agy 1.5.25 起 hook 執行失敗會放行：`call_agy` 加三道檢查——呼叫前自我測試 hook（照 agy 的方式執行、必須回 deny 並寫 guard log，之後把 log 截回原大小）、呼叫後讀 agy log、呼叫後以工具名稱計數對照對話紀錄與 guard log；任一不過 kind 為 `guard_failed`（exit 5；rgs-facet 的 status `guard_failed`、exit 11、不換模型，且優先於 `workspace_modified`）。ok 卻沒有 `conversation_id` 或找不到對話紀錄也算失敗；不提供跳過的開關。順帶：審查者禁止 `-r`、`--resume`，所有角色禁止 `--settings`；`QUOTA_MARKERS` 加 `usage limit`、`QUOTA_EXCEEDED`；guard 放行 `update_steps` | 實測（1.5.28）：hook 指令壞掉時 agy 照樣寫入並回 SUCCESS。自我測試抓得到安裝問題（路徑、引號、policy），抓不到執行中才發生的失敗（逾時），所以要呼叫後的兩道；四個探測中對話紀錄的工具呼叫與 guard log 一對一相符，可以當最後一道（子代理的呼叫記在子代理自己的紀錄，這道看不到，靠讀 log）。真 agy 驗收：壞 hook 在呼叫前被擋下；跳過自我測試時，agy 真的寫了檔，rgs 仍判 `guard_failed`；正常 guard 不誤判。沒採用：agy 的 `--settings`／組織 hook（未驗證，且 `--settings` 能改權限）；找不到對話紀錄時放行（agy 改格式後會默默失效） | 2026-12-10 |

| D-26 | 預設模型改為 agy 1.5.28 現有的模型：實作 `gemini-4-hydrogen-high` → `gemini-4-neon-high`；合併閘門審查 `gemini-4-neon-high` → `gemini-4-hydrogen-xhigh`；digest `gemini-4-hydrogen-high`；batch `gemini-4-hydrogen-low`；rgs-facet `gemini-4-neon-high` → `gemini-4-hydrogen-xhigh` → `claude-opus-5-5-high`（取代 D-22、D-24 的清單）。新 kind `model_unavailable`（`is not recognized as a known model`）：`call_with_fallback` 與 rgs-facet 換下一個模型，batch 停止。`doctor.py` 的模型檢查改成逐角色、全部不存在時 fail；額度改讀 `agy usage --json`；新增 `--probe`（真的 agy 跑審查者與實作者的最小呼叫，以 guard log 判定） | 1.5.28 拿掉 3.8 Flash、Argon、GPT-OSS，舊預設全部失效，沒有自訂 profile 的專案什麼都跑不了。實作選 Hydrogen：同一份 semver 規格兩者都一次通過，Hydrogen 耗時約一半、額度約四到六成、diff 較小；卡住時再換 Neon。審查選 Neon：M8 第 1 輪抓到 3 個 major。Carbon 不放進任何清單：和 Neon、Hydrogen 同一池，同一份計畫比 Neon 慢（161 對 86 秒）、finding 少。同池的替補只防模型不存在與個別故障，額度用完時只有 Claude 能接手。`MODEL_PREFIXES` 仍接受 `gpt-oss-`，以免使用者自訂的清單被拒。沒採用：17 個鍵的模型路由表（現有的 `agy.<角色>.models` 已足夠） | 2026-12-10 |

| D-27 | 新增選用的 `rgs.py autofix`：檢查 → 從失敗輸出產生修正指示（錯誤段落、6,000 字元上限、送出前掃機密）→ `fix`，最多 `agy.auto_fix_rounds`（2）輪；每輪修正後、跑測試前先比對修正前的測試快照（刪檔、assert 類的行變少、新增 skip），命中就停（`test_tampering`）；錯誤指紋（正規化後的錯誤段落與失敗的測試名稱）和上一輪相同就停（`same_failure`）。`check` 另回報相對任務起點的 `test_changes`，只回報 | 測試失敗時「讀輸出、貼進修正指示」是機械工作。決策 4：先做成可選，不改 rgs-main／rgs-pr 的預設步驟，等 M12 的數據再決定。決策 5：輪數上限 2，避免在同一個錯誤上空轉；`same_failure` 時建議換 Neon 或由 Claude 寫指示。竄改檢查放在跑測試之前，因為竄改常常讓測試通過；只比對這一輪修正前後（相對任務起點的比對只回報），以免 spec 本來就要求的測試改動每輪都擋下。`test_changes` 只比對有改動的測試檔，避免大專案每次 `check` 都讀遍所有測試檔。沒採用：自動修正預設開啟；用 AST 判斷 assert（要依語言各寫一套） | 2026-12-10 |
| D-28 | 合併閘門審查附上確定性的影響面索引（`impact_index.py`：diff 的 `-`／`+` 行找定義 → `git grep -w` 找使用處，標出改動檔以外的使用處），prompt 要求 correctness 與 architecture 先檢查；`rgs.py check` 回報 `impact.external_callers`，大於 0 時 rgs-main 建議跑 `--gate`。理由：審查者能讀整個 repo，卻常漏看 diff 以外的呼叫端；索引不花額度、可重現。沒採用：另開 `rgs-audit` 指令；用 agy 產生索引；解析 AST（要依語言各寫一套） | 2026-12-10 |
| D-29 | 本機遙測：每次 agy 委派與每次 `autofix` 在 `.rgs/metrics.jsonl` 追加一行（模型、結果、實際耗時、token 數，續寫取差值；不記 prompt、路徑、diff），`rgs.py status --metrics` 彙整成功率、中位數、`autofix` 一次通過率與每個任務的修正輪數。理由：決策 1（實作預設 Hydrogen High）與決策 4（`autofix` 可選）要靠數據檢討；agy 的 `duration_s` 在續寫對話裡是累計值，改記 `wall_s`。沒採用：送到外部服務；在 rgs-facet 記錄（它要能在沒有 `.rgs` 的專案執行） | 2026-12-10 |
| D-30 | 預設模型加入 Gemini Helium（取代 D-26 的清單，只插入、不刪除原有模型）：實作 `gemini-helium-high` → `gemini-4-hydrogen-high` → `gemini-4-neon-high`；digest `gemini-helium-high` → `gemini-4-hydrogen-high`；batch `gemini-helium-low` → `gemini-4-hydrogen-low`；合併閘門審查 `gemini-4-neon-high` → `gemini-helium-xhigh` → `gemini-4-hydrogen-xhigh`；rgs-facet `gemini-4-neon-high` → `gemini-helium-xhigh` → `gemini-4-hydrogen-xhigh` → `claude-opus-5-5-high`。`reviewer-rules.md` 第 7 條加上查行號的方法 | 先訂好達標條件再實測（agy 1.6.1，數字見 `agy-cli.md`）：實作、digest、batch 的 Helium 都不低於原本的模型，耗時相近或較短，所以排第一。兩種審查三個模型全部找齊埋入的缺陷、誤報 0；事先訂的規則建議 Helium 排第一，使用者決定維持 Neon 第一：合併閘門要和實作用不同的模型，rgs-facet 因樣本小先保守。素材對三個模型都太簡單，只能說明沒有比較差。保留原有模型，是因為舊版 agy 的清單沒有 Helium 時要換得到下一個；同一池額度，用完時仍只有 Claude 能接手。1.6.1 的 `read_file` 不附行號，加上規則後 48 條命中意見的行號全部正確。沒採用：提高 `MIN_AGY`、放寬 guard 讓 `git grep` 的樣式可以含 `\|`、Carbon、Orchestrator | 2026-12-20 |

## 架構

```text
skills/
├── rgs-core/
│   ├── roles.md                      # M6：rgs-facet 角色列、規則 7 例外
│   ├── references/                   # M6：scripts.md、agy-cli.md 補充
│   ├── scripts/
│   │   ├── rgs_common.py             # M2：call_agy（role、grace_s、程序樹終止、參數檢查、reported_model）
│   │   │                             # M3：isolated_workspace(sealed=)、snapshot
│   │   ├── rgs.py                    # M2：implement／fix 傳 role='implementer'
│   │   ├── guard.py                  # M3：sealed 角色
│   │   ├── doctor.py                 # M3：--flow facet、--model
│   │   └── secret_scan.py            # M1：scan_text
│   └── tests/
│       ├── fake_agy.py               # M2：子程序 sleep、log label、記錄參數；M4：指定 structured_output、寫檔
│       └── test_*.py
├── rgs-facet/
│   ├── SKILL.md                      # M5
│   ├── references/
│   │   ├── verdict.schema.json       # M1（原 Facet M1）
│   │   ├── review-prompt.md          # M1（原 Facet M3）
│   │   └── summary-format.md         # M5
│   ├── scripts/
│   │   ├── verdict.py                # M1（原 Facet M2）
│   │   ├── prompt.py                 # M1（原 Facet M3，密鑰掃描改用 secret_scan.scan_text）
│   │   ├── facet_review.py           # M4
│   │   └── guard_agy.py              # M5
│   └── tests/                        # M1、M4、M5
├── rgs-main/SKILL.md                 # M6：description 區隔
└── rgs-pr/SKILL.md                   # M6：plan 第 5 步、description 區隔
install.ps1                           # M5
README.md、README.en.md               # M6
```

rgs-facet 的腳本以 `os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'rgs-core', 'scripts')` 匯入 `rgs_common` 與 `secret_scan`。

一次送審的資料流（`facet_review.py`，一個角度、一輪）：

1. `prompt.load_plan`：讀計畫檔並截掉附錄。
2. `prompt.scan_secrets`（內部呼叫 `secret_scan.scan_text`）：有命中就回 `secret_suspected`，不送出。
3. `prompt.build_prompt`：組出 prompt；超過上限就回 `plan_too_long`。
4. `rgs_common.snapshot(repo)`。
5. `rgs_common.isolated_workspace('rgs_facet_', sealed=True)`。
6. `rgs_common.call_agy(..., role='reviewer', schema_path=…, timeout_s=AGY_TIMEOUT, grace_s=15)`：參數不合規時 `RgsError` → `forbidden_flag`。
7. 依 `AgyResult.kind` 分類：`timeout`、`error`／`quota` → `agy_error`、`empty` → `empty_output`。
8. `verdict.validate(structured_output, round_no=…)`，再對每條 finding 呼叫 `evidence_found`。
9. 再快照比對，並檢查工作區有沒有 guard 檔以外的新檔：有變動就回 `workspace_modified`，優先於 `ok`。
10. 寫 `meta.json`（要求的模型、`reported_model`、agy 版本、kind、耗時、conversation_id、快照結果、工作區新檔、guard 紀錄、是否為測試替身），stdout 印一行結果 JSON。

## 風險

| 風險 | 機率／影響 | 對策 |
| :-- | :-- | :-- |
| M2 改動所有 agy 呼叫，讓 rgs-main／rgs-pr 壞掉 | 中／高 | 79 個測試加上 sandbox 真 agy 實測；合併後出問題由使用者 `git revert` 該合併 commit |
| 改的是正在使用的 RGS 本身 | 低／中 | Gemini 在另一個 worktree 實作；要等使用者合併、主 checkout pull 之後才生效 |
| Gemini 寫錯跨平台的程序終止程式（不能執行） | 中／中 | spec 寫明兩個平台的 API；用會產生子程序的替身在 Windows 上實跑驗證 |
| M1 搬入的 M3 程式碼從沒審過 | 中／中 | M1 審查時讀完全部內容 |
| 模型前綴檢查讓既有使用者的 profile 失效 | 低／中 | 預設 profile 都是 `gemini-`；錯誤訊息寫明原因與做法 |
| `allowed-tools` 只在呼叫 skill 的那一回合有效，Plan 模式下審查迴圈跨回合後每次都要確認 | 高／中 | 本機驗收時實測（A7）；README 附 settings 權限規則 |
| macOS／Linux 上 agy 執行 hook 與 `killpg` 的行為 | 中／高 | 無法在這台機器驗證；列為未驗證項目 |
| agy 改版後 hook 格式、工具名稱或輸出欄位改變 | 中／高 | `meta.json` 記錄 agy 版本；guard 預設拒絕；README 規定升級後先跑 `doctor.py` |

## 里程碑

### M1：搬入 rgs-facet 專屬模組

- 需求：R-1、R-2、R-3
- 相依：無
- 主要檔案：`skills/rgs-facet/references/{verdict.schema.json, review-prompt.md}`、`skills/rgs-facet/scripts/{verdict.py, prompt.py}`、`skills/rgs-facet/tests/{test_verdict.py, test_verdict_schema.py, test_prompt.py}`、`skills/rgs-core/scripts/secret_scan.py`、`skills/rgs-core/tests/test_scope_secret.py`
- 做法：依 D-20 原樣複製後，由 Gemini 調整：
  - 測試的路徑推算改成 `skills/rgs-facet/scripts`
  - 註解與範本裡引用的 Facet 文件改成 `docs/origins/facet/` 或 rgs-facet 內的位置
  - `prompt.scan_secrets` 改成呼叫 `secret_scan.scan_text`，刪掉自己的樣式表
  - 測試的密鑰樣式依 rgs-core 的門檻調整
- 測試：原本的 34 個 verdict 測試與 M3 的 prompt 測試在新位置通過；`scan_text` 每種內建樣式命中、正常文字不誤判、行號正確、遮蔽後不含原值
- 驗證：`python -m unittest discover -s skills/rgs-facet/tests`、`python -m unittest discover -s skills/rgs-core/tests`

### M2：`call_agy` 強化

- 需求：R-4、R-12
- 相依：無
- 主要檔案：`skills/rgs-core/scripts/rgs_common.py`、`skills/rgs-core/scripts/rgs.py`、`skills/rgs-core/tests/{fake_agy.py, test_common.py, test_flow.py, test_github.py}`
- 要點：D-14、D-15；`--log-file` 存在 `save_as + '.log'`，沒有 `save_as` 時用暫存檔、解析後刪除；`reported_model` 取最後一個 `label="…"`；測試資料的模型名稱改成 `gemini-` 開頭
- 測試：程序樹終止（替身產生子程序並寫出 PID，逾時後兩個 PID 都不存在）；每個禁止參數與角色組合；模型空白或非 `gemini-`；`reported_model` 有 label／沒有 label；原本 79 個測試全過
- 驗證：兩個測試指令；判定通過前用 worktree 的腳本在 sandbox 跑一次真的 implement 與 digest，再用很短的逾時強制結束一次，用 `tasklist` 確認沒有殘留的 agy 程序

### M3：封閉唯讀、快照、doctor

- 需求：R-5、R-6
- 相依：M2（同樣改 `rgs_common.py`；M2 未合併時堆疊）
- 主要檔案：`skills/rgs-core/scripts/{guard.py, rgs_common.py, doctor.py}`、`skills/rgs-core/tests/{test_guard.py, test_common.py, test_doctor.py}`
- 要點：`sealed` 角色只放行 `finish`、`wait`；`isolated_workspace(prefix, files=None, deny=(), read_commands=False, sealed=False)`；`snapshot(path)` 回傳可比較的值（git repo：`status --porcelain=v1 -uall`、`diff HEAD --binary`、未追蹤檔內容的雜湊；非 git：走訪目錄比對相對路徑、大小、修改時間，略過 `.git`）；`doctor.py --flow facet --model M`
- 測試：sealed 對各類工具的決定；快照對新增、修改、刪除、未追蹤檔的偵測，非 git 資料夾也一樣；doctor 在非 git 資料夾執行、模型存在／不存在／非 `gemini-`
- 驗證：兩個測試指令；用真的 agy 在 sealed 工作區跑一次 `--json-schema` 呼叫，確認 `finish` 被放行、結果能取得

### M4：`facet_review.py`

- 需求：R-7
- 相依：M1、M3
- 主要檔案：`skills/rgs-facet/scripts/facet_review.py`、`skills/rgs-facet/tests/test_facet_review.py`、`skills/rgs-core/tests/fake_agy.py`
- 要點：介面 `--plan-file`、`--lens`、`--round`、`--model`、`--timeout`、`--run-dir`、`--repo`、`--prior-stdin`；資料流見「架構」；status 與 exit code 依 D-13；`RUN_DIR` 預設 `tempfile.gettempdir()/rgs-facet/<session>`；`fake_agy.py` 新增「指定 structured_output」與「在工作目錄寫檔」情境
- 測試：用 `fake_agy.py` 端對端跑過每個 status 與 exit code；`workspace_modified`（repo 被改、工作區有新檔）；第二輪需要前輪資料、暫存 schema 把 `resolved` 設為必填；`meta.json` 欄位；`test_double` 標記；用法錯誤是 exit 10
- 驗證：兩個測試指令；用真的 agy 對一份小計畫跑一次 logic 角度

### M5：rgs-facet skill 本體與安裝

- 需求：R-8、R-9、R-10
- 相依：M4
- 主要檔案：`skills/rgs-facet/SKILL.md`、`skills/rgs-facet/references/summary-format.md`、`skills/rgs-facet/scripts/guard_agy.py`、`skills/rgs-facet/tests/{test_skill_md.py, test_guard_agy.py}`、`install.ps1`
- 要點：description 用原 Facet PLAN §1.1 的草稿，名稱改成 rgs-facet；SKILL.md 依原 Facet PLAN §4.2、§4.4、§4.6、§4.8、§4.9，參數用 D-9、D-10，環境檢查改用 `doctor.py --flow facet`；frontmatter `hooks` 的確切寫法在寫 spec 時查官方文件
- 測試：frontmatter 解析與限制；引用的檔案存在；guard 的放行與拒絕
- 驗證：兩個測試指令；在拋棄式的 `-Target` 資料夾實跑 `install.ps1` 與 `-Uninstall`

### M6：文件與 RGS 整合

- 需求：R-11
- 相依：M5
- 主要檔案：`README.md`、`README.en.md`、`skills/rgs-core/roles.md`、`skills/rgs-core/references/{scripts.md, agy-cli.md}`、`skills/rgs-pr/SKILL.md`、`skills/rgs-main/SKILL.md`
- 要點：README 兩個語言版本同步；`agy-cli.md` 補上 Gemini 4 的模型 ID、`-p` 長度上限、耗時、log label；rgs-pr 的 plan 第 5 步改成建議用 `/rgs-facet` 硬化設計；三個 description 互相區隔
- 驗證：auditor 稽核文件與程式一致

### M7：依本機驗收修正 guard hook 與文件

- 需求：R-8、R-9、R-11
- 相依：M1–M6
- 主要檔案：`skills/rgs-facet/SKILL.md`、`skills/rgs-facet/scripts/guard_agy.py`、`skills/rgs-facet/tests/{test_skill_md.py, test_guard_agy.py}`、`README.md`、`README.en.md`
- 要點：hook 指令改用 `$HOME/.claude/skills/rgs-facet/scripts/guard_agy.py`（實測 `${CLAUDE_SKILL_DIR}` 在 hook 中不會被代入）；guard 攔下 `(agy …)`、`{ agy …; }` 與 `command`、`eval`、`time`、`nohup`、`sudo` 前綴（PR #5 延後的意見）；README 權限說明改成實測結果、寫明 guard 只在個人層安裝時生效、已驗證範圍更新
- 驗證：兩個測試指令；合併後用拋棄式 skill 或新 session 實測 guard 擋下 `agy --version`

### M6 之後：本機驗收

不是 Gemini 的實作里程碑，由 Claude 與使用者進行：

1. `install.ps1`，開新 session，`/skills` 確認 `rgs-facet` 出現、description 沒被截斷。
2. A7：Plan 模式下分別試只有 `allowed-tools`、另外加 settings 權限規則，確認會跳確認、被擋，還是直接執行；依結果定案 README。
3. 觸發測試：10 句該觸發、10 句不該觸發；`/rgs-facet` 100% 觸發，自然語句至少 8/10，誤觸發最多 1/10。
4. 試跑：小型 CLI「新增 `--verbose` 參數」，Plan 模式跑完整流程；真的 agy 一次，再用 `RGS_AGY` 注入逾時、亂碼、寫檔、假密鑰。

發現的問題開修正里程碑（M7 起），之後用 `/rgs-pr release` 發佈。

**已發佈**：v1.0.0（2026-10-18，tag 指向 `da2b668`，公開）。附檔 `RGS-v1.0.0.zip`（`git archive` 完整 repo），SHA-256 `8f643e1ec4823ec3286d8f8bd9fb4fbc72e09cbba7eb06bf07c982ddcaa78a1e`；下載回來比對一致；發佈內容與 release notes 的機密掃描通過。

本機驗收紀錄（2026-10-18）：

| 項目 | 結果 | 備註 |
| :-- | :-- | :-- |
| C1 安裝 | 通過 | `install.ps1` 建立 `rgs-facet` junction；新 session 的 skills 與 slash_commands 都有 `rgs-facet` |
| C2 Plan 模式權限與 guard（A7） | 通過（M7 修正後） | 使用者試跑時 `agy --version` 沒被擋。拋棄式專案層 skill 實測：skill 的 hook 會執行，但 hook 指令中的 `${CLAUDE_SKILL_DIR}` 不會被代入、也不是環境變數（hook 只有 `$CLAUDE_PROJECT_DIR`，工作目錄是專案資料夾）；改用 `python -I "$HOME/.claude/skills/rgs-facet/scripts/guard_agy.py" \|\| true` 後成功擋下。M7 合併後，以安裝中的 rgs-facet 在新的無頭 session 觸發 `/rgs-facet` 再執行 `agy --version`，被 guard 擋下。權限：Plan 模式試跑時 doctor 與三次送審都沒跳出確認。SKILL.md 內文的 `${CLAUDE_SKILL_DIR}` 則會展開成 `C:/Users/<使用者>/.claude/skills/rgs-facet`（正斜線） |
| C3 觸發測試 | 通過 | `claude -p` 無頭、每句一個新 session：`/rgs-facet` 觸發；自然語句 9/9；不該觸發 0/10（其中「用 Gemini 寫」「讓 Gemini 寫、你審」載入 rgs-main，「照 SOP 開 PR」載入 rgs-pr）。腳本與結果在 `.rgs/runs/acceptance/` |
| C4 試跑 | 通過 | sandbox calc 專案、Plan 模式：三個角度第 1 輪都 APPROVED（Gemini 4 Argon (High)，各 32–53 秒），快照無變動、guard 無拒絕；原始紀錄在 `%TEMP%/rgs-facet/<session id>/`；計畫檔依 summary-format 寫入審查摘要與附錄；ExitPlanMode 只呼叫一次 |

已排入 M7 的項目：

- `guard_agy.is_direct_agy` 也要攔下 `(agy …)` 子 shell 與 `command`、`eval` 前綴（PR #5 審查意見，延後）。
- hook 指令改用 `$HOME/.claude/skills/rgs-facet/scripts/guard_agy.py`（實測 `${CLAUDE_SKILL_DIR}` 在 hook 中不會被代入）；SKILL.md 備註與 README 寫明 guard 只在個人層安裝時生效。
- README 的 Plan 模式權限規則改成實測格式：`Bash(python -I C:/Users/<使用者>/.claude/skills/rgs-facet/scripts/facet_review.py:*)`（待 C2 確認）。

本機驗收紀錄（2026-12-12，M8–M12 推送 main 前的端到端實測）：在系統暫存目錄的拋棄式 repo（本機 bare repo 當 origin）用 `feat/m12-metrics` 的腳本與真的 agy 執行；agy 在背景從 1.5.28 自動升到 1.5.30，以下都是 1.5.30 的結果。

| 項目 | 結果 | 備註 |
| :-- | :-- | :-- |
| E1 guard 實測（`doctor.py --probe`） | 通過 | `gemini-4-hydrogen-high`：審查者放行 `read_file`、擋下 `write_file`；實作者放行 `read_file`、`edit_file`，擋下清單外的 `write_file`；沒有 guard 不認得的工具名稱 |
| E2 guard 沒有執行 | 通過 | hook 指令指向不存在的腳本：呼叫前自我測試擋下，agy 沒有啟動（0.1 秒）。略過自我測試時 1.5.30 仍然放行（檔案被寫出），agy log 與對話紀錄兩道檢查都抓到（2 個沒有 guard 決定的工具呼叫），判為 `guard_failed` |
| E3 機密與竄改 | 通過 | diff 含執行時組出的假 AWS 金鑰：`land` exit 7、沒有 commit；刪掉一個 assert：`tamper_check.py` exit 6 |
| E4 /rgs-main | 通過 | prepare → implement（Hydrogen High，21 秒）→ autofix（檢查已通過，0 輪）→ check → land，fast-forward 推到 origin 的 main |
| E5 /rgs-pr | 通過 | prepare → implement（24 秒）→ check（影響面索引列出 `add` 簽名變更與 1 處外部呼叫端）→ `review.py --task`（Hydrogen High，57 秒，PASS）→ `ship --no-pr` 推送分支 |
| E6 /rgs-facet | 通過 | `doctor.py --flow facet` 通過；logic、gaps、verifiability 第 1 輪都 APPROVED（`gemini-4-neon-high`，19–39 秒，沒有換模型） |
| E7 batch／digest | 通過 | digest（Hydrogen High）找出 log 裡的 2 個錯誤，引用核對 2/2；batch（Hydrogen Low）5 筆情緒分類全對。第一次 batch 的 schema 外層寫成 `results`，腳本正確拒絕（exit 1），改成 `items` 後通過 |
| E8 遙測 | 通過 | `metrics.jsonl` 有 implement、autofix、review、digest、batch 的紀錄，`status --metrics` 的文字與 `--json` 都正確彙整；紀錄不含路徑、prompt 與回應內容 |

沒有在 1.5.30 重跑：在 GitHub 上開 PR、審查留言、retarget；rgs-facet 的第 2 輪與替補模型。整段約用掉 Gemini 5 小時額度的 6%、週額度的 5%。

## 追溯矩陣

| 需求 | 里程碑 | 測試 | PR |
| :-- | :-- | :-- | :-- |
| R-1、R-2、R-3 | M1 | `rgs-facet/tests/test_verdict*.py`、`test_prompt.py`；`rgs-core/tests/test_scope_secret.py` | #1 |
| R-4 | M2 | `rgs-core/tests/test_common.py` | #2 |
| R-5、R-6 | M3 | `rgs-core/tests/test_guard.py`、`test_common.py`、`test_doctor.py` | #3 |
| R-7 | M4 | `rgs-facet/tests/test_facet_review.py` | #4 |
| R-8、R-9、R-10 | M5 | `rgs-facet/tests/test_skill_md.py`、`test_guard_agy.py` | #5 |
| R-8、R-9、R-11（修正） | M7 | `rgs-facet/tests/test_skill_md.py`、`test_guard_agy.py` | #7 |
| R-11 | M6 | auditor 稽核 | #6 |
| R-12 | M1–M6 | `rgs-core/tests/*`；M2、M3 的 sandbox 實測 | #1–#6 |

## 教訓清單

<!-- 審查中反覆出現的錯誤，寫進之後每份 spec 的「先前的教訓」。前四條來自 Facet 的審查紀錄。 -->

1. 驗證設定或 schema 時，先靜態走訪整個結構，不要只檢查資料剛好走到的分支；否則選填欄位底下的錯誤會被默默略過（出處：Facet PR #2）。
2. 錯誤案例的測試要同時斷言錯誤種類與訊息內容（例如 `__cause__` 與原始說明），不要只斷言有丟例外（出處：Facet PR #2）。
3. 程式刻意區分的邊界（例如 `bool` 與 `int`）要有專屬測試，否則重構時容易被改壞（出處：Facet PR #2）。
4. agy hook 指令中，沒有空白的執行檔路徑不要加引號：Windows 上 `cmd /c` 會執行失敗，agy 以 `invalid UTF-8` 錯誤結束（出處：Facet 預檢 A5b）。
5. 交給 agy 的參數（包括 `--log-file` 這類輸出檔路徑）不能出現主 checkout 的路徑：先寫到系統暫存目錄，結束後再複製（出處：PR #2 fix-1）。
6. 每個測試情境都要真的觸發到：聲稱檢查「不帶 save_as」的測試，必須真的做那次呼叫（出處：PR #2 fix-1）。
7. 規格要求的每個行為都要有斷言，包括逾時等次要路徑上的欄位（例如逾時也要填 `reported_model`）與「取最後一個」這類邊界（出處：PR #2 fix-2）。
8. 測試的 `setUp` 要先建立它用到的資料夾：`helpers.make_repo(root)` 以 `root` 當工作目錄執行 git，`root` 不存在時 Windows 回報 `WinError 267`（出處：PR #3 fix-1）。
9. 錯誤案例要斷言訊息內容，這條在 PR #2、#3 的合併閘門都被提出：寫 spec 時明列「每個錯誤案例斷言哪段訊息」（出處：PR #2、#3）。
10. 多個提早結束的分支不要各自以長參數列呼叫同一個收尾函式；用一個結果 dict 或例外集中收尾（出處：M4 審查，未開修正輪）。
11. 使用者可控的名稱拼進路徑時，字元白名單之外還要排除 `.` 與 `..`，否則會跑出預期的資料夾（出處：PR #4 fix-1）。
12. SKILL.md 的指令要用參數佔位符（例如 `<REVIEWER_MODEL>`），不要寫死參數區塊的值；預先核准的指令路徑要和 `allowed-tools` 的寫法完全一致（出處：PR #5 fix-1）。
13. 文件沒寫明的平台行為（例如 hook 指令會不會代入某個變數）要先實測再設計，不要假設；用拋棄式的專案層 skill 加無頭 `claude -p` 就能驗證（出處：本機驗收 C2）。
14. 修正指示裡的判斷規則，送出前先用真與假的案例清單模擬一遍；PR #7 連續兩輪 major 都是規則本身的漏洞（出處：PR #7 fix-1、fix-2）。
15. 外部模型的耗時與思考量，可能在 agy 和模型 ID 都沒變的情況下改變：逾時上限要留足餘裕，逾時後不要用同樣設定重試；排查時拿同一份 prompt 重跑對照，看 output_tokens，不要只看耗時（出處：2026-10-25 rgs-facet 審查逾時）。
16. 使用者指定的模型名稱先用 `agy models` 與一次最小呼叫確認存在，再寫進設定：GPT-OSS 在 agy 只有 medium，「GPT-OSS high」不存在（出處：2026-11-07 替補模型）。
17. agy 升級後不能只跑 `doctor.py` 與 rgs-facet：sealed 審查不用檔案工具，測不出工具改名。每次升級都用真的 agy 各跑一次審查者（讀檔、嘗試寫檔）與實作者（改清單內、嘗試改清單外）的最小呼叫，對照 `rgs-guard.log` 的工具名稱（出處：2026-11-15 agy 1.5.9 的檔案工具改名）。
18. agy 會自己在背景升版，同一段實測前後的版本可能不同（2026-11-21 從 1.5.12 變成 1.5.13）：實測結果以 `meta.json` 的 `agy_version` 為準，版本變了就重跑工具實測（出處：2026-11-21 Neon 實測）。
19. 「拿不到資料就擋下」的檢查，要逐一列出拿不到資料的每條路徑（欄位缺少或是 None、ID 和預期不同、逾時、格式改變、讀檔失敗），每一條都決定擋下或放行並各有測試；M8 第一版漏了三條（出處：M8 合併閘門第 1 輪）。
20. 外部工具的輸出格式會受使用者設定影響：解析 `git diff`、`git grep` 輸出時，固定所有影響格式的選項，並用含空白、中文、引號的路徑各測一次（出處：M11 合併閘門第 1 輪）。
21. 截取輸出給模型或印到 stdout 時，機密掃描要掃完整原文：只掃截取後的片段，會漏掉開頭落在範圍外的多行私鑰（出處：M10 合併閘門第 2 輪）。
22. 讀 worktree 裡的檔案前，用 `realpath` 確認真實路徑在 worktree 內：只檢查最後一段是不是連結不夠（出處：M10 合併閘門第 2 輪）。
23. 修正指示要求「某種結果不出現」時，寫清楚範圍（哪個檔案、哪種行），否則 Gemini 會寫出連合法結果也排除的測試（出處：M11 fix-3、fix-5）。

## 修訂歷史

| 版本 | 日期 | 變更 |
| :-- | :-- | :-- |
| v1 | 2026-10-17 | 初版：依使用者核准的合併計畫 |
| v1.1 | 2026-10-17 | M1 已合併（PR #1） |
| v1.2 | 2026-10-17 | M2 已合併（PR #2）；教訓 5–7 |
| v1.3 | 2026-10-17 | M3 已合併（PR #3）；教訓 8–10 |
| v1.4 | 2026-10-17 | M4 已合併（PR #4）；教訓 11 |
| v1.5 | 2026-10-18 | M5 已合併（PR #5）；教訓 12；排入 M7 的項目 |
| v1.6 | 2026-10-18 | M6 已合併（PR #6）；M1–M6 全部完成，進入本機驗收 |
| v1.7 | 2026-10-18 | 本機驗收紀錄；M7 已合併（PR #7）；教訓 13–14 |
| v1.8 | 2026-10-18 | 發佈 v1.0.0 |
| v1.9 | 2026-10-25 | rgs-facet 審查逾時：D-21 取代 D-10；教訓 15 |
| v1.10 | 2026-11-07 | rgs-facet 替補模型：D-22 取代 D-9、放寬 D-14 的模型前綴；教訓 16 |
| v1.11 | 2026-11-15 | 適配 agy 1.5.9 與 Gemini 4 Hydrogen：D-23（guard 認得新的檔案工具名稱、Hydrogen 排進替補清單第一順位、evidence 引用規則）；教訓 17 |
| v1.12 | 2026-11-21 | 適配 agy 1.5.12／1.5.13 與 Gemini 4 Neon：D-24（替補清單改為 Neon High → Hydrogen XHigh → Argon High → …）；教訓 18 |
| v1.13 | 2026-12-10 | 更新計畫 M8：D-25（偵測 guard 沒有執行）；教訓 19 |
| v1.14 | 2026-12-10 | 更新計畫 M9：D-26（預設模型改用 agy 1.5.28 現有模型、`model_unavailable`、`doctor.py --probe`） |
| v1.15 | 2026-12-10 | 更新計畫 M10：D-27（選用的 `autofix`、防測試竄改、`check` 的 `test_changes`） |
| v1.16 | 2026-12-10 | 更新計畫 M11：D-28（合併閘門審查的影響面索引、`check` 的 `impact`、`review.exclude`） |
| v1.17 | 2026-12-10 | 更新計畫 M12：D-29（本機遙測、`status --metrics`、`agy.wall_s`）；教訓 20–23 |
| v1.18 | 2026-12-12 | M8–M12 依使用者決定不開 PR、直接推送 main；推送前的端到端實測（agy 1.5.30） |
| v1.19 | 2026-12-20 | D-30（預設模型加入 Gemini Helium、適配 agy 1.6.1、審查規則要求查行號） |
