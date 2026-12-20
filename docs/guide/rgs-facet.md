**繁體中文** | [English](rgs-facet.en.md) · [回到 README](../../README.md)

# 教學三：用 /rgs-facet 審查計畫

適合在動手實作前，希望由另一家模型（優先 Gemini）對實作計畫進行嚴格檢驗時使用。

> [!IMPORTANT]
> **送審同意與資料隱私**：執行審查會把計畫全文透過 Antigravity CLI 送到 Google 的 Antigravity 服務，由替補清單中的模型（Gemini 或 Claude）審查。當你明確輸入 `/rgs-facet` 或明確要求跨模型審查時，視為同意送審；若是 Claude 依 description 自行判斷載入，在第一次送審前會用一句話向你確認：「將把計畫全文經由 agy 送到 Google 的 Antigravity 審查，可以嗎？」。

**1. 啟動與起草**

```
/rgs-facet <要規劃的任務>
```

Claude 會依序：
1. 進入 Plan 模式（若尚未進入）。
2. 進行環境快速檢查：`python -I <core>/scripts/doctor.py --flow facet --models <REVIEWER_MODELS> --quick`。
3. 閱讀程式碼與文件（偵察），釐清不明確之處（用 AskUserQuestion 一次問完）。
4. 在 Plan 模式計畫檔中起草計畫 v1（包含目標、步驟、驗收條件、proof 指令、風險與假設清單）。末尾加上 `<!-- facet:appendix -->` 標記（送審時會被自動截除，附錄不會送給審查者）。

**2. 審查迴圈**

每輪依序針對三個視角（lens）分別送審，一次一個角度，不平行進行：
- `logic`：檢查邏輯矛盾、相依順序與可行性
- `gaps`：檢查缺少的情境、遺漏的邊界條件與未定義的錯誤處理
- `verifiability`：檢查步驟是否具備可驗證性與對應的 proof 指令

每個角度單次耗時約 1–2 分鐘，較長的計畫會更久（2026-12-20 在 agy 1.6.1 以約 1,400 字元的計畫實測：第一順位 `gemini-4-neon-high` 67–106 秒、第二順位 `gemini-helium-xhigh` 61–80 秒、第三順位 `gemini-4-hydrogen-xhigh` 79–119 秒）；第四順位 `claude-opus-5-5-high` 的耗時還沒實測，送審在背景執行。第二輪起會帶入上一輪該角度的處置 JSON，讓審查者確認先前提出的問題是否已被修復。

**3. 裁決與修訂**

每一輪三個角度完成後，Claude 會逐條仲裁審查者的 finding：
- **採納**：有確切理由且具體可行的建議，納入並修訂計畫。
- **駁回**：無依據、引用不存在內容、或與你的明確要求相牴觸者，直接駁回並說明理由。
- **重大決策**：會改變計畫方向的重大抉擇，停下來詢問你。

若有採納任何 finding，Claude 修訂計畫並進入下一輪（最多 3 輪）。若本輪三個角度皆 `APPROVED`，或仲裁後未採納任何 finding（仲裁收斂），則完成審查。

**4. 交付**

審查完成後，Claude 在 `<!-- facet:appendix -->` 標記之前寫入「審查摘要」、在標記之後的附錄寫入「逐輪審查結果」與「逐輪處置表」，最後呼叫一次 `ExitPlanMode` 呈現附審查摘要的完整計畫。

**參數設定**

參數位於 `skills/rgs-facet/SKILL.md` 開頭（`REVIEWER_MODELS`、`MAX_ROUNDS`、`AGY_TIMEOUT` 等）。`REVIEWER_MODELS` 是依序替補的模型清單，預設為：

| 順序 | 模型 ID | 說明 |
| :-- | :-- | :-- |
| 1 | `gemini-4-neon-high` | Gemini 4 Neon（High），agy 1.5.12 起提供 |
| 2 | `gemini-helium-xhigh` | Gemini Helium（XHigh），在 agy 1.6.1 確認可用；和 Neon、Hydrogen 共用「Gemini Models」額度，Neon 額度用完時它們通常也用完 |
| 3 | `gemini-4-hydrogen-xhigh` | Gemini 4 Hydrogen（XHigh），agy 1.5.9 起提供；額度同上 |
| 4 | `claude-opus-5-5-high` | agy 內建的 Claude Opus 5.5（High）；和起草計畫的 Claude 同一家，**不算跨模型審查**，摘要會標明 |

更換模型或順序只需修改那一行；每個 ID 都必須以 `gemini-` 或 `claude-` 開頭（腳本也接受 `gpt-oss-`，但 agy 1.5.28 已經沒有 GPT-OSS），並出現在 `agy models` 的清單中。agy 1.5.28 拿掉了 `gemini-3.8-flash-*`、`gemini-4-argon-*`、`gpt-oss-120b-medium`；清單裡的模型不存在時會自動換下一個（`model_unavailable`）。升級或更換模型後，建議先執行：

```bash
python -I <core>/scripts/doctor.py --flow facet --models <REVIEWER_MODELS>
```

**異常與重試**

- 審查結果的 `status` 不是 `ok` 就不算核准。
- **自動換模型**：某個模型逾時（`timeout`，`AGY_TIMEOUT` 預設 900 秒，每個模型各自計算）、agy 錯誤（`agy_error`，含額度用完、伺服器塞車、串流中斷）、無結構化輸出（`empty_output`）、解析或驗證錯誤（`parse_error`、`schema_error`）時，`facet_review.py` 自動改用清單中的下一個模型，不會停下三個角度的審查。審查摘要會寫出每個角度實際用的模型與換模型的原因。
- 額度用完、模型不存在或逾時的模型，同一個 session 接下來 2 小時的送審會先跳過，不必每次重新等它失敗；逾時加倍重跑時，先前逾時的模型會再試一次。
- 清單中**每個模型都失敗**才停止迴圈，不再自動重試。若其中有逾時，Claude 會停下來問你：要把逾時加倍、重跑這個角度一次，不經跨模型審查直接交付，還是中止。
- 若偵測到改檔（`workspace_modified`），**絕不重試、不換模型**，立即停止並告訴你哪些檔案被變動。
- 計畫疑含機密（`secret_suspected`）或 prompt 超過 30,000 字元（`plan_too_long`）時不送審，由你精簡或排除後重試。
- 迴圈停止時，Claude 會詢問你要「不經跨模型審查直接交付（摘要標示未審查）」或「中止」。

**原始紀錄位置**

每次送審的原始紀錄（`prompt.md`、agy 原始輸出、`meta.json`、`guard.log`）存於系統暫存目錄：
`<temp>/rgs-facet/<session>/r<輪次>-<角度>/`
審查摘要中會附上具體路徑供查閱。

**Plan 模式的權限**

`allowed-tools` 只預先核准呼叫 skill 的那一回合。送審在背景執行，每次完成通知都會開始新的回合，所以第二次起的送審可能每次都要確認（2026-10-25 改成背景執行後尚未實測）。把下列規則加進專案或全域 `.claude/settings.json` 的 `permissions.allow` 清單，就能自動放行：

```json
"Bash(python -I C:/Users/<使用者>/.claude/skills/rgs-facet/scripts/facet_review.py:*)"
```

（`${CLAUDE_SKILL_DIR}` 實測展開成這種正斜線路徑，請將 `<使用者>` 換成你的使用者名稱；macOS／Linux 換成對應的家目錄路徑。路徑含空白時要加引號。規則必須和 Claude 實際執行的指令寫法一字不差，若仍跳出確認，請依確認視窗中顯示的指令調整規則。）

**自動觸發與預算調整**

當專案或全域安裝的 skill 較多時，若 description 超出 Claude Code 的 skill 清單預算被拿掉，可能不會由自然語言自動觸發；但直接輸入 `/rgs-facet` 永遠可用。若希望確保自動觸發，可在 `.claude/settings.json` 中設定 `skillOverrides` 或調高 `skillListingBudgetFraction`（參見官方 [Skills 文件](https://code.claude.com/docs/en/skills)）。
