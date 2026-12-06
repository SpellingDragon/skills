<!-- 只编排：本文件只列波次与域，叶在域内；启动门：S5 通过且直译锚红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0[W0 Ω 切片：直译锚红，S1 转绿] --> W1[W1 01.1 ∥ 01.2 ∥ 01.5 ∥ 01.6]
  W1 --> W2[W2 01.4]
  W2 --> W3[W3 F1–F4]
```

- [x] 01 域 changes/01-gates/ 六叶：门禁见证 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-witness-transplant
- [x] F1 基线外零改动：写面仅 openspec、scripts、tests 与三份技能文档 —— 验证：test -z "$(git diff --name-only c371c66 -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md' ':!review-checklist.md' ':!references')"
- [x] F2 全量门禁：自测与 tests 全绿 —— 验证：bash scripts/validate.sh selftest
- [x] F3 DoD 逐条：claims f、closure、verify f 通过 —— 验证：bash scripts/validate.sh verify openspec/changes/gate-witness-transplant f
- [x] F4 导览与归档：run-id 逐字符核对后归档 —— 验证：bash scripts/validate.sh review openspec/changes/gate-witness-transplant
