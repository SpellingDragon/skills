# gates：01-review-units-ir

#### Scenario: 人话化审阅表述导出、图表认知决策单元聚合与 100% 增量 --ack 摘要闭合 [C42]
- 当 从 v2 Plan IR 导出 derive_review_checkpoints、derive_review_units 与 review_ack_digest
- 则 彻底消除 owner=... | derived_from=- 与 failure_post(disk=...) 机器键值拼接，输出面向人类决策的通顺中文表述与 unit_id 归属，按 ADR、架构与状态主权、时序分叉、状态机聚合导出图表审阅单元且 100% 覆盖底层非 keep 增量参与 review_ack_digest 计算
