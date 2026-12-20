# Design: 04-docs-checkcov-e2e

在 scripts/rules.tsv 登记 view:archify依赖缺失、view:archify编译失败、osmp:视图真源过期、osmp:存在未决批注 四行负例；在 scripts/validate.sh 用法行与 osmp 分发中补充 feedback 子命令说明；在 SKILL.md、apply-orchestration.md、review-checklist.md 写明 archify 硬依赖、Explainer 证据控制台 + 1-Hop 超集 + Architecture Delta、6-Hash CAS 真源对齐与 .osmp/feedback.json 双向批注返工协议（保留既有必检词条并新增 C49 正反接线测试）。

- `04.1` 触碰集：`scripts/rules.tsv`, `scripts/validate.sh`, `SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `tests/test_docs_wiring.py`, `tests/test_antipattern.py`
