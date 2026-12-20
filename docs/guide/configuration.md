**繁體中文** | [English](configuration.en.md) · [回到 README](../../README.md)

# 專案裡會出現的檔案

| 位置 | 內容 | 進 git |
| :-- | :-- | :-- |
| `.rgs/profile.json` | 專案設定 | 建議納入 |
| `.rgs/.gitignore` | 排除下面三項 | 建議納入 |
| `.rgs/state.json` | 任務狀態（續跑用） | 否 |
| `.rgs/runs/<任務>/` | 規格草稿、prompt、agy 原始輸出、測試 log、審查報告 | 否 |
| `.rgs/metrics.jsonl` | 本機遙測：每次委派的模型、結果、耗時與 token 數（不含 prompt 與路徑），`rgs.py status --metrics` 彙整 | 否 |
| `docs/rgs/` | `/rgs-pr` 的需求、設計、里程碑規格、審查裁決 | 是 |
| `<專案名>.rgs/`（專案旁） | 進行中的 worktree，任務結束後移除 | — |

# 設定參考：.rgs/profile.json

`doctor.py --init` 會產生草稿，沒寫的欄位用預設值。完整範例見 [`templates/profile.example.json`](../../skills/rgs-core/templates/profile.example.json)。

| 欄位 | 預設 | 說明 |
| :-- | :-- | :-- |
| `language.docs`／`commits` | `zh-TW` | Claude 寫的文件與 commit 訊息、agy 審查報告與摘要使用的語言（給 Gemini 的 prompt 範本固定是繁中，可用 `.rgs/templates/` 覆蓋） |
| `knowledge_base` | `["CLAUDE.md"]` | 專案知識庫檔案，每個階段開始時都會重讀 |
| `remote`／`base_branch` | `origin`／`main` | 推送與開 PR 的目標 |
| `docs_dir` | `docs/rgs` | `/rgs-pr` 文件的位置 |
| `worktree_root` | 專案旁的 `<專案名>.rgs` | worktree 放哪裡 |
| `worktree_copy` | `[]` | 需要複製進 worktree 的未追蹤檔案，例如 `local.properties`；這些檔案同時會被視為機密 |
| `shell`／`env` | `bash`／`{}` | 執行建置指令的 shell 與環境變數，例如 `JAVA_HOME` |
| `secrets.deny_read` | `.env*`、`*.pem`、`*.key`、`*_KEY_*`、`*.keystore`、`*.jks` | Gemini 不能讀、不能 commit 的檔案 |
| `secrets.patterns` | `[]` | 額外的機密正規表示式 |
| `commands.quick`／`verify` | 依偵測 | 每輪必跑的快速測試，以及交付前的完整驗證 |
| `agy.implementer.models` | `gemini-helium-high`、`gemini-4-hydrogen-high`、`gemini-4-neon-high` | 實作用模型；可列多個，額度用完或模型不存在時依序改用下一個 |
| `agy.reviewer.models`／`lenses` | `gemini-4-neon-high`、`gemini-helium-xhigh`、`gemini-4-hydrogen-xhigh`／四個面向 | 合併閘門審查的模型與面向 |
| `agy.batch`／`agy.digest` | `gemini-helium-low`、`gemini-4-hydrogen-low`，8 workers／`gemini-helium-high`、`gemini-4-hydrogen-high`，4 workers | 委派任務的模型與平行度 |
| `agy.max_fix_rounds` | `4` | 修正輪數上限（自動與人工修正合計） |
| `agy.auto_fix_rounds` | `2` | `rgs.py autofix` 一次最多自動修正幾輪 |
| `review.exclude` | `[]` | 影響面索引不列的路徑（例如參考素材資料夾） |
| `tests.globs` | `test_*.py`、`tests/**`、`*Test.kt`、`*.test.ts` 等 | 哪些檔案算測試檔（防測試竄改檢查的範圍） |
| `agy.fresh_after_input_tokens` | `400000` | 續寫對話累積超過這個量時，自動改開新對話 |
| `pr.post_review_comment` | `true` | 是否把審查報告貼到 PR |
