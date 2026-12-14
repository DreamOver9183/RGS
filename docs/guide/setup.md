**繁體中文** | [English](setup.en.md) · [回到 README](../../README.md)

# 安裝

1. 取得這個 repo：

   ```bash
   git clone https://github.com/DreamOver9183/RGS.git
   ```

2. 執行安裝腳本：

   ```bash
   powershell -ExecutionPolicy Bypass -File RGS/install.ps1
   ```

   它會在 `~/.claude/skills/` 下建立 `rgs-core`、`rgs-main`、`rgs-pr`、`rgs-facet` 四個 junction（三個 skill 資料夾加上 rgs-core），指向這個 repo，所以之後 `git pull` 更新 repo，skill 也會跟著更新。所有資料夾都要安裝：`rgs-main`、`rgs-pr` 與 `rgs-facet` 都會用到同層的 `rgs-core`。若個人指令目錄已存在舊版 `~/.claude/commands/rgs-facet.md`，安裝腳本會跳出衝突警告，請手動確認並處理。

3. **開一個新的 Claude Code session。** skill 只在 session 開始時載入。輸入 `/` 應該能看到 `/rgs-main`、`/rgs-pr` 與 `/rgs-facet`。

移除：`powershell -ExecutionPolicy Bypass -File RGS/install.ps1 -Uninstall`。這只會刪除 junction，不會刪除 repo。

macOS／Linux 沒有安裝腳本，可以手動建立符號連結（尚未在這些平台驗證）：

```bash
ln -s "$PWD/RGS/skills/rgs-core" "$PWD/RGS/skills/rgs-main" "$PWD/RGS/skills/rgs-pr" "$PWD/RGS/skills/rgs-facet" ~/.claude/skills/
```

# 第一次在專案中使用

在專案目錄開啟 Claude Code，第一次執行任一指令時，Claude 會先跑環境檢查：

```
/rgs-pr init          ← /rgs-pr 的專案
/rgs-main <任務>      ← /rgs-main 會自動做精簡版的檢查
```

會發生這些事：

1. **環境檢查**：確認 agy 版本與模型、Gemini 額度、git 身分、remote、工作樹是否乾淨；`/rgs-pr` 還會檢查 `gh` 登入。
2. **產生 `.rgs/profile.json`**：自動偵測建置與測試指令（Gradle、npm、dotnet、cargo、go、pytest／unittest）、知識庫檔名（`CLAUDE.md`／`AGENTS.md`）以及機密檔。Claude 會把草稿給你確認，例如：「quick 指令用 `./gradlew testDebugUnitTest` 對嗎？」
3. **知識庫**：專案沒有 `CLAUDE.md` 或 `AGENTS.md` 時，Claude 會依範本建立一份，內容包括架構規範、機密規則、常用指令、慣例與踩坑紀錄。
4. **權限規則**：Claude 會列出建議的規則，例如：

   ```
   Bash(python -I "D:/My Tools/RGS/skills/rgs-core/scripts/rgs.py":*)
   ```

   把它們加進專案 `.claude/settings.json` 的 `permissions.allow`，之後就不會每一步都跳出權限確認。Claude 不能修改自己的設定，所以這一步要由你來做。
