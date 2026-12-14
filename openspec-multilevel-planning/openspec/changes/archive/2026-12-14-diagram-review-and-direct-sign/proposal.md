# Proposal: diagram-review-and-direct-sign

## Why

彻底消除 LOGICAL_PLAN.html 中提示命令硬编码相对路径导致任意目录不可直跑、缺少网页一键生效通道，以及人类审阅批准项退化为 20+ 条机器序列化 key=val 文字墙且核心逻辑/状态主权/ADR/工单依赖有表无图的痛点，按 A2 + B2 落地全原生零 CDN 五类 SVG 图表化表达、按决策单元聚合的图上原位点批，以及 127.0.0.1 本地一键直签微服务端与任意目录直跑绝对路径命令双模降级，同时保持 R42 主动审阅确认保证零退化。

### 用户原话症状

- **P1**：「html里面提示的命令不可直接执行，不够方便」
- **P2**：「另外人的审阅批准项也很难读懂，需要优化表述，尽量使用图表表达不要让人看字」
- **P3**：「同意（采用 A2 网页一键直签本地微服务端+静态绝对路径双模降级 与 B2 全 SVG 图表化呈现+图上原位点批+按决策单元聚合）」

### 必答一问

- 问：若全部叶任务与门禁全绿归档，是否仍可能在任意工作目录粘贴 HTML/终端提示命令报错不可直跑、必须切终端手敲才能完成网页签字、审阅台仍堆砌 key=val 序列化文字墙或以文字表替代 ADR/状态主权/时序泳道/状态机/工单依赖 SVG 图，或因图上聚合点批漏掉任一非 keep 增量的 R42 --ack 校验？
- 答：不会——logical_view 与 osmp 统一解析绑定技能脚本与变更目录绝对路径（shlex 安全转义）并提供 file:// 剪贴板回退与 Agent 回执，osmp review 启动 127.0.0.1 会话令牌微服务端支持全批后网页一键直签落锁；plan_ir 消除 key=val 拼接导出人话审阅表述与图表决策单元 derive_review_units 且 100% 非 keep 增量参与 review_ack_digest，logical_view 全量渲染 ADR 对比、分层架构与圆柱真源派生、时序泳道分叉、状态机转移三色胶囊、跨波次工单依赖五类零 CDN SVG 并将批准开关原位挂载于各图右上角。

## What Changes

- **01-review-units-ir**（M1: 人话审阅表述导出与图表认知决策单元聚合 IR）：升级 scripts/plan_ir.py 消除 key=val 机器拼接表述，为每条审阅焦点生成人话决策摘要与 unit_id，并新增 derive_review_units 按 ADR、架构与状态主权、时序分叉、状态机导出图上原位审阅单元，保持 review_ack_digest 100% 增量绑定
- **02-svg-diagram-view**（M2: 五类零 CDN 原生 SVG 工程图、图上原位点批与双模签字前端）：升级 scripts/logical_view.py 实现 ADR 对比流图、分层拓扑+圆柱真源派生架构图、时序泳道分叉图、状态机转移弧+三色胶囊图、跨波次工单依赖 DAG 五类 SVG，将批准开关原位挂载于各图右上角并配浮动进度跳转条，输出 shlex 绝对路径直跑命令、file:// 剪贴板回退、Agent 回执与 POST /api/sign 一键直签交互
- **03-direct-sign-server**（M3: 127.0.0.1 一次性令牌微服务端一键直签与绝对路径步进提示）：在 scripts/osmp.py 新增 osmp review <change-dir> 回环微服务端（GET / 内存注入令牌、GET /api/status、POST /api/sign 校验令牌与 100% 图表单元确认后调用 cmd_sign 落锁），更新 cmd_step 输出绑定真实绝对路径的 osmp review 与掩码签字命令，并完成 osmp:审阅会话令牌非法 在 antipattern/registry.tsv/rules.tsv 的闭合登记
- **04-docs-and-bootstrap**（M4: 技能文档四件套接线与本变更五图自举验收闭环）：更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 osmp review 一键直签、绝对路径双模回退及五类 SVG 图上原位点批协议，扩充 tests/test_docs_wiring.py 正负锚并验证四条端到端直译症状锚全绿
