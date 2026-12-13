# Proposal: 03-logical-plan-view

## Why

M3: 离线交互式逻辑执行计划静态网页 LOGICAL_PLAN.html：零外部依赖渲染 LOGICAL_PLAN.html 四大视图、触碰集合单工单 DAG、叶下钻抽屉与签字锁横幅

## What Changes

- `03.1`：实现自包含交互式逻辑执行计划网页渲染器

## 边界与依赖

- 依赖：02-plan-ir-compiler#02.1
- 被依赖方：04-stepper-feeder
- 接口面：logical_view.render_html / logical_view.compute_work_orders / logical_view.ready_work_orders
- 禁止：禁止引用外部网络 CDN 脚本或样式，禁止反向导入 osmp
