**繁體中文** | [English](rgs-main.en.md) · [回到 README](../../README.md)

# 教學一：用 /rgs-main 完成一個小任務

以「在 `calc.py` 加上除法」為例。

**1. 交辦任務**

```
/rgs-main 在 calc.py 加上 div(a, b)，除以零時丟出 ValueError("division by zero")，並補上測試
```

**2. Claude 寫規格。** Claude 先讀相關程式碼與知識庫，寫出 `.rgs/runs/add-div/spec.md`，內容包括目標、**可修改的檔案**（例如只有 `calc.py` 與 `tests/test_calc.py`）、實作要點、驗收條件、必要測試，以及過去踩過的坑。Gemini 只能寫入這份清單上的檔案。

**3. Gemini 實作。** Claude 在專案旁的 `<專案名>.rgs/add-div` 開一個獨立的 worktree 與分支 `rgs/add-div`，在背景啟動 Gemini。小任務大約 1–3 分鐘，一個里程碑大約 5–20 分鐘。你的主 checkout 不會被動到，等待期間可以繼續做自己的事。

**4. Claude 審查。** 完成後，Claude 會依序：

- 檢查 Gemini 是否只改了允許的檔案，以及是否有被 guard 擋下的操作
- 完整讀過 diff，檢查正確性、編譯風險、規格與測試、專案慣例
- 跑 profile 裡的 quick 與 verify 測試

**5. 不通過就修正。** 例如 Claude 發現測試沒涵蓋負數與 `0.0`，就會寫出具體的修正指示（檔案、位置、要改成什麼），交回同一個 Gemini 對話修改，再審一次。最多 4 輪，超過就停下來問你。只是測試沒過時，也可以讓 `rgs.py autofix` 自動把失敗輸出交給 Gemini 修（最多 2 輪；偵測到刪測試、assert 變少或加 skip 就停下），通過後 Claude 才審 diff。

**6. 通過就進 main。** Claude 寫好 commit 訊息，然後依序：

- 跑 secret scan
- 建立 commit
- 如果遠端 main 在這段期間有新 commit，先 rebase 並重跑測試
- fast-forward push 到 `origin/main`
- 同步你的本地 main
- 移除 worktree 與分支

**7. 回報。** Claude 會列出 commit hash、改了哪些檔案、修正輪數、測試結果，以及還沒驗證的項目。回報開頭的標記表示結果是誰做的：🧩 Gemini 完成並通過檢查、⚡ Claude 自己完成、⚠️ 有異常或降級。

想多一道把關時，可以要求「這個改動先讓 agy 獨立審查再推」（`--gate`），適合安全性或資料遷移這類高風險變更。
