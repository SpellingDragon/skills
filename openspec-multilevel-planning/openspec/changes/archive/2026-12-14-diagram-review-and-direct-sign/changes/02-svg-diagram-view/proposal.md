# Proposal: 02-svg-diagram-view

## Why

M2: 五类零 CDN 原生 SVG 工程图、图上原位点批与双模签字前端：升级 scripts/logical_view.py 实现 ADR 对比流图、分层拓扑+圆柱真源派生架构图、时序泳道分叉图、状态机转移弧+三色胶囊图、跨波次工单依赖 DAG 五类 SVG，将批准开关原位挂载于各图右上角并配浮动进度跳转条，输出 shlex 绝对路径直跑命令、file:// 剪贴板回退、Agent 回执与 POST /api/sign 一键直签交互

## What Changes

- `02.1`：升级 scripts/logical_view.py 渲染五类原生 SVG 图表、图上原位批准开关与绝对路径双模签字交互并更新视图单测

## 边界与依赖

- 依赖：01-review-units-ir#01.1
- 被依赖方：04-docs-and-bootstrap
- 接口面：logical_view.render_html(change_dir, output_path=None) / logical_view.build_cli_commands(change_dir, sha, ack_token) / window.__OSMP_LIVE_REVIEW__ -> POST /api/sign {token, sha256, ack, approved_units}
- 禁止：禁止引入任何外部 CDN 脚本/字体/样式，禁止使用 emoji 字符，禁止把会话令牌写入磁盘静态 HTML，禁止反向导入 osmp 或 plan_compile
