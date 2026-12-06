<!-- 只编排：本文件只列波次与域，叶在域内；启动门：S5 通过且直译锚红在档；波次=汇报分组，解锁=依赖入 main -->

```mermaid
graph TD
  W0[W0 Ω 切片：八条直译锚红，口径定稿] --> W1[W1 01.1 ∥ 03.1 ∥ 04.1 三叶并行]
  W1 --> W2[W2 02.1]
  W2 --> W2b[W2b 03.2 管道与分号]
  W2 --> W2c[W2c 02.2 消费者锚跨根解析]
  W2b --> W3[W3 06.1 补锚脚本]
  W3 --> W5[W5 05.1 → 05.2 → 05.3 串行]
  W5 --> W5b[W5b 03.3 文档串事件解析]
  W5b --> W6[W6 F1–F4]
```

- [x] 01 域 changes/01-verify-parsing/ 一叶：报告切块与包络指针解析消误伤 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] 02 域 changes/02-anchor-rules/ 两叶：一级引用行与空转命令两条规则、消费者锚跨根解析 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] 03 域 changes/03-runner-identity/ 三叶：运行器身份、管道支持与文档串事件解析 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] 04 域 changes/04-ledger-freshness/ 一叶：凭据行树哈希与复跑 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] 05 域 changes/05-verdict-registry/ 三叶：显式规则号与全量登记 —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] 06 域 changes/06-backfill-anchors/ 一叶：存量补锚脚本（纯技能侧） —— 验证：bash scripts/validate.sh leaf status openspec/changes/gate-hardening
- [x] F1 基线外零改动：写面仅 openspec、scripts、tests 与 SKILL.md、apply-orchestration.md，另含主仓在飞变更的叶行 —— 验证：test -z "$(git diff --name-only a11f837 -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md')"
- [x] F2 全量门禁：自测与 tests 全绿 —— 验证：bash scripts/validate.sh selftest
- [x] F3 DoD 逐条：claims f、closure、verify f 通过 —— 验证：bash scripts/validate.sh verify openspec/changes/gate-hardening f
- [x] F4 导览与归档：run-id 逐字符核对后归档 —— 验证：bash scripts/validate.sh review openspec/changes/gate-hardening
