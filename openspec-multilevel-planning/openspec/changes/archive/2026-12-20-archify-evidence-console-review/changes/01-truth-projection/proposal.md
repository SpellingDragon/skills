# Proposal: 01-truth-projection

## Why

M1: CanonicalReviewProjection 同源投影与 6-Hash 真源信封底座：在 scripts/plan_ir.py 实现 safe_archify_id、compute_truth_envelope 与 build_canonical_review_projection，保证全局 1:1 稳定 ID、1-Hop 诱导子图、分桶统计计数与 derive_review_units 严格同源闭合

## What Changes

- `01.1`：扩展 scripts/plan_ir.py 导出 CanonicalReviewProjection 同源投影、1-Hop 诱导子图与 6-Hash 真源信封并补齐单测

## 边界与依赖

- 依赖：无
- 被依赖方：02-archify-console、03-cas-feedback-server
- 接口面：plan_ir.safe_archify_id(raw_id) -> str / plan_ir.compute_truth_envelope(change_dir, plan=None, repo_root=None) -> dict / plan_ir.build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict
- 禁止：禁止在 plan_ir 中导入 osmp/logical_view/ephemeral_engine，禁止输出 SAFE/LOW RISK 等机器越权风险评语，禁止有损截断任何端口签名或状态字段
