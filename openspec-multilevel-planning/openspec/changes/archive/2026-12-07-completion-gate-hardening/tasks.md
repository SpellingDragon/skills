<!-- 只编排：本文件只列波次与域，叶在域内；启动门：S5 通过且直译锚红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0[W0 Ω 切片：六条直译锚红，口径定稿] --> W1[W1 01.1 ∥ 02.1 两叶并行]
  W1 --> W2[W2 03.1 包络哈希]
  W2 --> W3[W3 04.1 正例回放集]
  W3 --> W4[W4 F1–F4 收尾]
```

- [x] 01 域 changes/01-leaf-gate/ 一叶：完成门复用运行器与非测试显式分类 —— 验证：bash scripts/validate.sh leaf status openspec/changes/completion-gate-hardening
- [x] 02 域 changes/02-runner-compat/ 一叶：工具链前缀与多模块声明 —— 验证：bash scripts/validate.sh leaf status openspec/changes/completion-gate-hardening
- [x] 03 域 changes/03-verify-envelope/ 一叶：包络内容哈希 —— 验证：bash scripts/validate.sh leaf status openspec/changes/completion-gate-hardening
- [x] 04 域 changes/04-replay-suite/ 一叶：正例回放集 —— 验证：bash scripts/validate.sh leaf status openspec/changes/completion-gate-hardening
- [x] F1 基线外零改动：写面仅 openspec、scripts、tests —— 验证：test -z "$(git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md')"
- [x] F2 全量门禁：自测与 tests 全绿 —— 验证：bash scripts/validate.sh selftest
- [x] F3 DoD 逐条：claims f、closure、verify f 通过 —— 验证：bash scripts/validate.sh verify openspec/changes/completion-gate-hardening f
- [x] F4 导览与归档：run-id 逐字符核对后归档 —— 验证：bash scripts/validate.sh review openspec/changes/completion-gate-hardening
