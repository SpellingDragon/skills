# Proposal: 02-compile-and-view

## Why

M2: 物理设计编译器与 C4 渐进披露离线 Diff 审阅页：将 ADR、架构端口与状态主权增量、双核心逻辑分叉与转移三态单向编译入 design.md，并渲染置顶主动审阅勾选台与同构叠加 Diff SVG 的 LOGICAL_PLAN.html

## What Changes

- `02.1`：升级 scripts/plan_compile.py 将 ADR、架构端口与状态主权增量及双核心逻辑完整编译入 design.md 与派生表，重写编译单测夹具
- `02.2`：升级 scripts/logical_view.py 渲染 C4 渐进披露四视图、同构叠加染色架构与状态主权 SVG、核心逻辑对齐分叉 Diff 及勾选解锁 --ack 签字台

## 边界与依赖

- 依赖：无
- 被依赖方：04-wiring-and-bootstrap
- 接口面：plan_compile.compile_change / logical_view.render_html
- 禁止：禁止外部 CDN 脚本或样式，禁止保留硬编码修法套话，禁止 plan_compile 与 logical_view 互相导入或反向导入 osmp
