# 审核包络 r4（completion-gate-hardening 末轮，冻结于派发前；覆盖最终实现态）

- changed: 四叶全部落地（02.1 runner 兼容：PATH 放宽且身份绑原始 PATH、多模块声明遍历、run_all 批量接口；01.1 叶完成门复用运行器、非测试显式分类与分类冲突自封、四条新规则入表；03.1 包络内容哈希；04.1 正例回放集）；Ω 即修写面外夹具（h5 旧契约断言、registry_flow 与 selftest 的 leaf 分类夹具、symptom/selftest/round-3 的包络哈希绑定、apply-orchestration 报告格式）；claims f 十条承诺取证（变异补丁与红日志，来源=变异应用后的捕获）。
- invariants:
  - a 五条症状各有原话与探针读数、各有落点叶，且四叶已勾（台账在案）
  - b 契约修改面完整：[C3]、[C12]、[C15]、[C17] 新旧语义显式且修改有登记行；新契约 [C19]–[C23] 均已登记为 green 且有变异击杀
  - c 依赖与波次无环；D4 导入清单与 grep 实证一致；写面无越界（F1）
  - d 四域逐叶锚成立（anchors.py domain 各 exit 0）；非测试分类两门同认且分类冲突必拒
  - e 无削弱：伪造运行器不采信（h5 与回放对照）、完成门四类拒绝齐备、claims 十条全绿且变异击杀、checkcov 全绿
  - f 前三轮 frontier 已闭、既有契约的修改均在测试与登记面有据；F2 自测与全量测试全绿（selftest exit 0、discover OK）
- exclusions: 种子缺陷实验与第三方变异；主仓变更
- probe-budget: 命令总数至多 12 条
- stop: 六条不变量均有带 exit 的凭据；frontier 空；round-4 的 envelope 指针须带 sha256 内容绑定
