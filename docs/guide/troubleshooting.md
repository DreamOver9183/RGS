**繁體中文** | [English](troubleshooting.en.md) · [回到 README](../../README.md)

# 疑難排解

| 狀況 | 原因與處理 |
| :-- | :-- |
| 輸入 `/` 看不到指令 | 安裝後要開新 session；確認 `~/.claude/skills/` 下有四個資料夾（`rgs-core`、`rgs-main`、`rgs-pr`、`rgs-facet`） |
| 每一步都跳出權限確認 | 把 `doctor.py --init` 列出的規則加進 `.claude/settings.json`；規則與指令的路徑寫法（引號、斜線）必須一字不差 |
| ⚠️ agy 額度用完 | 等額度恢復後用 `status` 續跑，或在 profile 的 `models` 加上備援模型 |
| Gemini 一直被 guard 擋 | 看回報中的 `guard_denials`：要改清單外的檔案就請 Claude 判斷是否擴充；要跑指令則由 Claude 代跑 |
| `land` 被拒（分支保護） | 這個 repo 不允許直接推 main，改用 `/rgs-pr` |
| 中文輸出變亂碼 | Windows 主控台是 cp950；腳本已處理。自己寫腳本時記得指定 `encoding='utf-8'` |

更多情況見 [`references/troubleshooting.md`](../../skills/rgs-core/references/troubleshooting.md)。
