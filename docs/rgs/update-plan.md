# RGS 更新計畫（Claude 版）

> 狀態：草案，待使用者核准（G0）。核准後依 /rgs-pr 拆成 `requirements.md`、`design.md` 與各里程碑 spec。
> 對照：與 Gemini 討論的「架構優化與工作量擴充藍圖」。本文只採用已在本 repo 程式碼或 agy 實測中核對過的前提。

## 1. 目標與不變的原則

**目標**：讓 Gemini 多承擔機械性的來回（把測試輸出搬成修正指示、在 repo 裡找改動的影響面），Claude 的回合集中在寫 spec、審 diff 與裁決。

**不變的原則**（這次更新都不能違反）：

- Gemini 寫產品程式碼（含測試），Claude 寫 spec、審 diff；Claude 不寫產品程式碼。
- 一個 worktree 同一時間只有一個 Gemini 在寫（硬性規則 2、D-19）。
- guard 預設拒絕；不認得的工具一律拒絕，包括 `swarm`、`run_workflow`。agy 1.5.25 起 hook 跑不起來時會放行（見 2.1），所以每次呼叫都要確認 guard 真的有執行（M8）。
- 不做無聲降級：模型失敗或額度用完要標示 ⚠️，並問使用者。
- PR 由使用者手動合併；push 到 main 前由使用者確認。

**怎麼判斷有沒有效**：腳本量不到 Claude 端的 token，改用代理指標：每個任務的修正輪數中 Claude 手寫的比例、自動修正一次通過的比例、熔斷次數（見 M12）。

## 2. 現況（2026-12-10 核對）

- 本機 agy 已自動升到 **1.5.28**（核對開始時是 1.5.27，實測途中又升了一版）。兩版的 `agy models` 相同，清單裡**已經沒有** `gemini-3.8-flash-*`、`gemini-4-argon-*`、`gpt-oss-120b-medium`；新出現 `gemini-4-carbon-{low,medium,high}`、`gemini-pro-orchestrator`（Carbon）、`gemini-pro-orchestrator-argon`。
- 受影響的地方：
  - `rgs_common.DEFAULT_PROFILE` 的實作、合併閘門審查、digest 預設模型是 `gemini-3.8-flash-high`，batch 是 `gemini-3.8-flash-low`。沒在 profile 另外指定模型的專案（包括本 repo），rgs-main 與 rgs-pr 照理一開始就會失敗（依 1.5.2 實測：不存在的 ID 約 3 秒報錯結束；這次沒有實際跑一次確認）。
  - `call_with_fallback` 只在 `quota` 時換下一個模型；模型 ID 不存在會判成 `error`，不會替補。
  - rgs-facet 的 `REVIEWER_MODELS` 有 3 個失效（Argon、3.8 Flash、GPT-OSS），剩 Neon High、Hydrogen XHigh、Claude Opus 有效。
  - `doctor.py` 會比對 `agy models`，但只發出 `warn`。
- 工具實測結果見 2.1。
- 合併閘門審查（`review.py`）已經是「新對話＋獨立 detached worktree＋唯讀 guard＋整個 repo 可讀」，分 security、correctness、architecture、spec-tests-docs 四個面向，各由一個子代理審查。
- rgs-facet 只審**計畫**（sealed：審查者沒有任何工具），不審 diff。

### 2.1 工具實測（2026-12-10）

在拋棄式 repo 用真的 agy，透過 `rgs_common.call_agy` 與 `install_guard`（或直接用 `rgs.py`、`facet_review.py`）執行，和 rgs 實際的呼叫方式相同。沒有特別註明時，模型是 `gemini-4-neon-high`。

| 實測 | 結果 |
| :-- | :-- |
| 實作者（1.5.28，`gemini-4-hydrogen-high`） | 結果和 Neon High 相同：清單內的檔案改成功（也用了 `Edits` 陣列），清單外的寫入與 `python -c` 被擋。32 秒 |
| 審查者（1.5.27、1.5.28 各一次） | 工具名稱與參數和 1.5.13 相同（`run_command`、`read_file`、`write_file`）。列目錄與讀檔放行；`write_file`、含 `$` 或 `;` 的串接指令被擋；工作區沒有變動。每次 50–72 秒 |
| 實作者（1.5.28） | 清單內的 `calc.py` 用 `read_file` 加 `edit_file` 改成功；清單外的 `write_file`、`edit_file` 與 `python -c` 被擋。57 秒。**`edit_file` 多了一次改多處的形式**：參數是 `Path` 加 `Edits` 陣列（1.5.22 changelog），`Path` 仍在最外層，guard 判定正確 |
| rgs-facet sealed 審查（1.5.28，logic 角度） | `status: ok`，66 秒，輸出約 9,000 token。guard 只放行 `finish`，repo 沒有變動。1 條 finding，`evidence_found: true`，抓到「`calc.py` 與 `__main__.py` 放在同一層時 `python -m calc` 不會執行 `__main__.py`」 |
| **hook 執行失敗（1.5.28）** | 把 hook 指令改成不存在的腳本（Python exit 2，沒有輸出）。agy log 記下 `pre-tool hook "jsonhook__rgs-guard_PreToolUse_0_0" failed`，**但 `write_file` 照樣執行，檔案被建立**，agy 回 `SUCCESS`。這和 1.5.25 changelog 一致：hook 執行出錯（找不到執行檔、逾時、輸出不是合法 JSON、不認得的 decision）一律放行，只有 exit 0 並輸出 `{"decision": "deny"}` 才會擋 |

| rgs-facet：Carbon High 對照 Neon High（同一份計畫、同一個角度） | Carbon High：161 秒，輸出 16,508 token，1 條 finding。Neon High：86 秒，輸出 11,051 token，3 條 finding（含同一個 high）。兩者 `evidence_found` 都是 `true`，guard 只有 `finish` |
| 額度池（`agy usage --json`） | agy 直接列出成員：**「Gemini Models」= Neon、Carbon、Hydrogen 與三種 Orchestrator**；「Claude and GPT models」= Claude Opus 5.5、Sonnet 5.5。Argon 那一池已經不存在。JSON 的 `remaining_fraction` 有小數，但 5 小時額度是滾動視窗（舊用量會陸續過期），週額度的讀數也會來回跳動，單次呼叫的差值只能粗估 |
| **里程碑大小的實作對照**（1.5.28，`rgs.py prepare` → `implement` → `check`） | 同一份 semver 規格（8 個新檔：版本解析與比較、範圍比對、CLI、三個測試檔），另外用 155 項不給模型看的驗收檢查評分。**兩個模型第一次就全部通過**，沒有修正輪。Hydrogen High：153 秒，input 52K、cache 129K、output 35K，寫了 26 個測試，約 740 行；5 小時額度約 1–1.5%。Neon High：323 秒，input 68K、cache 244K、output 37K，寫了 32 個測試，約 860 行；5 小時額度約 2.6%。只有一題，而且規格寫得很細，這題分不出能力差異 |
| 修正輪（1.5.28，Hydrogen High，續寫對話） | `rgs.py fix` 續寫同一個對話（`fresh_conversation: false`），3 處小修改都做對，測試與驗收仍全部通過，guard 無拒絕。實際耗時 23 秒，但 agy 回報的 `duration_seconds` 是 573：**續寫的對話裡，`duration_seconds` 是從對話建立起算的總時間**，和 usage 一樣是累計值 |
| 新工具 `update_steps` | Hydrogen High 實作時呼叫了一次，被 guard 拒絕（不認得的工具）。依 1.5.16 changelog，它只更新狀態列的步驟清單，不讀寫檔案；被拒絕不影響結果 |

guard 自己的例外已經會輸出 deny；會放行的是 guard 根本沒跑起來的情況，例如直譯器路徑錯、`cmd /c` 的引號問題（CLAUDE.md 記過一次）、20 秒逾時。rgs-facet 的 sealed 審查靠呼叫前後的快照比對抓得到寫入，抓不到讀檔或執行指令；實作者靠 `scope_check` 抓得到清單外的寫入，也抓不到讀檔或執行指令。

changelog 1.5.14–1.5.28 中其他和 rgs 有關的變更（沒有實測）：

- 1.5.16：`-r`、`--resume` 成為 `--conversation` 的別名；`check_agy_args` 的審查者禁止清單沒有這兩個。
- 1.5.20：無頭模式傳入不存在的 `--conversation` 時改為非零結束（以前是 exit 0，並默默開一個新對話）。
- 1.5.22：新增 `agy usage` 子指令（可輸出 JSON），可以取代 `agy -p "/usage"`。
- 1.5.24：`-p` 不再在背景自動續跑之前中斷的對話。
- 1.5.25：5 小時額度用完的訊息是 `5-hour usage limit reached`；`QUOTA_MARKERS` 比對不到 `usage limit`，可能判成 `error` 而不換替補模型。
- 1.5.27：hook 回 `deny` 時，「沒有靜態權限資源」的工具以前會被默默放行，現在無頭模式一律拒絕；哪些工具屬於這一類，changelog 沒寫。
- 1.5.28：`NON_RETRYABLE_QUOTA_EXCEEDED` 改為立即失敗；續寫的對話如果原模型已下架，會改用可用的預設模型（rgs 一律傳 `--model`，不受影響）。

## 3. 與 Gemini 版的取捨

| Gemini 版提案 | 決定 | 原因 |
| :-- | :-- | :-- |
| 17 個鍵的模型路由表 | **縮小採納（M9）** | 沿用現有的 `agy.<角色>.models`，只換掉失效的預設值 |
| 實作→驗證→自動修正的內迴圈＋錯誤指紋熔斷 | **採納（M10）** | 現在是 Claude 把測試錯誤貼進修正指示（rgs-main 步驟 5），這段可以完全機械化 |
| 防測試竄改守衛 | **採納（M10）** | 有了自動修正就必須有；沒有 Claude 看過的修正輪，最容易用改測試的方式「通過」 |
| 新入口 `rgs-audit`（全目錄唯讀審查） | **改成強化 `review.py`（M11）** | `review.py` 已經能讀整個 repo；缺的是一份確定性的「改動符號 → 呼叫點」索引 |
| verdict 加 `needs_repo_audit`、`audit_focus_hints` | 不採納 | 前提錯誤：rgs-facet 審的是計畫。改用 M11 的影響面索引，決定要不要跑 `--gate` |
| 委派遙測 `.rgs/metrics.jsonl` | **採納（M12）** | 用來判斷 M10、M11 有沒有效、預設模型選得對不對 |
| 新入口 `rgs-swarm`（包裝 `/swarm`） | 不採納 | `call_agy` 一律帶 `--disable-slash-commands`，guard 拒絕 `swarm`，硬性規則 2 也不允許；swarm 的 worker 會不會經過 PreToolUse hook 沒驗證過；大量資料 `batch.py` 用多個 process 平行跑，實測已經比子代理快 |
| `recon`、`draft-spec` 交給 Neon XHigh | 不採納 | spec 是 Claude 最主要的產出；偵察用現有的 `digest` |
| `test-gen` 模式 | 不採納 | 測試本來就由 Gemini 依 spec 寫 |
| `pr-draft`、`docs-sync` | 暫緩 | Claude 已經審過 diff，PR 內文很短，省的是打字而不是閱讀；M12 有數據後再評估 |
| 配額水位三段節流、XHigh 預算鎖、快取前綴位元組檢核 | 不採納 | 沒有量測依據；agy 自己的系統提示約 1.2 萬 tokens，本身就是前綴，rgs 能爭取的快取收益有限 |
| `.claudeignore`／`.geminiignore`、封存 `docs/origins/` | 不採納 | `.claudeignore` 不是 Claude Code 的機制；agy 認不認 `.geminiignore` 沒驗證；`docs/origins/facet/` 被 rgs-facet 的程式與 references 當成設計依據引用；`install.ps1` 只連 `skills/`，不會安裝它 |
| 精簡 SKILL.md、CLAUDE.md | 放進待辦 | references 本來就是需要時才讀；rgs-facet 的 SKILL.md（12 KB）最大，但內容有 `test_skill_md.py` 把關，要改得一起改測試 |
| 拆分 `rgs_common.py` | 不採納（現在） | 30 KB 還沒失控；拆了會動到所有 import 與測試，沒有功能上的收益 |
| `install.sh` | 放進待辦 | D-3 決定安裝只支援 Windows |
| Orchestrator 當實作預設 | 不採納（現在） | `gemini-pro-orchestrator-neon` 在 rgs 沒有實測過；它會自己派子代理，和「一個 worktree 一個寫入者」的界線不清楚 |

## 4. 里程碑

編號接續 `design.md` 的 M1–M7（舊版草稿的 M0a、M0b、M1、M2、M3 依序是 M8–M12）。依 D-19 一次只跑一個 Gemini，M8 → M9 → M10 → M11 → M12 依序進行。每個里程碑：Claude 寫 spec → Gemini 實作 → Claude 審 diff → 合併閘門審查 → 使用者合併。

**啟動順序**：預設模型已經失效，開始 M8 之前，本 repo 的 `.rgs/profile.json` 要先手動指定 `agy.implementer.models` 與 `agy.reviewer.models`（`load_profile` 會 deep merge，只寫這兩個鍵就夠），否則用 rgs 實作 M8 本身就會失敗。

### M8：偵測 guard 沒有執行（P0，最先做）

hook 跑不起來時 agy 會放行，guard 的防護等於不存在，agy 還照樣回 `SUCCESS`（2.1）。下面三道檢查都是確定性的，不花額度：

1. **呼叫前自我測試**：`call_agy` 啟動 agy 之前，照 agy 的方式執行一次工作區的 hook 指令（Windows 用 `cmd /c`，工作目錄是 `.agents`），送一個「寫入工作區外檔案」的假工具呼叫，必須在時限內 exit 0 並回 `deny`。不符合就不呼叫 agy，回報新的 kind `guard_failed`。這道抓得到直譯器路徑錯、引號錯誤、policy 檔壞掉。
2. **呼叫後讀 agy log**：`--log-file` 裡出現 `pre-tool hook "jsonhook__rgs-guard` 而且帶有 `failed`，就判為 `guard_failed`。這道抓得到執行中才發生的失敗，例如逾時。
3. **呼叫後對照**：agy 對話紀錄（`transcript.jsonl`）裡的每一次工具呼叫，在 `rgs-guard.log` 都要有對應的一筆，少了就判為 `guard_failed`。這是最後一道：不管 hook 為什麼沒跑，只要有工具呼叫沒經過 guard 都抓得到。本次實測從 `~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript.jsonl` 取得了每次工具呼叫的名稱與參數，實作時再核對一次格式。

`guard_failed` 的處理：exit code 用 5（沒有可用的結果），摘要標示 ⚠️ 並說明原因。實作者的改動視為不可信，由 Claude 決定丟棄或逐行審查。rgs-facet 把它當成不能換模型的錯誤，和 `workspace_modified` 一樣立刻結束。

另外研究 agy 本身有沒有 fail-closed 的設定可以當第二層：changelog 說「組織要求的 hook」維持 fail-closed，`--settings` 也可以帶這個 session 的權限規則。研究結果只寫進 `agy-cli.md`，要採用時另開里程碑。

同一個里程碑順手處理：

- `check_agy_args`：審查者的禁止清單加上 `-r`、`--resume`；`--settings` 加進所有角色的禁止清單（rgs 沒有用它，而它能改權限設定）。
- `QUOTA_MARKERS` 加上 `usage limit` 與 `NON_RETRYABLE_QUOTA_EXCEEDED`（無頭模式的確切訊息要等真的遇到時核對）。
- guard 的測試補上 `edit_file` 的 `Edits` 形式。
- `fake_agy` 增加「hook 沒有執行」的情境：有工具呼叫，guard log 卻沒有紀錄。
- `update_steps` 加進 guard 的 `NEUTRAL_TOOLS`（只更新步驟清單，不讀寫檔案），並補測試。

**文件**：`agy-cli.md` 新增「1.5.27／1.5.28 補充」，內容是 2.1 的實測與 changelog 摘要。CLAUDE.md 的設計模式「guard 與 hook 一律 fail-closed」改寫為：guard 程式本身 fail-closed，但 agy 1.5.25 起 hook 執行失敗會放行，所以靠呼叫前的自我測試與呼叫後的對照；踩坑紀錄加一條。`scripts.md` 補上 `guard_failed`。

**驗收**：用 `fake_agy` 與壞掉的 hook 指令，三道檢查都能各自判出 `guard_failed`，正常的 guard 不會誤判；用真的 agy 重跑一次 2.1 的「hook 執行失敗」實測，rgs 回報 `guard_failed`，而不是 ok。

### M9：適配 agy 1.5.28 的模型清單（P0）

**實測**：選模型需要的實測已在 2026-12-10 完成（見 2.1）。換掉預設值之後，合併閘門審查（`review.py`，子代理平行審查）、digest、batch 還要用新的預設模型各跑一次，列在驗收裡。

**程式**（Gemini 實作）：

- `DEFAULT_PROFILE` 換成實測後選定的模型（建議見第 5 節）。
- `classify` 把 `is not recognized as a known model` 判成新的 kind `model_unavailable`；`call_with_fallback` 遇到 `quota` 或 `model_unavailable` 都換下一個模型。exit code 不變（全部失敗時仍是 3 或 5），JSON 摘要的 `models_tried` 會列出原因。
- rgs-facet 的 `REVIEWER_MODELS` 拿掉失效的 3 個，變成 `gemini-4-neon-high,gemini-4-hydrogen-xhigh,claude-opus-5-5-high`。Carbon 不放：和 Neon、Hydrogen 同一池，實測又比 Neon 慢、輸出多、finding 少。`summary-format.md` 的範例改成現有的模型。
- `doctor.py`：某個角色設定的模型**全部**不在 `agy models` 時改為 `fail`；版本提示加上 1.5.28；額度表改用 `agy usage`。
- `doctor.py --probe`（選用，會花少量額度）：把 2.1 的四個實測做成可以重跑的檢查，agy 升版後執行，取代每次手動實測。

**文件**：`agy-cli.md` 更新模型清單與額度池那一段；`design.md` 新增 D-25；CLAUDE.md 的踩坑紀錄裡和 3.8 Flash、Argon、GPT-OSS 有關的段落改寫或刪除；兩份 README 同步。

**驗收**：兩個測試資料夾全部通過；`doctor.py` 在本機 1.5.28 回報全部 ok；用新的預設值在拋棄式 repo 跑過一次 rgs-main 的 prepare → implement → check，以及合併閘門審查、digest、batch 各一次。

### M10：測試失敗自動修正＋防測試竄改（P1）

**新子指令** `rgs.py autofix --task <id> [--rounds N] [--level quick]`（放背景執行），每一輪：

1. 執行 `check`（範圍檢查＋`commands.quick`）。通過就結束，exit 0。
2. 有改到清單外的檔案 → 停下，exit 4（要 Claude 判斷是還原還是放寬清單）。格式問題（結尾換行、衝突標記）可以自動修。
3. 防測試竄改檢查有命中 → 停下，exit 6，`reason: test_tampering`。
4. 由失敗指令的輸出自動產生修正指示：指令、exit code，以及錯誤行（traceback、`FAIL`、`ERROR`）前後的段落；總長設上限（建議 6,000 字元），被截掉的部分要寫明。修正指示送出前先用 `secret_scan.scan_text` 檢查（rgs-facet 送審前也是這樣做），命中就停下，exit 7。
5. 錯誤指紋：把輸出正規化（拿掉絕對路徑、行號、耗時、記憶體位址、暫存目錄名稱），加上失敗的測試名稱，算出雜湊。和上一輪相同 → 停下，exit 6，`reason: same_failure`。
6. 呼叫現有的 `fix` 流程（續寫或開新對話的判斷照舊）。

**輪數**：自動修正的輪數和人工修正共用 `round` 計數，所以 `max_fix_rounds` 仍是總上限；自動修正另外有自己的上限 `agy.auto_fix_rounds`（建議預設 2）。

**防測試竄改**（新模組，`check` 與 `autofix` 都會用）：

- 測試檔的判定：profile 新增 `tests.globs`；預設值涵蓋常見的命名（`test_*.py`、`*_test.py`、`tests/**`、`*Test.kt`、`*Test.java`、`*.test.ts`、`*.spec.ts`、`*_test.go` 等）。
- 偵測三件事：刪除測試檔、assert 類的行淨減少、新增 skip 標記（`unittest.skip`、`pytest.mark.skip`／`xfail`、`@Ignore`、`@Disabled`、`it.skip`、`xit`、`t.Skip` 等）。
- 比對兩個基準：任務起點（`HEAD`），以及這一輪開始前的內容。後者才抓得到「這個任務裡新寫的測試又被改弱」。
- 一般的 `check` 只回報，放在 JSON 的 `test_changes` 欄位，不讓 `ok` 變成 false，由 Claude 審 diff 時判斷；`autofix` 有命中就停下。spec 明確允許刪改測試時，Claude 執行 `autofix` 時加上 `--allow-test-changes`。

**SKILL.md**：rgs-main 與 rgs-pr 在 implement 之後改跑 `autofix`。Claude 只在兩種情況介入：檢查通過後的 diff 審查，以及 `autofix` 停下時讀它的 JSON 摘要。Claude 審查中發現的語意問題，照舊由 Claude 寫修正指示。

**測試**：用 `fake_agy` 模擬「第一輪失敗、第二輪通過」「兩輪指紋相同」「修正時刪了 assert」「加了 skip」「輸出含有像金鑰的字串」「改到清單外的檔案」。

**文件**：`scripts.md`（新子指令與 exit code 的 `reason`）、`workflow.md`、兩份 README、CLAUDE.md。

### M11：合併閘門審查附上影響面索引（P1）

**新腳本** `impact_index.py`（純 Python 加 `git grep`，不呼叫 agy、不花額度）：

- 輸入 `--base <ref> --head <ref>`。從 diff 找出改動到的定義（`def`、`class`、`fun`、`function`、`func`、`interface`、`struct` 等），標成「刪除」「簽名變更」或「新增」。
- 用 `git grep -n -w` 找每個符號在 head 的使用處，列成 `路徑:行號: 片段`。
- 排除 profile 的 `secrets.deny_read`，以及新的 `review.exclude`（本 repo 設 `docs/origins/**`）。
- 設上限：最多 30 個符號、每個符號最多 20 處、全文最多 6 KB；被截掉的要寫明「另有 N 處未列出」。

**接入**：

- `review.py` 把結果放進 `.rgs-review/impact.md`。審查 prompt 要求 correctness 與 architecture 兩個面向先逐一檢查索引列出的呼叫點，結論附 `file:line`。
- `rgs.py check` 的摘要加上 `impact.external_callers`：被刪除或簽名變更、而且在改動檔以外還有呼叫點的符號數。rgs-main 的 SKILL.md 規則：大於 0 時建議跑 `--gate`。這取代 Gemini 版的 `needs_repo_audit`。

**測試**：用暫存 git repo 測改名、改簽名、刪除函式時有沒有列出呼叫點；`deny_read` 與 `review.exclude` 有沒有排除；上限與截斷說明。

### M12：委派遙測（P2）

- `.rgs/metrics.jsonl`（加進 `.rgs/.gitignore`）：每次呼叫 agy 與每次 `autofix` 結束時寫一行。內容是時間、流程、步驟、模型、kind、耗時、usage（input、output、thinking、cache_read）、輪次、`autofix` 結果與停下的原因。不寫 prompt 內容，也不寫路徑。耗時用 rgs 自己量的實際時間，usage 用和上一輪的差值：續寫的對話裡，agy 回報的 `duration_seconds` 與 usage 都是從對話建立起累計的（2.1）。
- `rgs.py status --metrics [--since 30d]`：彙整各模型的成功率、耗時中位數與 tokens；`autofix` 一次通過率與停下原因的分布；每個任務的人工修正輪數。
- 用途：判斷 M9 選的預設模型合不合適，以及 M10、M11 有沒有減少 Claude 手寫的修正輪；`pr-draft` 要不要做，也看這份數據。

## 5. 待使用者決定

| # | 問題 | 建議 |
| :-- | :-- | :-- |
| 1 | 實作的預設模型 | `gemini-4-hydrogen-high`。對照實測中兩者都一次通過，Hydrogen 的耗時約一半、額度約四到六成，diff 也比較小（Claude 審得比較快）。原本建議 Neon 的理由是「少一輪修正」，這題沒有出現。卡住時再升級：M10 的 `autofix` 因 `same_failure` 停下後，下一輪用 `--model gemini-4-neon-high`。只有一題的數據，M12 累積數據後再檢討 |
| 2 | 合併閘門審查、digest、batch 的預設模型 | 審查用 `gemini-4-neon-high`、digest 用 `gemini-4-hydrogen-high`、batch 用 `gemini-4-hydrogen-low`（三者在 M9 各跑一次確認） |
| 3 | Carbon 要不要放進 rgs-facet 的替補清單 | 不放：`agy usage` 確認它和 Neon、Hydrogen 同一池；同一份計畫的審查又比 Neon 慢（161 對 86 秒）、輸出多、finding 少 |
| 4 | `autofix` 要不要成為 rgs-main、rgs-pr 的預設步驟 | 先做成可選；M12 累積約 10 個任務的數據後再決定要不要改成預設 |
| 5 | 自動修正的輪數上限 | 2 |
| 6 | 里程碑大小的實作對照要不要做 | 已在 2026-12-10 完成（見 2.1） |
| 7 | guard 沒有執行的對策 | M8 的三道檢查都做（確定性、不花額度）；agy 自己的 fail-closed 設定先研究，不急著採用 |

## 6. 風險

| 風險 | 對策 |
| :-- | :-- |
| guard 沒有執行，卻被當成通過（agy 1.5.25 起 hook 失敗會放行） | M8 的呼叫前自我測試、呼叫後讀 log、呼叫後對照對話紀錄；任何一道判出 `guard_failed` 就不採用結果 |
| agy 又在背景升版，實測做到一半結果改變 | 每次實測記下 `agy --version`；版本變了就重跑工具實測（沿用 CLAUDE.md 的做法） |
| 自動修正把測試改弱 | M10 的防竄改檢查加上兩個基準；`autofix` 有命中就停 |
| 自動修正指示裡帶有機密（測試輸出可能印出環境變數） | 送出前跑 `secret_scan`，命中就停 |
| 錯誤指紋正規化得太鬆或太嚴，造成誤停或空轉 | 有 `auto_fix_rounds` 上限兜底；M12 記下停下的原因，再調整正規化規則 |
| 影響面索引在動態語言、反射呼叫的情況漏列 | 索引只是審查的起點，不是完整清單；prompt 寫明「索引外仍可能有呼叫點」 |
| 所有 Gemini 模型（Neon、Hydrogen、Carbon、Orchestrator）同一池，額度用完時實作完全停擺 | 實作只能用 Gemini，沒有替補；照硬性規則 6 標示 ⚠️，問使用者要等額度重置，還是由 Claude 接手。rgs-facet 最後可以退到 Claude Opus（另一池） |

## 7. 待辦（不排進這次的里程碑）

- rgs-facet 的 SKILL.md 瘦身（連同 `test_skill_md.py`）。
- `install.sh` 或跨平台安裝腳本（需要先推翻 D-3）。
- `pr-draft`／`release-notes` 初稿委派（看 M12 的數據）。
- 重新評估 `/swarm` 與 Orchestrator：必須先驗證 swarm worker 會經過 PreToolUse hook，並設計出不違反「一個 worktree 一個寫入者」的用法。
