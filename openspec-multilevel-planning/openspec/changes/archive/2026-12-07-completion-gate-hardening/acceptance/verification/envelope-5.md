# 审核包络 r5（completion-gate-hardening 末微复审，冻结于派发前；承接 envelope-4，f 收窄为 round-4 的三条 closure frontier）

- changed: 三处 closure 账目按判据修正——01.1 的 entry_symbol 改 `command_of`、e2e 换为直调该符号的解析用例；03.1 的 entry_symbol 改 `main`（e2e 经 verify.main 调用）；04.1 的 entry_file 改指生产文件 `scripts/runner.py#run_claim`（e2e 用例体直调该符号）；D4 导入清单补 leaf.py→runner 的落实说明。
- invariants:
  - a 五条症状各有原话与探针读数、各有落点叶，四叶已勾（round-4 已证）
  - b 契约修改面完整、claims 十条 green 且有变异击杀（round-4 已证）
  - c 依赖与写面无越界；D4 导入清单与 grep 一致（含本轮补记）
  - d 四域逐叶锚与 closure 均 exit 0；非测试分类两门同认且分类冲突必拒
  - e 无削弱（h5、回放对照、四条规则、checkcov 全绿）
  - f round-4 的三条 closure frontier 闭环，四域 closure 全绿
- exclusions: 种子/第三方变异；主仓变更
- probe-budget: 命令总数至多 8 条
- stop: 六条不变量均有带 exit 的凭据；frontier 空；round-5 的 envelope 指针带 sha256 内容绑定
