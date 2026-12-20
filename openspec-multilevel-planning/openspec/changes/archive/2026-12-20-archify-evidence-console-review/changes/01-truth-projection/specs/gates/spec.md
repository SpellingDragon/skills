# gates：01-truth-projection

#### Scenario: 单一规范化投影 CanonicalReviewProjection、全局 1:1 稳定 ID 同构与 6-Hash 真源信封计算 [C46]
- 当 从 Plan IR、probe.json、工作树代码快照与 counterexamples.json 构建审阅投影与真源信封
- 则 导出全局唯一稳定 Archify ID、同源分桶爆炸半径计数、1-Hop 诱导子图与 100% 闭合 derive_review_units 的面板映射，并确定性计算 6-Hash 真源信封（plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256）
