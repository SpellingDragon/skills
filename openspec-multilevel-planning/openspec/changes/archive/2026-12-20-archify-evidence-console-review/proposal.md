# Proposal: archify-evidence-console-review

## Why

以人为本彻底重构审阅工作台：将 archify 确立为与 openspec 对等的一等硬依赖，移除 logical_view.py 中 2800+ 行脆弱手搓 SVG、6-Tab 孤岛、内嵌滚轮劫持与重型针孔播放器，重构为基于 Archify Explainer（结论先行、12 栅格问题驱动面板、10px 字号底线保护、正文词汇与图节点双向悬停聚光、1/N 原位步进条、1-Hop 变更超集图与原位删除幽灵几何、Semantic Passport 源码卡片）与 Architecture Delta（Before/Delta/After 全图拓扑三态审计）的一页式证据控制台，并通过单一规范化投影 CanonicalReviewProjection、6-Hash 真源信封 CAS 乐观并发防过期门控（409 VIEW_STALE）、内容寻址 localStorage 命名空间与无状态双向批注返工凭证（.osmp/feedback.json 驱动 OMEGA_PLAN_REPAIR，Stage-B 批注并入 .osmp/rulings.json）锁死七方数据一致性。

### 用户原话症状

- **P1**：「坦白地说，我不满意当前的审阅交互，只是一些小修小补，而且由于交互太差效率反而更低了。我觉得你并没有充分理解和考虑如何设计审阅面板」
- **P2**：「充分搜集社区经验，学习一下如何设计和优化交互，以人为本作为第一性原理；也在社交网络上充分搜索和学习一些问题和经验」
- **P3**：「archify可以作为依赖项，就好像openspec也是一个依赖项；追问卡的建议我都同意」
- **P4**：「注意真源对齐，这里是怎么保障多方数据一致性的」

### 必答一问

- 问：若全部叶任务与门禁全绿归档，是否仍可能保留旧版 6-Tab 孤岛或手搓 SVG 播放器、在缺失 archify 时静默回退劣质旧页、出现结论统计与 1-Hop 子图或 derive_review_units 口径分裂、允许在过期网页视图上越过 6-Hash CAS 落锁签字、被旧版本 localStorage 污染重审状态，或审阅者发现问题时无法原位留批注驱动 OMEGA_PLAN_REPAIR 局部返工？
- 答：不会——logical_view 强制经 archify finalize explainer 与 compare architecture 硬校验原子交付单轴一页式证据控制台（含编译期 unit_id 双射断言与 .osmp/archify/view-manifest.json 防漂移清单），CanonicalReviewProjection 保证全局 1:1 稳定 ID 与同源分桶计数，页面内嵌 6-Hash #osmp-truth-envelope 配合 /api/sign、/api/feedback、/api/rule 的 CAS 409 VIEW_STALE 硬门拦截过期提交，localStorage 按真源哈希内容寻址隔离，且 Stage-A 原位批注落盘 .osmp/feedback.json 阻断误签并纯函数推导 OMEGA_PLAN_REPAIR（Stage-B 批注直入 .osmp/rulings.json）。

## What Changes

- **01-truth-projection**（M1: CanonicalReviewProjection 同源投影与 6-Hash 真源信封底座）：在 scripts/plan_ir.py 实现 safe_archify_id、compute_truth_envelope 与 build_canonical_review_projection，保证全局 1:1 稳定 ID、1-Hop 诱导子图、分桶统计计数与 derive_review_units 严格同源闭合
- **02-archify-console**（M2: Archify Explainer 证据控制台、Architecture Delta 与 OSMP Decision Dock 编译器）：重写 scripts/logical_view.py 删除手搓 SVG/6-Tab/播放器代码，接入 resolve_archify_cli 硬依赖与 archify finalize explainer / compare architecture 原子编译，注入极薄 OSMP Decision Dock（单行顶栏、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流、划词/节点原位批注、Stage-B 三态裁决与 Architecture Delta 抽屉）并同步更新视图单测
- **03-cas-feedback-server**（M3: 6-Hash CAS 微服务端、无状态 .osmp/feedback.json 返工回路与 Stage-B 批注透传）：升级 scripts/osmp.py、scripts/ephemeral_engine.py、scripts/antipattern.py 与 references/anti-patterns/registry.tsv，实现 /api/status 实时 6-Hash 输出、/api/sign 与 /api/feedback 与 /api/rule 的 409 VIEW_STALE CAS 硬门、osmp feedback CLI、未决批注拒签并路由 OMEGA_PLAN_REPAIR，以及 Stage-B reject 原位批注 notes[] 落盘与工单收据失效
- **04-docs-checkcov-e2e**（M4: checkcov 四规则降级击杀、技能文档四件套接线与全链路自举闭合）：在 scripts/rules.tsv 登记四条新规则负例通过 checkcov 变异击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 协议，重编本变更 Archify 证据控制台并全通直译锚与 selftest
