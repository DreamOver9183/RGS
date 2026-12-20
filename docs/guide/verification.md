**繁體中文** | [English](verification.en.md) · [回到 README](../../README.md)

# 已驗證範圍與限制

- 在 Windows 11 與 agy 1.4.0 上，用真的 Gemini 跑過以下流程：
  - `/rgs-main`：實作、修正輪、遠端前進時 rebase 後推送
  - `/rgs-pr`：在 GitHub 上開 PR、堆疊 PR、審查留言、retarget、draft release
  - batch 與 digest
- rgs-facet 的實測狀態：安裝、觸發測試（`/rgs-facet` 觸發、自然語句 9/9、誤觸發 0/10）、Plan 模式完整試跑、guard（修正後以 `$HOME` 路徑實測擋下）都已在 Windows 驗證；macOS／Linux 未驗證。替補模型（agy 1.5.2，2026-11-07）：第一個模型失敗後換到 `gemini-3.8-flash-high` 並取得有效 verdict、額度用完的判定與跳過紀錄都實測過；`gpt-oss-120b-medium` 與 `claude-opus-5-5-high` 當時額度用完，還沒實測過能否交出審查結果。
- agy 1.5.9（2026-11-15）：檔案工具改名為 `read_file`／`write_file`／`edit_file`，舊版 guard 會把它們全部擋下（實作寫不進去、審查讀不到檔案），guard 已更新為新舊名稱都認得。用真的 agy 實測過：審查者與實作者的 guard（`gemini-4-hydrogen-high`、`gemini-3.8-flash-high`）、rgs-facet 以 `gemini-4-hydrogen-high` 與 `-xhigh` 取得有效 verdict、`rgs.py` 的 prepare → implement → check（`gemini-4-hydrogen-high` 實作）。修正輪、`land`／`ship`、合併閘門審查、batch 與 digest 還沒在 1.5.9 重跑。
- agy 1.5.13 與 Gemini 4 Neon（2026-11-21）：檔案工具名稱沒有再變。用真的 agy 實測過：審查者與實作者的 guard（`gemini-4-neon-high`）、rgs-facet 以 `gemini-4-neon-high` 與 `gemini-4-hydrogen-xhigh` 取得有效 verdict（`evidence_found` 全部對得上）。1.5.13 的模型有時把多個 shell 指令串成一條，會被 guard 擋下，模型會改用單一的唯讀指令。`rgs.py` 的完整流程、合併閘門審查、batch 與 digest 還沒在 1.5.13 重跑；Neon 當實作者只跑過最小呼叫。
- agy 1.5.28（2026-12-10）：拿掉了 3.8 Flash、Argon、GPT-OSS，預設模型改為 Gemini 4 Hydrogen 與 Neon；hook 執行失敗時 agy 會放行，rgs 會判為 `guard_failed`。用真的 agy 實測過：審查者與實作者的 guard（`doctor.py --probe`）、`rgs.py` 的 prepare → implement → check → fix、autofix、合併閘門審查（Neon High、Hydrogen High）、batch（Hydrogen Low）、digest（Hydrogen High）、已下架模型自動換下一個；故意弄壞 hook 時，呼叫前的自我測試會擋下，跳過自我測試時呼叫後的檢查仍判為 `guard_failed`。`land`／`ship` 與 rgs-facet 的 `claude-opus-5-5-high` 還沒在 1.5.28 實跑。
- agy 1.5.30（2026-12-12，背景自動升版）：工具名稱沒有變，hook 執行失敗時仍會放行。用真的 agy 在拋棄式 repo 跑完四個入口：`/rgs-main`（prepare → implement → autofix → check → `land` 推到 main）、`/rgs-pr`（implement → check 的影響面索引 → 合併閘門審查 → `ship` 推送分支）、`/rgs-facet` 的三個角度、batch 與 digest；另外驗證了 guard 探測、guard 沒有執行（呼叫前與呼叫後兩種）、diff 含機密時 `land` 拒絕、刪掉 assert 時的竄改偵測，以及 `status --metrics` 遙測。在 GitHub 上開 PR、retarget 還沒在 1.5.30 重跑。
- agy 1.6.1 與 Gemini Helium（2026-12-20，背景自動升版）：工具名稱沒有變；hook 無法執行、或輸出沒有 `decision` 時 agy 會放行，rgs 在呼叫前與呼叫後都會判為 `guard_failed`；`read_file` 的輸出不再附行號，審查規則改為要求用 `git grep -n` 等指令查行號。用真的 agy 在拋棄式 repo 實測過：guard 探測、合併閘門審查的四個子代理、`/rgs-main`（prepare → implement → check → 合併閘門審查 → `land` 推到 main）、batch、digest、`/rgs-facet`。預設模型加入 Gemini Helium：實作、digest、batch 排第一，合併閘門與 rgs-facet 排在 Neon 之後。在同一組素材上，Helium 與原本的模型都拿到滿分（隱藏測試、log 裡的錯誤、分類答案、埋入的審查缺陷全部正確，沒有誤報），耗時相近或較短；樣本很小，只能說明沒有比較差。修正輪（`rgs.py fix`）在開發本 repo 時跑過一次。autofix、`ship`、在 GitHub 上開 PR 與 retarget 還沒在 1.6.1 重跑。
- agy 升級後，行為可能改變（工具名稱、hook 格式、輸出欄位）。已驗證的行為記錄在 [`references/agy-cli.md`](../../skills/rgs-core/references/agy-cli.md)，升級後建議先跑 `doctor.py --probe` 再使用（會花少量額度，用真的 agy 確認 guard 認得新版的工具名稱）。
- macOS／Linux 尚未驗證。
- Gemini 的審查意見只是參考，最後都由 Claude 逐條裁決；最終要不要合併，由你決定。
