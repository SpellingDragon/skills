# 审核包络 r3（completion-gate-hardening 末微复审，冻结于派发前；承接 envelope-2，f 条收窄为最后一条 frontier 与其观察处置）

- changed: 04 design 的归档抽取来源改为域任务清单并断言至少一条 unittest 命令；proposal Capabilities 补列 [C3] 为修改项；03 spec 的 [C3] 场景恢复「缺一判红」强度（round-2 的两条措辞观察同步处置）。
- invariants:
  - a 五条症状各有原话与探针读数、各有落点叶（round-2 已证，本轮按结构门抽查）
  - b 契约修改面完整：[C3]、[C12]、[C15]、[C17] 新旧语义显式，claims 闭合
  - c 依赖与波次无环；D4 导入清单与 grep 一致
  - d 叶行三锚可成立；「验证（非测试）：」两门同认且分类冲突必拒；04 的回放抽取有转绿路径
  - e 无削弱：伪造运行器不被采信；完成门四类拒绝与分类冲突齐备
  - f round-2 的最后一条 frontier（04 design 抽取来源）闭环，round-2 两条措辞观察（proposal 未列 C3/C17、03 的 C3 场景丢「缺一判红」）处置
- exclusions: 代码实现细节；种子/第三方变异；主仓变更
- probe-budget: 命令总数至多 8 条
- stop: 六条不变量均有带 exit 的凭据；frontier 空
