# Design: 02-svg-diagram-view

保留 id=view-review/view-architecture/view-logic/view-dag 四视图顺序与折叠 <details> 契约明细以 100% 兼容 C33/C39；五类 SVG 统一标注 data-svg-kind=adr|architecture|sequence|state_machine|work_order_dag（其中 id=arch-svg 用 <ellipse 绘制圆柱真源节点，id=wo-dag-svg 绘制跨波次依赖弧），每个审阅单元原位复选框标注 data-unit-id=<unit_id>，顶部进度跳转芯片标注 data-jump-unit=<unit_id>；前端提供 execCommand('copy') file:// 剪贴板回退与 Agent 回执复制，并检测 window.__OSMP_LIVE_REVIEW__ 动态激活「一键批准签字」主按钮调用 POST /api/sign。

- `02.1` 触碰集：`scripts/logical_view.py`, `tests/test_logical_view.py`
