# Design: 02-four-act-view

重构 scripts/logical_view.py 将主视口收敛为单轴同序四幕（背景目标 #answer → 高层架构全景 .guided 左右并排 → 核心算法机理 .guided 左右并排 → 关键方案取舍单张满宽表），将端口签名、符号、KEEP 模块/状态表、异常三态、波次工单 DAG 与全量 Git Diff 零截断迁入默认关闭的 #osmp-contract-appendix，对齐顶栏与 J/K/Space 顺序，隐藏冗余追问入口、恢复图节点原生点击并补齐批注草稿编辑与 × 删除回退

- `02.1` 触碰集：`scripts/logical_view.py`, `tests/test_logical_view.py`
