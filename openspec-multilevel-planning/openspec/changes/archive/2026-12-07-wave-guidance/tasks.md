<!-- 只编排：本文件只列波次与域，叶在域内；启动门：S5 通过且直译锚红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0[W0 Ω 切片：四条直译锚红，口径定稿] --> W1[W1 01.1 wave 核心]
  W1 --> W2[W2 02.1 完成路径接入]
  W2 --> W3[W3 03.1 文档接线]
  W3 --> W4[W4 F1–F4 收尾]
```

- [x] 01 域 changes/01-wave-core/ 一叶：就绪集与理论并发度计算 —— 验证：bash scripts/validate.sh leaf status openspec/changes/wave-guidance
- [x] 02 域 changes/02-hooks/ 一叶：完成路径的并发提示 —— 验证：bash scripts/validate.sh leaf status openspec/changes/wave-guidance
- [x] 03 域 changes/03-docs/ 一叶：文档接线与接线测试 —— 验证：bash scripts/validate.sh leaf status openspec/changes/wave-guidance
- [x] F1 基线外零改动：写面仅 openspec、scripts、tests 与 SKILL.md、apply-orchestration.md —— 验证：test -z "$(git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md')"
- [x] F2 全量门禁：自测与 tests 全绿 —— 验证：bash scripts/validate.sh selftest
- [x] F3 DoD 逐条：claims f、closure、verify f 通过 —— 验证：bash scripts/validate.sh verify openspec/changes/wave-guidance f
- [x] F4 导览与归档：run-id 逐字符核对后归档 —— 验证：bash scripts/validate.sh review openspec/changes/wave-guidance
