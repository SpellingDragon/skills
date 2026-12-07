# 审核包络 r3（wave-guidance 末微复审，冻结于派发前；承接 envelope-2，f 收窄为 round-2 的三条 closure frontier）

- changed: 三域 closure 账目按判据修正——01.1 入口改 `scripts/wave.py#main`、e2e 换为直调 `wave.main()` 的调度入口用例；02.1 e2e 换为直调 `leaf.cmd_done()` 的完成入口用例；03.1（文档叶）入口改指其描述的命令入口 `scripts/wave.py#main`、e2e 同调度入口用例（文档本身仍由 03.1 叶命令的接线测试钉住）。两个直调入口用例为 Ω 集成修复（复用各域测试文件的既有夹具）。
- invariants:
  - a 三症状各有原话/探针与落点叶，三叶已勾（round-2 已证）
  - b 契约场景与实现一致；[C24]–[C26] green 且有变异击杀（round-2 已证）
  - c 依赖与写面无越界；延迟导入成立（round-2 已证）
  - d 三域逐叶锚与 closure 均 exit 0（本轮闭锋面）
  - e 无削弱（W1–W4、两条观察负例、checkcov 128 条；round-2 已证）
  - f round-2 的三条 closure frontier 闭环；F2 自测与全量全绿
- exclusions: 主仓变更；重型构建
- probe-budget: 命令总数至多 8 条
- stop: 六条不变量均有带 exit 的凭据；frontier 空；round-3 的 envelope 指针带 sha256 内容绑定
