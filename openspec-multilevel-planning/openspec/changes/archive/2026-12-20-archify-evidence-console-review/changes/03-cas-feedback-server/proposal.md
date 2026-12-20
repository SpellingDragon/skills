# Proposal: 03-cas-feedback-server

## Why

M3: 6-Hash CAS 微服务端、无状态 .osmp/feedback.json 返工回路与 Stage-B 批注透传：升级 scripts/osmp.py、scripts/ephemeral_engine.py、scripts/antipattern.py 与 references/anti-patterns/registry.tsv，实现 /api/status 实时 6-Hash 输出、/api/sign 与 /api/feedback 与 /api/rule 的 409 VIEW_STALE CAS 硬门、osmp feedback CLI、未决批注拒签并路由 OMEGA_PLAN_REPAIR，以及 Stage-B reject 原位批注 notes[] 落盘与工单收据失效

## What Changes

- `03.1`：升级 scripts/osmp.py、scripts/ephemeral_engine.py 与反模式注册表实现 6-Hash CAS 门控、osmp feedback 返工回路与 Stage-B 批注透传

## 边界与依赖

- 依赖：01-truth-projection#01.1
- 被依赖方：04-docs-checkcov-e2e
- 接口面：osmp.cmd_feedback(change_dir, feedback_input, repo_root=None) -> tuple / osmp.active_feedback_of(change_dir, plan_sha) -> Optional[dict] / POST /api/feedback {token, envelope, items}
- 禁止：禁止创建或读取任何 state.json，禁止在存在同哈希未决 feedback.json 时放行 osmp sign，禁止在 6-Hash 信封失配时落盘任何锁或裁决文件
