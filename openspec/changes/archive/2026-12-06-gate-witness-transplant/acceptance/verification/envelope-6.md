# 审核包络 r6（冻结于派发前，归档前的实施复审）

- changed: `scripts/` 下 runner、claims、verify、envelope、checkcov、rules.tsv、constants、anchors、exempt、verdict、validate、leaf；`tests/` 全部八个测试文件；`SKILL.md`、`apply-orchestration.md`；本变更的 `acceptance/claims.tsv`、`acceptance/mutations/`、`acceptance/red/`、`acceptance/ledger.tsv`、`changes/01-gates/`
- invariants:
  - a 三条症状测试全绿，且各自在基线脚本上为红（S1、S2、S3 的红凭证在 `acceptance/red/symptom-day1.log`，S2 有勘误后复红段）
  - b 七条 [Cn] 在收尾阶段过 claims 门：非空转、用例在测试文件中声明、变异击杀
  - c closure 对 01-gates 返回 0；逐叶锚六叶全绿
  - d claims 的叶行一致性为逐字相等：叶行无验证命令判红，登记命令仅在叶命令前后加内容也判红
  - e runner 的用例结果只取运行器进程的事件；`PATH=<目录>:$PATH` 形式的赋值可用；完整点分路径可点名
  - f verify 的解析与字段顺序无关；末轮须有包络指针且每条不变量有凭据；缺 observations 判红；本变更现有的七份轮次报告过 s5 结构
  - g 豁免：过期、期限超过 30 天、签发人即作者均判红；claims 的 pending 行凭有效豁免放行
  - h checkcov：登记的规则被降级时对应负例变红；有判决而未登记判红
  - i 文档随代码：`SKILL.md` 与 `apply-orchestration.md` 不再要求内联包络字段，三锚由逐叶锚判定
- exclusions: 归档变更与在飞变更不受本变更验证；方案外事项（closure 的产品叶判定、claims 等既有模块接入 checkcov 登记、在飞变更的 r8 与 r9 报告补包络引用）；Lauren Tan 资料的准确性
- probe-budget: 每条不变量至多 2 个探针，命令总数至多 14 条
- stop: 九条不变量各有带 exit 的凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
