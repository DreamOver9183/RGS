**繁體中文** | [English](rgs-pr.en.md) · [回到 README](../../README.md)

# 教學二：用 /rgs-pr 開發多個里程碑

**1. 初始化（每個專案一次）**

```
/rgs-pr init
```

這一步會完成環境檢查、`profile.json`、知識庫與權限規則（見[第一次在專案中使用](setup.md#第一次在專案中使用)）。要把這些檔案 commit 進 base 分支之前，Claude 會先問你。

**2. 需求與設計**

```
/rgs-pr plan 新增收藏頁、餐廳詳細頁與分享功能；收藏要能離線保存
```

Claude 會依序：

- 一次問完不清楚的地方
- 寫 `docs/rgs/requirements.md`，每條需求都有編號（R-1、R-2…）與驗收條件
- 派 sub-agent 調查程式架構與測試／CI
- 寫 `docs/rgs/design.md`：已查證的事實、決策紀錄、風險、里程碑 M0…Mn、追溯矩陣、狀態總覽

**你要做的**：讀過設計，回覆「核准」或提出修改。核准之前不會開始寫程式。

**3. 執行一個里程碑**

```
/rgs-pr run M1
```

1. Claude 寫 M1 的規格。
2. sub-agent 啟動 Gemini 實作並跑快速測試。
3. Claude 審查 diff，不通過就寫修正指示，再交給 Gemini 修改。
4. sub-agent 跑完整驗證、更新知識庫與 README（含實際測試數）、把規格存進 `docs/rgs/specs/`，然後 push 分支並開 PR。
5. agy 以新對話、唯讀的方式做合併閘門審查，四個面向各由一個子代理負責；審查輸入附上影響面索引（改動到的定義在 repo 裡的使用處），correctness 與 architecture 先逐一檢查。審查報告會貼在 PR 留言。
6. Claude 在 `docs/rgs/reviews/PR-<N>.md` 逐條裁決：採納、不採納（附理由）或延後到某個里程碑（附理由）。採納的意見交給 Gemini 修正，再複審。
7. 沒有未解決的 blocker／major 時，Claude 會告訴你「PR #N 可以合併」，並附上判定、裁決摘要、測試數與未驗證項目。

**你要做的**：到 GitHub 看 PR 與審查留言，**自己按合併**。Claude 永遠不會執行 `gh pr merge`。

**4. 合併後告訴 Claude**

```
我已經合併 PR #12，請接著做 M2
```

Claude 會依序：

- 同步 base 分支，清掉 M1 的 worktree 與分支
- 把新的決策、慣例與踩坑寫進知識庫
- 更新設計文件的狀態總覽與追溯矩陣
- 開始 M2

**堆疊的里程碑**：M2 依賴還沒合併的 M1 時，Claude 會把 M2 疊在 M1 的分支上（`--stack-on`），不用等你合併 M1 才開工。M1 合併後，Claude 會先執行 `retarget`，把 M2 的 PR 改到 base 分支（squash 合併時會先 rebase），然後才刪 M1 的分支。

**5. 發佈**

```
/rgs-pr release 1.2.0
```

1. sub-agent 稽核文件與程式是否一致（測試數、版本號、指令、路徑、機密）。
2. 修正稽核出的問題。
3. 版本號變更照一般流程開 PR，由你合併。
4. 從合併後的 commit 建置產物，計算 SHA-256，撰寫 release notes。
5. **建立 GitHub release 前，Claude 會先給你確認**，你也可以選擇只建 draft。
