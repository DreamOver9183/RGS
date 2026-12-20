# RGS skills：Claude × Gemini 協作開發

**繁體中文** | [English](README.en.md)

讓 Claude Code 指揮 Gemini（透過 Antigravity CLI `agy`）寫程式與審查的流程，共三個 skill。`/rgs-main` 與 `/rgs-pr` 中由 Claude 負責規劃與審查，Gemini 負責實作，Claude 的 sub-agent 處理測試、文件、git 等雜務；`/rgs-facet` 則是在 Plan 模式下讓 Gemini 從三個角度獨立審查 Claude 的實作計畫。每個步驟都有品質閘門，中斷後也能從原處接著做。

流程整理自兩個實際專案（一個 Android App、一個 RimWorld Mod）的協作經驗，當時踩過的坑都寫進了腳本與規則。

## 這是什麼

| 角色 | 做什麼 | 不做什麼 |
| :-- | :-- | :-- |
| 你 | 提需求、核准設計、在 GitHub 合併 PR、核准發佈 | — |
| Claude（主對話） | 釐清需求、寫規格與修正指示、審查 Gemini 的 diff、裁決審查意見、維護知識庫 | 不直接改產品程式碼 |
| Gemini（agy） | 依規格實作、依修正指示修改 | 不能跑 shell 或 git、不能改規格以外的檔案、不能讀機密檔 |
| agy 審查者 | 開新對話、唯讀，從安全、正確性、架構、規格四個面向平行審查 | 不能寫任何檔案 |
| agy 計畫審查者（rgs-facet） | 在空的暫存工作區、只能交回結果（sealed guard），從 logic、gaps、verifiability 三個角度審查計畫；優先用 Gemini，失敗時依序改用替補模型 | 不能讀寫任何檔案 |
| Claude sub-agent | 跑 agy、跑測試、更新文件、commit、開 PR | 不修程式碼，失敗就停下回報 |

為什麼這樣分工：Gemini 便宜、能長時間寫程式，但不能執行建置或測試，偶爾會寫錯或越界；Claude 的強項是把需求講清楚和把關品質。所以 Claude 只寫規格和審查，Gemini 能改哪些檔案由 hook 強制限制，而不只是寫在 prompt 裡請它遵守。

## 三個指令怎麼選

| | `/rgs-main` | `/rgs-pr` | `/rgs-facet` |
| :-- | :-- | :-- | :-- |
| 適合 | 小功能、修 bug、單人 repo | 多個功能或畫面、需要需求與設計文件、需要人工把關 | 要動手之前，先讓另一家模型把計畫挑過一遍 |
| 流程 | 規格 → Gemini 實作 → Claude 審查與測試 → 通過就 push 到 main | 需求 → 設計（你核准）→ 里程碑 → Gemini 實作 → Claude 審查 → 開 PR → agy 獨立審查 → **你合併** → 知識沉澱 → 發佈 | Plan 模式起草 → 三個角度送審 → Claude 逐條裁決、修訂、重審（最多 3 輪）→ 一次 ExitPlanMode 交出附審查摘要的計畫 |
| 不通過時 | Claude 寫修正建議，Gemini 修改，再審一次 | 同左；agy 審查的每條意見都由 Claude 裁決並記錄 | Claude 仲裁採納或駁回，修訂計畫後重審；或停止迴圈由你決定是否直接交付 |
| 產出 | main 上的一個 commit | 每個里程碑一個 PR，`docs/rgs/` 保存需求、設計、規格與審查紀錄 | Plan 模式的計畫檔（含審查摘要與附錄） |
| 子指令 | `status`、`batch`、`digest` | `init`、`plan`、`run M<n>`、`merged <PR#>`、`release <版本>`、`status`、`batch`、`digest` | 無 |

不確定時從 `/rgs-main` 開始。Claude 判斷任務需要多個里程碑時，會建議你改用 `/rgs-pr`。rgs-facet 只審計畫、不寫程式；計畫核准後可以接著用 `/rgs-main` 或 `/rgs-pr` 實作。

## 事前準備

| 需要 | 確認方式 |
| :-- | :-- |
| [Claude Code](https://claude.com/claude-code)（CLI 或桌面版） | — |
| Antigravity CLI `agy` 1.5.12 以上（審查預設的 Neon 從 1.5.12 起提供；實作預設的 Gemini Helium 在 1.6.1 確認可用，清單裡沒有時自動改用 Hydrogen；實測到 1.6.1），且已登入 | `agy --version`；第一次執行 `agy` 會引導登入 |
| Python 3.10 以上（只用標準函式庫） | `python --version` |
| git，並設定好 `user.name`／`user.email` | `git config user.name` |
| 專案有 git remote | `git remote -v` |
| `/rgs-pr` 另外需要已登入的 GitHub CLI | `gh auth status` |

在 Windows 上，profile 裡的建置／測試指令預設用 Git Bash 執行。

## 安裝

```bash
git clone https://github.com/DreamOver9183/RGS.git
powershell -ExecutionPolicy Bypass -File RGS/install.ps1
```

安裝腳本會在 `~/.claude/skills/` 下建立四個 junction 指向這個 repo，之後 `git pull` 更新 repo，skill 也會跟著更新。裝好後**開一個新的 Claude Code session**，輸入 `/` 應該能看到 `/rgs-main`、`/rgs-pr` 與 `/rgs-facet`。

移除方式與 macOS／Linux 的手動安裝見 [安裝與第一次使用](docs/guide/setup.md)。

## 第一次在專案中使用

在專案目錄開啟 Claude Code，第一次執行任一指令時（`/rgs-pr` 的專案先跑 `/rgs-pr init`），Claude 會先檢查環境（agy 版本與模型、Gemini 額度、git 身分、remote），產生 `.rgs/profile.json` 草稿給你確認，專案沒有知識庫時依範本建立 `CLAUDE.md`。

Claude 也會列出建議的權限規則：請你加進專案 `.claude/settings.json` 的 `permissions.allow`，之後就不會每一步都跳出確認。Claude 不能修改自己的設定，所以這一步要由你來做。完整步驟見 [第一次在專案中使用](docs/guide/setup.md#第一次在專案中使用)。

## 快速開始

**小任務：`/rgs-main`**

```
/rgs-main 在 calc.py 加上 div(a, b)，除以零時丟出 ValueError("division by zero")，並補上測試
```

Claude 寫規格，Gemini 在專案旁的獨立 worktree 實作，Claude 審 diff 並跑測試；不通過就寫修正指示讓 Gemini 再改，通過後 push 到 main。高風險的改動可以要求先讓 agy 獨立審查（`--gate`）。→ [完整教學](docs/guide/rgs-main.md)

**多個里程碑：`/rgs-pr`**

```
/rgs-pr init                       ← 每個專案一次
/rgs-pr plan <需求>                ← 寫需求與設計，等你核准
/rgs-pr run M1                     ← 實作、審查、開 PR、agy 合併閘門審查
我已經合併 PR #12，請接著做 M2      ← 你在 GitHub 合併後告訴 Claude
/rgs-pr release 1.2.0              ← 稽核、產物、release notes，建立前先問你
```

你要做的：核准設計；到 GitHub 看 PR 與審查留言，**自己按合併**。Claude 永遠不會執行 `gh pr merge`。→ [完整教學](docs/guide/rgs-pr.md)

**計畫審查：`/rgs-facet`**

```
/rgs-facet <要規劃的任務>
```

Claude 在 Plan 模式起草計畫，交給 Gemini 從 logic、gaps、verifiability 三個角度審查，逐條裁決並修訂（最多 3 輪），最後交出附審查摘要的計畫。送審時，計畫全文會經由 agy 送到 Google 的 Antigravity。→ [完整說明](docs/guide/rgs-facet.md)

**長文件與大量資料：digest、batch**

```
/rgs-main digest logs/app.log 當機前發生了哪些錯誤？各自的原因是什麼？
/rgs-main batch 把 data/names.jsonl 的英文名字音譯成繁體中文
```

agy 在空的暫存資料夾裡唯讀處理，碰不到你的專案；digest 的每條結論都會回原檔核對引用。→ [batch 與 digest](docs/guide/batch-digest.md)

## 中斷與續跑

Claude 用量到上限、Gemini 額度用完、或電腦重開機之後：

```
/rgs-main status
/rgs-pr status
```

Claude 會讀 `.rgs/state.json`（每個任務的 worktree、分支、Gemini 對話 ID、修正輪數、目前步驟），以及 `/rgs-pr` 的設計狀態表，從中斷的步驟接著做。說「用量恢復了，請繼續」也可以。

## 什麼時候需要你介入

| 時機 | 你要做的 |
| :-- | :-- |
| 第一次在專案中使用 | 確認 profile 的指令與機密清單，加入權限規則 |
| `/rgs-pr` 設計完成 | 核准或修改設計 |
| `/rgs-pr` PR 準備好 | 在 GitHub 審閱並合併，然後告訴 Claude |
| 修正超過 4 輪 | 決定要換模型、拆小任務，還是同意由 Claude 接手 |
| Gemini 額度用完 | 決定要換模型、稍後再試，還是由 Claude 接手 |
| push 被拒（分支保護等） | 改用 `/rgs-pr`，或自行處理權限 |
| 建立 GitHub release | 確認版本號、產物與 notes |

Claude 不會在沒有你同意的情況下親手寫產品程式碼，也不會 force push。

## 安全重點

- **隔離的 worktree**：Gemini 在專案旁的 `<專案名>.rgs/<任務>` 工作，你的主 checkout 不受影響。
- **Guard hook**：Gemini 只能寫入規格列出的檔案、不能讀機密檔，shell 只放行唯讀指令；偵測到 guard 沒有執行時，結果判為 `guard_failed`，不會被當成成功。
- **rgs-facet 的審查者不能讀寫檔案**：它在空的暫存工作區裡只能交回結果，送審前後還會比對快照。
- **Secret scan**：commit 前掃描 staged diff 中的金鑰樣式與受保護檔名；命中就不 commit。
- **不自動合併、不 force push**：`/rgs-pr` 的 PR 一律由你合併；`/rgs-main` 只做 fast-forward push。

完整說明見 [安全機制](docs/guide/safety.md)。

## 詳細文件

| 想知道 | 看這份 |
| :-- | :-- |
| 安裝、移除、macOS／Linux、第一次在專案中使用 | [安裝與第一次使用](docs/guide/setup.md) |
| `/rgs-main` 的完整流程（修正輪、autofix、`--gate`） | [教學：/rgs-main](docs/guide/rgs-main.md) |
| `/rgs-pr` 的完整流程（里程碑、堆疊、合併閘門、發佈） | [教學：/rgs-pr](docs/guide/rgs-pr.md) |
| `/rgs-facet` 的參數、替補模型、異常處理、Plan 模式權限 | [教學：/rgs-facet](docs/guide/rgs-facet.md) |
| digest 與 batch 的細節 | [batch 與 digest](docs/guide/batch-digest.md) |
| `.rgs/profile.json` 的欄位、專案裡會出現的檔案 | [設定與專案檔案](docs/guide/configuration.md) |
| worktree、guard、rgs-facet 四層防護等安全機制 | [安全機制](docs/guide/safety.md) |
| 常見問題的原因與處理 | [疑難排解](docs/guide/troubleshooting.md) |
| 各版 agy 的實測紀錄與限制 | [已驗證範圍與限制](docs/guide/verification.md) |
| repo 結構、執行測試、調整流程 | [repo 結構與開發](docs/guide/development.md) |
| 給 Claude 的規則、品質閘門、腳本參數與 exit code | [`skills/rgs-core/references/`](skills/rgs-core/references/) |

## 已驗證範圍

- 在 Windows 11 上用真的 agy 實測，目前實測到 agy 1.6.1；macOS／Linux 尚未驗證。
- agy 升級後行為可能改變，建議先跑 `doctor.py --probe` 再使用。
- Gemini 的審查意見只是參考，最後都由 Claude 逐條裁決；最終要不要合併，由你決定。

各版 agy 實測過哪些流程、還有哪些沒重跑，見 [已驗證範圍與限制](docs/guide/verification.md)。
