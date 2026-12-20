# Proposal: 02-four-act-view

## Why

M2: 四幕高层与核心算法同屏并排审阅台、唯一默认折叠契约附录及闭环批注编译器：重构 scripts/logical_view.py 将主视口收敛为单轴同序四幕（背景目标 #answer → 高层架构全景 .guided 左右并排 → 核心算法机理 .guided 左右并排 → 关键方案取舍单张满宽表），将端口签名、符号、KEEP 模块/状态表、异常三态、波次工单 DAG 与全量 Git Diff 零截断迁入默认关闭的 #osmp-contract-appendix，对齐顶栏与 J/K/Space 顺序，隐藏冗余追问入口、恢复图节点原生点击并补齐批注草稿编辑与 × 删除回退

## What Changes

- `02.1`：重构 scripts/logical_view.py 实现四幕左右同屏并排主视口、#osmp-contract-appendix 默认折叠附录、单轴同序焦点流与批注草稿编辑删除闭环并更新视图单测

## 边界与依赖

- 依赖：01-brief-ir-schema#01.1
- 被依赖方：03-docs-checkcov-e2e
- 接口面：logical_view.render_html(change_dir, output_path=None) -> tuple / logical_view.check_view_drift(change_dir) -> tuple
- 禁止：禁止删减离线 DOM 中的底层端口签名、DISK/MEM/RETRY 三态、#work-orders-dag 或真实 Git Diff（必须 100% 零截断置于默认折叠附录），禁止破坏 Stage-B 硬阻断与反例三态裁决契约，禁止引入外部 CDN 或 emoji
