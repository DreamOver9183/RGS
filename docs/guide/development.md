**繁體中文** | [English](development.en.md) · [回到 README](../../README.md)

# repo 結構與開發

```
skills/
  rgs-main/SKILL.md      /rgs-main 的流程
  rgs-pr/SKILL.md        /rgs-pr 的流程與子指令
  rgs-facet/             /rgs-facet 跨模型計畫審查
    SKILL.md             /rgs-facet 的流程與審查迴圈
    references/          審查 prompt、審查摘要與附錄格式規範、verdict schema
    scripts/             facet_review.py、prompt.py、verdict.py、guard_agy.py
    tests/               單元測試（fake_agy.py 代替 agy）
  rgs-core/              共用核心（沒有 SKILL.md，不會變成指令）
    roles.md             角色與硬性規則
    references/          品質閘門與審查標準、agy 已驗證行為、sub-agent brief、委派、疑難排解、腳本參考
    templates/           規格、需求、設計、修正指示、審查備註、PR、release notes、知識庫骨架、實作者與審查者規則、profile 範例、prompts
    scripts/             rgs.py、rgs_common.py、review.py、guard.py、doctor.py、batch.py、digest.py、scope_check.py、
                         secret_scan.py、tamper_check.py、autofix_notes.py、impact_index.py、metrics.py
    tests/               單元與整合測試（fake_agy.py 代替 agy，fake_gh.py 代替 gh）
docs/origins/            整理流程時參考的原始素材（本機路徑已去除）
  facet/                 rgs-facet 預檢實測紀錄與分析
install.ps1
```

執行測試：

```bash
python -m unittest discover -s skills/rgs-core/tests
python -m unittest discover -s skills/rgs-facet/tests
```

測試不會呼叫真的 agy 或 GitHub，也不會消耗額度。整合測試會建立暫存 repo 與 bare remote，完整跑過：

- prepare → implement → fix → check → land
- ship、開 PR、堆疊 PR、審查留言、retarget

想調整流程時：
- 規則與標準改 `skills/rgs-core/` 下的文件
- 給 Gemini 的指示改 `templates/` 與 `templates/prompts/`；單一專案也可以把同名檔案放在 `<專案>/.rgs/templates/` 覆蓋
- 改完腳本後重跑測試
