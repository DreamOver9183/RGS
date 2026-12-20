# RGS skills 知識庫

> Claude、Gemini 與 sub-agent 共用的專案規範。每段工作完成後只補「新的架構決策、新慣例、踩到的坑」，不要寫進度或流水帳。不要寫本機絕對路徑或 commit hash。

## 文件指引

| 想知道 | 看哪裡 |
| :-- | :-- |
| 使用方式、安裝、repo 結構 | `README.md`（精簡入口與路由）、`docs/guide/`（各主題的詳細文件）；中英文各一份（英文是 `*.en.md`），內容要同步 |
| 進行中工作的需求、設計、進度 | `docs/rgs/requirements.md`、`docs/rgs/design.md` |
| 各里程碑規格與審查裁決 | `docs/rgs/specs/`、`docs/rgs/reviews/` |
| agy 的實測行為（旗標、hook、工具名稱、輸出、逾時；1.4.0 起各版補充） | `skills/rgs-core/references/agy-cli.md` |
| 腳本參數與 exit code | `skills/rgs-core/references/scripts.md` |
| 角色與硬性規則 | `skills/rgs-core/roles.md` |
| 整理流程時參考的原始素材 | `docs/origins/` |

## 環境

| 項目 | 值 |
| :-- | :-- |
| 語言 | Python 3.10 以上，**只用標準函式庫** |
| 測試框架 | `unittest` |
| 安裝腳本 | `install.ps1`（Windows PowerShell 5.1） |
| 必要的本機設定 | 無 |

## 架構規範

- 每個 skill 是 `skills/` 下的一個資料夾，由 `install.ps1` 以 junction 連到 `~/.claude/skills/`。`rgs-core` 沒有 `SKILL.md`，不會變成指令，只放共用的規則、範本、腳本與測試。
- `SKILL.md` 保持精簡：流程步驟寫在 `SKILL.md`，行為與規則放在 `rgs-core` 的腳本、範本與 references。
- `SKILL.md` 中的指令用參數佔位符（例如 `<REVIEWER_MODELS>`），不寫死參數值；要預先核准的指令，路徑寫法必須和 frontmatter `allowed-tools` 完全一致。
- 腳本只用相對於自身位置（`os.path.dirname(__file__)`）的路徑找範本與其他腳本，不依賴目前工作目錄或安裝位置。其他 skill 的腳本以 `<skill>/../rgs-core/scripts` 匯入 `rgs_common`。
- 每個腳本在 stdout 印出一個 JSON 摘要，以 exit code 表示結果。新增或改變 exit code 時，同步更新 `references/scripts.md`。
- 所有 agy 呼叫都經過 `rgs_common.call_agy`；guard（`guard.py`）預設拒絕，遇到未知工具、壞掉的輸入或例外都輸出拒絕。
- 跨平台：腳本不依賴 bash、`timeout`、`find`、`/dev/null`；子程序的 stdin 用 `subprocess.DEVNULL`；直譯器名稱不寫死 `python3`。
- 使用者可控的名稱（例如 session id）拼進路徑時，除了字元白名單，還要排除 `.` 與 `..`。
- 給 `agy --json-schema` 的 schema 只用已驗證的關鍵字：`type`、`properties`、`required`、`enum`、`items`。
- 讀 worktree 裡的檔案（測試快照、未追蹤的新檔）前，用 `os.path.realpath` 確認真實路徑仍在 worktree 內，並略過符號連結；父層資料夾也可能是連結或 junction。
- 會印到 stdout 或寫進給 agy 的輸入的外部文字（測試輸出、程式碼片段、錯誤訊息）要經過 `secret_scan.scan_text`，而且掃完整原文，不是截短後的片段；錯誤訊息另外遮掉路徑與網址帳密（`impact_index.sanitize_error`）。
- 寫遙測紀錄（`rc.record_metric`）的任何失敗都不能讓指令失敗或改變 exit code；紀錄不含 prompt、回應、路徑與 diff。

## 機密規則（不可違反）

- 本 repo 沒有機密檔。任何 agent 都不得讀取、列印或 commit `.env`、`*.pem`、`*.key` 等檔案。
- 測試中的假金鑰（例如密鑰掃描測試）在執行時組出來，不要寫成字面值。
- repo 是公開的：文件與範本不得含本機絕對路徑、帳號資訊或私人專案內容。

## 常用指令

| 目的 | 指令 |
| :-- | :-- |
| 快速檢查 | `python -m unittest discover -s skills/rgs-core/tests`，有 `skills/rgs-facet/tests` 時再跑一次該資料夾 |
| 完整驗證 | 同上 |

## 慣例

- Commit：`type(scope): 摘要`（繁體中文）；內文說明原因。scope 用 skill 或模組名稱，例如 `rgs-core`、`rgs-pr`、`review`。
- 分支：`feat/…`、`fix/…`、`chore/…`。
- 使用者文件：README 只放精簡內容與連結；新增或修改的細節寫進 `docs/guide/` 對應的主題檔，中英文（`<主題>.md`、`<主題>.en.md`）同時改。
- 測試：放在各 skill 的 `tests/`，檔名 `test_<模組>.py`，用 `unittest.TestCase`。測試用 `os.path.dirname(__file__)` 推算路徑，把腳本資料夾加進 `sys.path`（見 `rgs-core/tests/helpers.py`）。
- `helpers.make_repo(root)` 以 `root` 當工作目錄執行 git：測試要先 `os.makedirs(root)`，否則 Windows 回報 `WinError 267`。
- 測試不呼叫真的 agy 或 gh：用 `tests/fake_agy.py`（環境變數 `RGS_AGY`）與 `tests/fake_gh.py`（`RGS_GH`），不消耗額度。
- `install.ps1` 只用 ASCII：Windows PowerShell 5.1 會用 ANSI 字碼頁讀沒有 BOM 的腳本。
- `.gitattributes` 強制 LF。

## 設計模式

- 驗證器分兩段：先靜態檢查整個 schema（不支援的關鍵字、型別名稱、結構），再比對資料。
- guard 程式本身 fail-closed：例外、壞掉的輸入、未知工具都輸出拒絕。但 agy 1.5.25 起 hook **執行失敗**（找不到執行檔、逾時、輸出不是 JSON）會被放行，所以 `call_agy` 呼叫前先自我測試 hook，呼叫後讀 agy log、對照對話紀錄與 guard log；任何一道不過就是 `guard_failed`，結果不採用。不要加跳過這些檢查的開關。

## 踩坑紀錄

<!-- 依領域分組；每條寫「現象 → 原因 → 做法」。agy 的完整實測結果在 references/agy-cli.md。 -->

### agy

- agy 回報 `status: SUCCESS` 但其實沒完成 → timeout、工具被拒、子代理沒回報時都可能回 SUCCESS → 只看腳本的分類結果、guard 紀錄與實際 diff。
- `--json-schema` 的結果不能從 `response` 解析 → `response` 是模型自己寫的 JSON 加上 `finish` 工具參數兩段接在一起 → 只讀 `structured_output`。
- agy hook 沒有執行、agy 以 `invalid UTF-8` 錯誤結束 → Windows 上 hook 以 `cmd /c` 執行，沒有空白的路徑加了引號就會失敗 → 執行檔路徑只在含空白時加引號。
- 少傳 `--model` 時呼叫的是 Claude → 使用者的 agy 預設模型是 Claude Opus → `--model` 必傳且是完整 ID；實作只能 `gemini-` 開頭，審查（rgs-facet 替補）可以 `gemini-`、`gpt-oss-`、`claude-` 開頭（`call_agy` 的 `check_agy_args` 依角色檢查）。
- 沒有自訂 profile 的專案，實作、審查、batch、digest 全部失敗 → agy 1.5.28 拿掉 3.8 Flash、Argon、GPT-OSS，傳入已下架的模型 exit 1、`error` 含 `is not recognized as a known model` → rgs 判為 `model_unavailable` 並換下一個模型；模型名稱先用 `agy models` 確認再寫進設定，agy 升版後跑 `doctor.py`（某個角色沒有可用模型時 fail）。
- 逾時被強制結束後仍留下程序 → agy 會另外啟動 language server 子程序，只結束 agy 本身不夠 → `call_agy` 以新的程序群組啟動，逾時時終止整個程序樹（`kill_tree`）。
- rgs-facet 的審查逾時，看起來沒有回應 → 模型的思考量會在 agy 版本不變時改變：Gemini 4 Argon High（已在 1.5.28 下架）從 2026-10-25 起，對同一份 prompt 的思考量變成 3–10 倍（產出速度不變），300 秒必定逾時，同樣設定重試也一樣 → `AGY_TIMEOUT` 900、背景執行；逾時改用下一個替補模型，不用同樣設定重試；排查時拿同一份 prompt 重跑對照，看 agy 對話紀錄的 `output_tokens`（位置見 `agy-cli.md`）。
- 帶 `--json-schema` 的 prompt 寫「不要使用任何工具」→ 結果只能經由 agy 加入的 `finish` 交出，模型有時照字面用文字輸出，agy 再要求呼叫 `finish`，整份結果重產一次 → prompt 明說用 `finish` 交出結果。
- agy 回 `ERROR`、`The stream was interrupted`，卻有 `structured_output` → 伺服器串流閒置 5 分鐘時 agy 會自動重試，成功後仍回 ERROR（1.5.13 的 changelog 說已改回 SUCCESS，未實測）→ 照 `error` 處理；rgs-facet 直接換下一個替補模型。
- agy 升級後 Gemini 宣稱完成但沒改到檔案、審查者說讀不到檔案 → agy 1.5.9 把檔案工具改名（`read_file`、`write_file`、`edit_file`，路徑參數 `Path`），changelog 沒寫；guard 不認得就全部拒絕，agy 照樣回 SUCCESS → agy 每次升級後，用真的 agy 各跑一次審查者與實作者的最小呼叫，看 `rgs-guard.log` 裡的工具名稱，再把新名稱加進 `guard.py` 的 `READ_TOOLS`／`WRITE_TOOLS` 並補測試；能執行程式、連網或排程的新工具（`run_workflow`、`swarm`、`schedule`、`search_web`）不放行。
- rgs-facet 的 `evidence_found` 全是 `false` → Gemini 4 Hydrogen 會把多段引用接成一個 `evidence`，逐字比對失敗 → 審查 prompt 要求 `evidence` 只放一段連續的原文；換審查模型後先看一次 `evidence_found` 的比例。
- 以為 Neon 額度用完時可以換 Hydrogen 或 Carbon → `agy usage --json` 列出的「Gemini Models」包含 Neon、Carbon、Helium、Hydrogen 與所有 Orchestrator，Claude 自己一池（「Claude and GPT models」）→ 替補清單裡的 Gemini 模型只防「模型不存在」與個別模型故障；額度用完時能接手的只有 Claude（rgs-facet 最後順位 `claude-opus-5-5-high`），額度依據以 `agy usage --json` 為準。
- 實測做到一半 agy 版本變了 → agy 會自己在背景升版（2026-11-21 從 1.5.12 變成 1.5.13，2026-12-10 從 1.5.27 變成 1.5.28，2026-12-19 發現已從 1.5.30 變成 1.6.1）→ 以 rgs-facet `meta.json` 的 `agy_version` 為準，版本變了就用 `doctor.py --probe` 重跑審查者與實作者的工具實測。
- 審查者的 `guard_denials` 出現多行 PowerShell 指令 → agy 1.5.13 起模型會把相關的 shell 指令串成一條（含 `$` 變數、`foreach`），guard 只放行單一唯讀指令 → 屬於正常現象，模型被擋後會改用 `Get-ChildItem`、`rg`、`read_file`；不要為此放寬 guard。
- 把 hook 指令改壞後，agy 照樣寫入檔案並回 SUCCESS → agy 1.5.25 起 hook 執行失敗一律放行，只有 exit 0 並回 `deny` 才會擋 → `call_agy` 的三道檢查判成 `guard_failed`；改 hook 的安裝方式後，先確認自我測試通過。
- 審查明明正常結束卻判成 `guard_failed`（`finish x1` 沒有 guard 決定）→ agy 先做參數驗證，被退回的呼叫（結果 step `status: INVALID`、`error` 以 `invalid arguments` 開頭）不執行、也不經過 hook，對話紀錄卻有它 → `unguarded_tool_calls` 只在 `step_index` 連號、結果 step 能一一對上時才不計入這種呼叫；改這段比對時，對不上的情況一律照舊計入，不要為了減少誤判而放寬。
- 用 agy 回報的 `duration_seconds`、`usage` 算單次成本，續寫的對話數字大得不合理 → 續寫的對話裡兩者都是從對話建立起累計 → 耗時用 rgs 自己量的時間，用量取和上一次的差值。
- 連續做幾個里程碑，合併閘門把 5 小時額度用光 → Neon High 審一次約用掉 5 小時額度的 18%（約 9 分鐘），Hydrogen High 約 8%（3–5 分鐘），實作與修正各約 1–4% → 第 1 輪用 Neon High；上一輪的意見都已修好、只需確認時，改用 Hydrogen High；額度不夠時用 `agy usage --json` 的 `reset_time` 等重置。
- 審查者的 `git grep -n` 被 guard 擋下 → 樣式裡的 `|`、`<`、`>`、`;` 在引號內也算；`guard.log` 只留指令前 200 字元，看起來單純的指令可能是後段含這些字元 → 規則與 prompt 要求用重複的 `-e` 代替 `\|`；查原因時到對話紀錄看指令全文，不要放寬 guard。
- 合併閘門意見的行號可能是數出來的 → agy 1.6.1 起 `read_file` 不附行號 → 審查規則第 7 條要求用 `git grep -n` 等指令查行號；agy 升版後順便看一次 `read_file` 的輸出格式。
- 新模型在自己出的考題上全部滿分，看不出差別 → 素材太簡單，分不出高低 → 只能得出「沒有比較差」，用耗時與額度決定；要比品質就得出更難的題目。合併閘門的第一順位不要和實作用同一個模型（D-30），以免漏掉同樣的盲點。
- 審查者從參數推測出主 checkout 的位置 → 只要參數出現主 checkout 的路徑（包括 `--log-file`）就可能洩漏 → 輸出檔先寫系統暫存目錄，agy 結束後再複製到 run 目錄。

### rgs 流程（開發本 repo 時）

- 堆疊的里程碑缺少剛合併的另一個里程碑 → 它的分支源自那次合併之前的 main（例如 M2 在 M1 合併前開出，M3、M4 疊在 M2 上）→ `prepare` 後確認需要的模組都在，缺少時在任務 worktree 合併 `origin/main`；父 PR 合併後、開子 PR 前再合併一次最新的 `origin/main`，PR 的 diff 才只含自己的改動。
- 合併閘門的意見很多，修正輪數不夠用 → `agy.max_fix_rounds`（4）由 Claude 審查的修正與閘門意見的修正共用；M11 兩輪閘門 19 條意見，加上兩次是 Gemini 把測試寫錯，用到第 5 輪 → 同一輪的意見寫成一份修正指示；要求「某種結果不出現」時寫清楚範圍（哪個檔案、哪種行）；超過上限時停下來問使用者是否加 `--force`。

### git

- 解析 `git diff` 的路徑多了 `i/`、`w/` 前綴或結尾的 Tab → 使用者設定 `diff.mnemonicPrefix`、`diff.noprefix`、外部 diff 與 textconv 都會改變輸出；路徑含空白時 `---`／`+++` 標頭結尾有 Tab，含引號或控制字元時是 C 風格引號 → 解析用的 `git diff` 固定 `--src-prefix=a/ --dst-prefix=b/ --no-ext-diff --no-textconv`；`git grep` 加 `-z` 與 `-c grep.column=false`（輸出變成 `路徑\0行號\0內容`）。
- 用 `git diff --name-only` 找改動的檔案，改名前的舊檔被漏掉 → git 預設偵測改名，只列新檔名 → 加 `--no-renames`。

### Claude Code

- 在安裝了 rgs-facet 的 session 裡，Bash 指令被擋下、訊息說「不要直接執行 agy」→ Claude 端的 `guard_agy.py` 看到某一行以 `agy` 開頭就擋，heredoc 裡的 Python 變數（`agy = …`）也算；查額度用 `doctor.py` 而不是 `agy usage` → 自己寫的腳本不要用 `agy` 當變數名稱或行首字。
- skill 的 hook 沒有生效 → hook 指令中的 `${CLAUDE_SKILL_DIR}` 不會被代入、也不是環境變數（SKILL.md 內文的才會代入，展開成正斜線路徑）；hook 只拿得到 `$CLAUDE_PROJECT_DIR`，工作目錄是專案資料夾 → hook 用 `$HOME/.claude/skills/<skill>/...`，並寫明只在個人層安裝時生效。
- 從 Claude Code session 裡執行 `claude -p` 回報未登入 → 子程序繼承了 session 的 `CLAUDE_*`、`ANTHROPIC_*` 變數，會走 host 的認證 → 執行前移除這些變數；CLI 本身要先在獨立終端機 `claude auth login`。

### GitHub

- `gh release create --target <短 SHA>` 回 HTTP 422 `target_commitish is invalid` → GitHub API 不接受短 SHA → 用 `git rev-parse <commit>` 取完整 SHA 再傳。

### Python

- 腳本用 `python -I` 執行時 import 同資料夾或 rgs-core 的模組失敗 → Python 3.11 起 `-I` 不會把腳本所在資料夾放進 `sys.path` → 每個腳本與會被匯入的模組，自己把所在資料夾（rgs-facet 另外加上 `../rgs-core/scripts`）插進 `sys.path`，不依賴呼叫端。

### Windows 終端機

- 在 Git Bash 用 `python -c` 讀含中文的管道輸出會變亂碼 → 預設用系統編碼（cp950）解碼 → 讀 `sys.stdin.buffer` 再用 UTF-8 解碼，輸出前 `sys.stdout.reconfigure(encoding="utf-8")`。
