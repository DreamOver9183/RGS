**繁體中文** | [English](safety.en.md) · [回到 README](../../README.md)

# 安全機制

- **隔離的 worktree**：Gemini 在專案旁的 `<專案名>.rgs/<任務>` 工作，合併閘門審查在另一個 detached worktree 進行，你的主 checkout 不受影響。worktree 刻意不放在 `%TEMP%`，因為 Windows 的 Smart App Control 會擋下那裡的測試 DLL，造成「0 個測試」看起來像通過。
- **Guard hook**：agy 的全域設定會自動執行所有工具，而且 `--mode plan` 也擋不住寫入。所以 rgs 在 worktree 裡放了一個 PreToolUse hook（`.agents/hooks.json` → `rgs-guard.py`），規則如下：
  - 只允許寫入規格列出的檔案
  - shell 只放行唯讀的列目錄與搜尋指令，禁止串接與重新導向
  - 禁止讀取機密檔
  - 子代理的工具呼叫同樣受限
  - guard 程式本身出錯時一律拒絕
  - agy 1.5.25 起，hook **執行失敗**（例如找不到直譯器）時 agy 會放行，所以 rgs 每次呼叫前先自我測試 hook，呼叫後再讀 agy 的 log、對照 agy 的對話紀錄與 guard 紀錄；只要有一個工具呼叫沒經過 guard，結果就判為 `guard_failed`，不會被當成成功
- **rgs-facet 四層防護**：
  1. **參數由腳本寫死並檢查**：`facet_review.py` 檢查並寫死所有參數，禁止 `--mode`、`--sandbox`、`--add-dir`、`--continue` 等旗標，每個審查模型都必須是以 `gemini-`、`gpt-oss-` 或 `claude-` 開頭的完整 ID（agy 的預設模型可能是 Claude，所以不能省略 `--model`）。寫程式的模型仍然只能是 `gemini-` 開頭。
  2. **空的暫存工作區與 sealed guard**：審查者的工作區是完全獨立的空暫存資料夾，工作區放 PreToolUse hook，sealed guard 只放行 `finish` 與 `wait`，嚴格封鎖讀檔、寫檔、shell 與子代理。
  3. **呼叫前後快照比對**：送審前後比對專案與工作區快照，偵測到任何檔案異動即中止（`workspace_modified`）。
  4. **Claude 端防護**：Claude 端的 `guard_agy.py` 擋下直接執行未經包裝的 `agy`。限制：只在 rgs-facet 安裝於個人層（`~/.claude/skills/`，`install.ps1` 的預設）時生效；它是第二道防線，agy 端的唯讀由 sealed guard 保證。
  - **未覆蓋範圍**：`.gitignore` 的檔案、專案以外的檔案不在快照比對範圍；你自己同時改檔會被當成改動。
- **不相信自我回報**：agy 在 timeout、工具被拒、子代理沒回報時都可能回報 SUCCESS。腳本以實際產出、git diff、範圍檢查與測試結果判斷成敗。
- **Secret scan**：commit 前掃描 staged diff 中的金鑰樣式與受保護檔名；命中就不 commit。
- **不自動合併、不 force push**：`/rgs-pr` 的 PR 一律由你合併；`/rgs-main` 只做 fast-forward push。
