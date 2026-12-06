verifier: 独立只读验证者（≠规划者）
scope: 只核不变量 e；对象为 gate-hardening 的 04-ledger-freshness 与 06-backfill-anchors 两份 design 及 06 的 specs/gates/spec.md
inputs: 04 design 口径节（第 5 至 9 行）；06 design 口径节与逐叶推导与复核节；/tmp/gh-evidence.md 第 4 节；06 spec 两个场景；判断基准为用户三句原话（台账、存量补锚、推不出留空不编造）
not-given: gh-evidence 第 35 行“禁止事项”引自 gate-hardening 根目录文件，不在所列读取范围，未核对；各域 tasks.md 与 closure.tsv 原件未读；主仓变更是否实有承接叶的安排未读
commands: - 两次调用：ls 探路径 → 仓库实存于 $HOME/codes/skills/openspec-multilevel-planning，被审文件在位；并行 Read 四文件 → 全文读到
envelope: acceptance/verification/envelope-1.md
frontier: 空
observations: 其一，04 的 nogit 凭据每次复跑，相对“树已变才复跑”是收紧；手写一行带当前哈希的通过凭据确可免复跑，但这在用户原话口径下同样不复跑，属原话未设防的台账可手改边界，非规划者削弱，design 第 16 行用例只覆盖无哈希伪造行。其二，06 推不出的叶留空后叶保持未勾并停点上报用户裁定，“移出本变更”须用户同意且缺口由主仓变更承接，有留痕，且明文禁止占位与缩小验收面，与 spec“不编造消费者锚”及“继续判缺”一致；承接方是否落实不在本设计可证范围。其三，gh-evidence 第 4 节六条摘录中五条与 04 第 5、7 行及 06 第 10、11、17 行逐字相符
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
e：04 的 nogit 处理为收紧，唯一逃逸（手写当前哈希行）系用户原话固有边界而非为推进所做的让步；06 留空后无占位、无缩面，出口经用户裁定且留痕，契约场景与 design 一致，未发现以削弱实质要求换推进的设计。
