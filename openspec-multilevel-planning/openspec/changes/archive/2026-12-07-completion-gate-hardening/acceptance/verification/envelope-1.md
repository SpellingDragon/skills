# 审核包络 r1（completion-gate-hardening，冻结于派发前）

- changed: 新变更 completion-gate-hardening 的四件套与四个域四件套；`tests/test_completion.py` 六条直译锚（首日红档 `acceptance/red/completion-day1.log`）；`acceptance/claims.tsv`（[C19]–[C23] pending）。
- invariants:
  - a 五条症状各有用户原话与探针读数，且各有落点叶（design D1 表逐条）
  - b 契约场景与域 design 口径一致；[C12] 由「前置 PATH 整条拒绝」改为「允许且身份仍绑原始 PATH」、[C15] 增加非测试分类例外，旧语义→新语义显式，无隐性削弱
  - c 依赖与波次无环：01 等 02（复用判定）、03 等 01（同改 rules.tsv）、04 等 01/02/03；各叶写面相交处已注明
  - d 叶行三锚在修复后能成立；「验证（非测试）：」由 `leaf.command_of` 与 `anchors` 两门同认
  - e 没有以削弱实质要求换取可推进的设计：伪造运行器仍不得被采信；完成门不因分类而放行测试类命令
- exclusions: 代码实现细节；种子缺陷实验与第三方变异（用户原话「再考虑」）；主仓变更
- probe-budget: 每条不变量至多 2 个探针，命令总数至多 8 条
- stop: 五条不变量各有带 exit 的凭据或挂 blocker；frontier 空
