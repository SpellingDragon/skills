# Design: diagram-review-and-direct-sign

## D1 症状与修法

| 症状编号 | 用户原话 | 修法路径 | 承载叶 |
|---|---|---|---|
| P1 | html里面提示的命令不可直接执行，不够方便 | ADR-1: 在 osmp.py 新增零外部依赖标准库 osmp review <change-dir> 本地回环微服务端（内存态注入一次性 CSRF 令牌，全批后点击网页按钮直调 POST /api/sign 执行 cmd_sign 落锁置绿，磁盘静态 HTML 不落令牌），同时在静态 HTML 与 osmp step 统一生成绑定真实 validate.sh 与 change_dir 绝对路径的直跑命令、file:// 剪贴板兼容回退及发给 Agent 的批准回执。；ADR-2: 在 logical_view.py 实现五套原生 SVG 渲染器：ADR 采纳 vs 淘汰方案对比流图、分层拓扑避让连线 + 端口徽章 + 唯一真源圆柱派生流向架构图、参与者泳道 + 分叉菱形（红虚线旧路 vs 绿实线新路）时序图、有向状态转移弧 + 磁盘/内存/重试三色胶囊徽章状态机图、跨波次前置连线工单 DAG 图，并将原始契约表收拢进可折叠 <details>。；ADR-3: 在 plan_ir.py 改写 derive_review_checkpoints 为无 key=val 序列化的通顺人话决策短句并绑定 unit_id，新增 derive_review_units 按 ADR 图、架构与状态主权图、每张时序分叉图、每张状态机图聚合为图上右上角原位批准开关与顶部浮动进度导航条；全部图表单元均勾选且覆盖 100% 底层增量时方解锁 --ack 或放行 /api/sign（✗R42）。 | `02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1`, `04-docs-and-bootstrap#04.1` |
| P2 | 另外人的审阅批准项也很难读懂，需要优化表述，尽量使用图表表达不要让人看字 | ADR-1: 在 osmp.py 新增零外部依赖标准库 osmp review <change-dir> 本地回环微服务端（内存态注入一次性 CSRF 令牌，全批后点击网页按钮直调 POST /api/sign 执行 cmd_sign 落锁置绿，磁盘静态 HTML 不落令牌），同时在静态 HTML 与 osmp step 统一生成绑定真实 validate.sh 与 change_dir 绝对路径的直跑命令、file:// 剪贴板兼容回退及发给 Agent 的批准回执。；ADR-2: 在 logical_view.py 实现五套原生 SVG 渲染器：ADR 采纳 vs 淘汰方案对比流图、分层拓扑避让连线 + 端口徽章 + 唯一真源圆柱派生流向架构图、参与者泳道 + 分叉菱形（红虚线旧路 vs 绿实线新路）时序图、有向状态转移弧 + 磁盘/内存/重试三色胶囊徽章状态机图、跨波次前置连线工单 DAG 图，并将原始契约表收拢进可折叠 <details>。；ADR-3: 在 plan_ir.py 改写 derive_review_checkpoints 为无 key=val 序列化的通顺人话决策短句并绑定 unit_id，新增 derive_review_units 按 ADR 图、架构与状态主权图、每张时序分叉图、每张状态机图聚合为图上右上角原位批准开关与顶部浮动进度导航条；全部图表单元均勾选且覆盖 100% 底层增量时方解锁 --ack 或放行 /api/sign（✗R42）。 | `01-review-units-ir#01.1`, `02-svg-diagram-view#02.1`, `04-docs-and-bootstrap#04.1` |
| P3 | 同意（采用 A2 网页一键直签本地微服务端+静态绝对路径双模降级 与 B2 全 SVG 图表化呈现+图上原位点批+按决策单元聚合） | ADR-1: 在 osmp.py 新增零外部依赖标准库 osmp review <change-dir> 本地回环微服务端（内存态注入一次性 CSRF 令牌，全批后点击网页按钮直调 POST /api/sign 执行 cmd_sign 落锁置绿，磁盘静态 HTML 不落令牌），同时在静态 HTML 与 osmp step 统一生成绑定真实 validate.sh 与 change_dir 绝对路径的直跑命令、file:// 剪贴板兼容回退及发给 Agent 的批准回执。；ADR-2: 在 logical_view.py 实现五套原生 SVG 渲染器：ADR 采纳 vs 淘汰方案对比流图、分层拓扑避让连线 + 端口徽章 + 唯一真源圆柱派生流向架构图、参与者泳道 + 分叉菱形（红虚线旧路 vs 绿实线新路）时序图、有向状态转移弧 + 磁盘/内存/重试三色胶囊徽章状态机图、跨波次前置连线工单 DAG 图，并将原始契约表收拢进可折叠 <details>。；ADR-3: 在 plan_ir.py 改写 derive_review_checkpoints 为无 key=val 序列化的通顺人话决策短句并绑定 unit_id，新增 derive_review_units 按 ADR 图、架构与状态主权图、每张时序分叉图、每张状态机图聚合为图上右上角原位批准开关与顶部浮动进度导航条；全部图表单元均勾选且覆盖 100% 底层增量时方解锁 --ack 或放行 /api/sign（✗R42）。 | `01-review-units-ir#01.1`, `02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1`, `04-docs-and-bootstrap#04.1` |

## ADR 架构决策记录

### ADR-1：采用 127.0.0.1 一次性会话令牌微服务端一键直签 + shlex 绝对路径静态命令双模降级（高风险）

- **决策**：在 osmp.py 新增零外部依赖标准库 osmp review <change-dir> 本地回环微服务端（内存态注入一次性 CSRF 令牌，全批后点击网页按钮直调 POST /api/sign 执行 cmd_sign 落锁置绿，磁盘静态 HTML 不落令牌），同时在静态 HTML 与 osmp step 统一生成绑定真实 validate.sh 与 change_dir 绝对路径的直跑命令、file:// 剪贴板兼容回退及发给 Agent 的批准回执。
- **否决备选方案**：仅修复静态命令绝对路径，不提供网页一键直签通道（否决理由：每次签字仍迫使人类在浏览器与终端或对话框之间来回切换复制粘贴，操作链路未达最短。）；将本地微服务端绑定 0.0.0.0 或把会话令牌写入磁盘 LOGICAL_PLAN.html（否决理由：暴露局域网攻击面且污染 Git 工作树与静态产物幂等哈希，违背最小权限与零状态污染纪律。）
- **权衡**：osmp.py 增加约 110 行标准库 http.server 回环服务与令牌校验逻辑，换取在线一键直签与离线任意目录零报错复制的双重便利。
- **承载叶**：`02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1`

### ADR-2：以全原生零 CDN 五类 SVG 工程图彻底替代文字表与键值列表主视图（高风险）

- **决策**：在 logical_view.py 实现五套原生 SVG 渲染器：ADR 采纳 vs 淘汰方案对比流图、分层拓扑避让连线 + 端口徽章 + 唯一真源圆柱派生流向架构图、参与者泳道 + 分叉菱形（红虚线旧路 vs 绿实线新路）时序图、有向状态转移弧 + 磁盘/内存/重试三色胶囊徽章状态机图、跨波次前置连线工单 DAG 图，并将原始契约表收拢进可折叠 <details>。
- **否决备选方案**：引入外部 Mermaid/D3 CDN 脚本在浏览器端动态绘图（否决理由：破坏离线自包含零外部 CDN 安全约束（C33/C39），无网或内网环境下直接白屏。）；保留时序 ul/li 列表与状态机五列大表，仅调整字号配色（否决理由：未建立空间拓扑与视觉对比编码，人类仍被迫逐行阅读大段文字。）
- **权衡**：Python 端确定性计算分层布局与贝塞尔连线坐标，换取零外部依赖、毫秒级离线直开与一目了然的图形化表达。
- **承载叶**：`02-svg-diagram-view#02.1`

### ADR-3：按图表认知决策单元聚合原位点批，底层 100% 非 keep 增量映射闭合 review_ack_digest（高风险）

- **决策**：在 plan_ir.py 改写 derive_review_checkpoints 为无 key=val 序列化的通顺人话决策短句并绑定 unit_id，新增 derive_review_units 按 ADR 图、架构与状态主权图、每张时序分叉图、每张状态机图聚合为图上右上角原位批准开关与顶部浮动进度导航条；全部图表单元均勾选且覆盖 100% 底层增量时方解锁 --ack 或放行 /api/sign（✗R42）。
- **否决备选方案**：继续在视图 1 顶部堆叠 20+ 条细碎勾选框，仅修饰文案（否决理由：审阅勾选区与实际图表物理割裂，审阅者仍须上下翻页对照文字清单。）；仅对粗粒度视图计数而不把全部非 keep 增量纳入 review_ack_digest 哈希载荷（否决理由：若细粒度端口或异常三态修改不改变 ack_digest，将削弱 R42 主动审阅防篡改保证。）
- **权衡**：同步扩展 plan_ir 单元聚合契约与前端联动进度状态，使认知负担从 20+ 条键值阅读降至数张核心图原位确认且安全强度零折损。
- **承载叶**：`01-review-units-ir#01.1`, `02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1`

## 架构组件端口与状态主权增量

- **strict_edges**：开启（闭合拓扑拦截未声明跨模块暗边）

### 模块与端口增量

| 模块 (Op) | 路径前缀 | 端口 (Op / Breaking) | 签名 | 公开符号 | 承载叶 |
|---|---|---|---|---|---|
| `verdict` (`keep`) | `scripts/verdict.py` | `verdict_exit` (`keep`, compat) | fail(lines, msg, rule) -> int / ok(lines, msg, rule) -> int | `fail`, `ok` | - |
| `leaf` (`keep`) | `scripts/leaf.py` | `ledger_reader` (`keep`, compat) | read_ledger(change_dir) -> list | `read_ledger` | - |
| `witness` (`keep`) | `scripts/witness.py` | `witness_gate` (`keep`, compat) | check_change(change_dir) -> tuple[int, list[str]] | `check_change` | - |
| `comments` (`keep`) | `scripts/comments.py` | `comments_gate` (`keep`, compat) | check_change(change_dir, root=None, files=None) -> tuple[int, list[str]] | `check_change` | - |
| `antipattern` (`~ modify`) | `scripts/antipattern.py` | `antipattern_diagnose` (`~ modify`, compat) | diagnose_lines(verdict_lines) -> list[str] / check_coverage(...) -> tuple | `diagnose_lines`, `check_coverage`, `report` | `03-direct-sign-server#03.1` |
| `plan_ir` (`~ modify`) | `scripts/plan_ir.py` | `plan_ir_review_units_api` (`~ modify`, compat) | derive_review_checkpoints(plan) -> list[dict] / derive_review_units(plan) -> list[dict] / review_ack_digest(plan) -> str | `load_plan`, `validate_plan`, `semantic_hash`, `derive_review_checkpoints`, `derive_review_units`, `review_ack_digest` | `01-review-units-ir#01.1` |
| `plan_compile` (`keep`) | `scripts/plan_compile.py` | `plan_compiler_api` (`keep`, compat) | compile_change(change_dir, repo_root=None) -> tuple / check_drift(change_dir) -> tuple | `compile_change`, `check_drift` | - |
| `logical_view` (`~ modify`) | `scripts/logical_view.py` | `logical_view_svg_renderer` (`~ modify`, compat) | render_html(change_dir, output_path=None) -> tuple / build_cli_commands(change_dir, sha, ack_token) -> dict | `render_html`, `compute_work_orders`, `lock_status_of`, `build_cli_commands`, `_render_adr_svg`, `_render_architecture_svg`, `_render_sequence_svg`, `_render_state_machine_svg`, `_render_work_order_dag_svg` | `02-svg-diagram-view#02.1` |
| `osmp` (`~ modify`) | `scripts/osmp.py` | `osmp_review_and_sign_api` (`~ modify`, compat) | cmd_step(change_dir, ...) / cmd_sign(change_dir, given_sha, given_ack=None, ...) / cmd_review_server(change_dir, ...) / create_review_http_server(change_dir, ...) | `cmd_step`, `cmd_sign`, `cmd_done`, `cmd_review_server`, `create_review_http_server`, `_check_architecture_refinement` | `03-direct-sign-server#03.1` |

### 依赖边增量

| 依赖边 | Op | 契约 | 理由 | 承载叶 |
|---|---|---|---|---|
| `plan_ir -> verdict` | `keep` | `verdict_exit` | 输出规划期校验判决规则号 | - |
| `leaf -> verdict` | `keep` | `verdict_exit` | 输出叶生命周期判决 | - |
| `witness -> verdict` | `keep` | `verdict_exit` | 输出见证三分类判决 | - |
| `comments -> verdict` | `keep` | `verdict_exit` | 输出约束注释登记判决 | - |
| `antipattern -> verdict` | `keep` | `verdict_exit` | 输出反模式覆盖与生命周期判决 | - |
| `plan_compile -> plan_ir` | `keep` | `plan_ir_review_units_api` | 读取 Plan IR v2 编译物理文档 | - |
| `plan_compile -> leaf` | `keep` | `ledger_reader` | 只读台账推导已证叶勾选态 | - |
| `plan_compile -> verdict` | `keep` | `verdict_exit` | 输出编译与防漂移判决 | - |
| `logical_view -> plan_ir` | `~ modify` | `plan_ir_review_units_api` | 读取 derive_review_units 与人话审阅焦点渲染五类 SVG 图表及图上原位批准开关 | `02-svg-diagram-view#02.1` |
| `logical_view -> leaf` | `keep` | `ledger_reader` | 只读台账染色跨波次工单 DAG 节点状态 | - |
| `logical_view -> verdict` | `keep` | `verdict_exit` | 输出视图渲染判决 | - |
| `osmp -> plan_ir` | `~ modify` | `plan_ir_review_units_api` | 在本地审阅微服务端核验全部图表决策单元确认完备性与 review_ack_digest 双凭证 | `03-direct-sign-server#03.1` |
| `osmp -> plan_compile` | `keep` | `plan_compiler_api` | 签字与步进时触发单向编译与防漂移校验 | - |
| `osmp -> logical_view` | `~ modify` | `logical_view_svg_renderer` | 在 osmp review 内存态注入一次性会话令牌提供一键直签页，并在 osmp step 复用绝对路径命令构造 | `03-direct-sign-server#03.1` |
| `osmp -> antipattern` | `~ modify` | `antipattern_diagnose` | 对缺失焦点确认或非法审阅会话令牌输出 R42 四要素处方诊断 | `03-direct-sign-server#03.1` |
| `osmp -> comments` | `keep` | `comments_gate` | 交单与收尾期校验约束性注释见证 | - |
| `osmp -> witness` | `keep` | `witness_gate` | 签字后校验承诺见证分类闭合 | - |
| `osmp -> leaf` | `keep` | `ledger_reader` | 触发叶级运行器核验与落账 | - |
| `osmp -> verdict` | `keep` | `verdict_exit` | 输出步进、直签服务与围栏判决 | - |

### 状态主权表（Authority / Projection）

| 状态ID | 类型 | Op | 载体 | 承载模块 | derived_from | invalidated_by | rebuilt_by | 承载叶 |
|---|---|---|---|---|---|---|---|---|
| `plan_source` | `authority` | `keep` | `openspec/changes/<top>/plan.json` | `plan_ir` | - | - | - | - |
| `sign_lock` | `authority` | `~ modify` | `openspec/changes/<top>/.osmp/plan.lock.json` | `osmp` | - | - | - | `03-direct-sign-server#03.1` |
| `execution_ledger` | `authority` | `keep` | `openspec/changes/<top>/acceptance/ledger.tsv` | `leaf` | - | - | - | - |
| `logical_plan_html` | `projection` | `~ modify` | `openspec/changes/<top>/LOGICAL_PLAN.html` | `logical_view` | plan_source + sign_lock + execution_ledger | lock_status_of 检测到 plan.json 语义变更、签字锁更新或新叶落账 | render_html 重绘五类 SVG 图表、原位点批面板与绝对路径命令 | `02-svg-diagram-view#02.1` |
| `physical_openspec_docs` | `projection` | `keep` | `proposal.md + design.md + tasks.md + specs/*/spec.md + claims.tsv + derived.tsv` | `plan_compile` | plan_source + execution_ledger | check_drift 检测到 plan.json 变更或台账已证叶集合变化 | compile_change 单向确定性重编物理四件套 | - |

## 核心逻辑增量（时序分叉与状态机异常三态）

#### 时序分叉 SEQ-DIAGRAM-INPLACE-SIGN：人类看图原位点批与双模一键直签交互流水线分叉对比

- **参与者**：Omega、osmp、logical_view、HumanReviewer | **等价性**：`behavioral_change` | **承载叶**：`01-review-units-ir#01.1`, `02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1`
- **共享前置（shared_prefix）**：`Omega -> osmp`: 调用 osmp step 编译计划真源并进入 S5_HUMAN_CHECKPOINT 法定停点
- **分叉点（divergence_point）**：人类审阅表达介质、原位批准交互与签字命令执行链路

| 维度 | 变更前（Before） | 变更后（After） |
|---|---|---|
| 守卫条件 | 旧版在视图顶部堆砌 20+ 条机器序列化 key=val 文字墙，时序与状态机有表无图，且硬编码相对路径命令 | 新版渲染五类零 CDN 原生 SVG 并将批准开关原位挂载于各图右上角，提供 osmp review 一键直签与绝对路径静态回退 |
| 控制流分支 | `logical_view -> HumanReviewer`: 展示 owner=... \| failure_post(disk=...) 键值清单与文字大表，暴露相对路径 bash scripts/validate.sh 命令（审阅者被迫读大量序列化文字并上下翻页找图，且在业务仓粘贴相对路径命令直接报错）；`HumanReviewer -> osmp`: 手动切终端定位技能安装目录、修正变更绝对路径后手敲 osmp sign（file:// 下无剪贴板兼容回退，亦无网页原位一键落锁能力） | `logical_view -> HumanReviewer`: 渲染 ADR 对比、分层架构与圆柱真源派生、时序泳道分叉、状态机三色胶囊、跨波次工单依赖五类 SVG 及图上原位点批开关（顶部浮动导航条一键跳未批图表，彻底消除独立 key=val 文字墙）；`HumanReviewer -> osmp`: 全批后在 osmp review 页面点击「一键批准签字」（POST /api/sign 校验一次性令牌与全部图表单元），或离线一键复制 shlex 绝对路径直跑命令 / Agent 回执（在线一键落锁并实时置绿 SIGNED；离线复制任意目录直跑零报错，R42 主动审阅硬门零退化） |

- **共享收尾（shared_suffix）**：`osmp -> Omega`: 校验首日症状锚为红后写入 .osmp/plan.lock.json（semantic_sha256 + ack_digest + symptom_ast）并刷新 SIGNED 视图

#### 状态机 SM-REVIEW-SERVER-AND-LOCK：图表化原位审阅与双模直签状态机

- **状态集**：`UNSIGNED_RENDERED`, `LIVE_REVIEW_SERVING`, `ALL_UNITS_APPROVED`, `SIGNED_LOCKED`
- **不变量**：
  - □ 静态磁盘 LOGICAL_PLAN.html 零外部 CDN 且永不落盘会话 CSRF 令牌
  - □ ∀ checkpoint ∈ derive_review_checkpoints(plan): ∃! unit ∈ derive_review_units(plan) 使 checkpoint ∈ unit.checkpoints
  - □ 未确认全部图表决策单元或会话令牌失配时，/api/sign 与 osmp sign 均拒绝写入 plan.lock.json（✗R42）
  - □ 任意提示命令均绑定经 shlex.quote 转义的真实 validate.sh 与 change_dir 绝对路径，零占位符、零工作目录假设

| 转移 | 状态迁移 | 事件 / 守卫 / 动作 | 异常后置 disk | 异常后置 memory | 异常后置 retry | 承载叶 |
|---|---|---|---|---|---|---|
| `T-RENDER-SVG-UNITS` (`+ add`) | `UNSIGNED_RENDERED -> LIVE_REVIEW_SERVING` | `osmp review <change-dir>` / plan.json 通过 validate_plan ∧ 仅绑定 127.0.0.1 回环地址并生成一次性随机令牌 / 启动标准库 HTTP 微服务端并在内存响应中注入会话配置，渲染五类 SVG 与原位批准开关 | 不写入任何临时会话文件或 state.json，磁盘 LOGICAL_PLAN.html 保持纯净静态态 | 端口或计划校验失败立即关闭 socket 并释放进程退出（exit≠0） | 修复 plan.json 或重新自动分配空闲回环端口后重跑幂等启动 | `02-svg-diagram-view#02.1`, `03-direct-sign-server#03.1` |
| `T-HTTP-DIRECT-SIGN` (`+ add`) | `LIVE_REVIEW_SERVING -> SIGNED_LOCKED` | `POST /api/sign` / X-OSMP-Token/body.token 匹配会话令牌 ∧ approved_units 覆盖 100% derive_review_units ∧ sha256/ack 双凭证匹配 ∧ 首日红锚为红 / 调用 cmd_sign 原子写入 .osmp/plan.lock.json、重编物理产物与 SIGNED 视图并返回 200 JSON 置绿前端横幅 | 令牌非法、漏批任一图表或首日锚未红均拒绝创建/修改 plan.lock.json | 保持当前回环审阅会话存活并返回 400/403 R42/R33 四要素诊断 JSON | 在页面补批剩余未审图表单元或补齐首日红锚后再次点击一键批准签字即幂等成功 | `01-review-units-ir#01.1`, `03-direct-sign-server#03.1` |
| `T-STATIC-FALLBACK-SIGN` (`~ modify`) | `UNSIGNED_RENDERED -> ALL_UNITS_APPROVED` | `file:// 离线打开勾选全部图表右上角原位批准开关` / checked_units == total_units ∧ total_units > 0 / 前端即时解锁绑定真实绝对路径的 osmp sign --sha256 --ack 命令与 Agent 批准回执，启用兼容剪贴板一键复制 | 纯前端内存态交互，未执行命令前不触碰磁盘 | 尚余未批图表时保持 --ack 掩码锁定并高亮跳转待批图表 | 复制解锁后的绝对路径命令在任意终端目录粘贴直跑或发给 Agent 代跑即可落锁进入 SIGNED_LOCKED | `01-review-units-ir#01.1`, `02-svg-diagram-view#02.1` |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-review-units-ir | 升级 scripts/plan_ir.py 消除 key=val 机器拼接表述，为每条审阅焦点生成人话决策摘要与 unit_id，并新增 derive_review_units 按 ADR、架构与状态主权、时序分叉、状态机导出图上原位审阅单元，保持 review_ack_digest 100% 增量绑定 | 无 | 02-svg-diagram-view、03-direct-sign-server | plan_ir.derive_review_checkpoints(plan) -> list[dict]（含 unit_id 与无 key=val 机器串的人话 title/detail）/ plan_ir.derive_review_units(plan) -> list[dict]（每项含 unit_id, kind, view_id, target_id, title, impact_hint, high_risk, checkpoint_ids, checkpoints, leaves）/ plan_ir.review_ack_digest(plan) -> str | 禁止输出 owner=、derived_from=、failure_post(disk= 等机器序列化键值拼串，禁止遗漏任何非 keep 增量脱离 review_ack_digest，禁止反向导入 logical_view/osmp/plan_compile |
| 02-svg-diagram-view | 升级 scripts/logical_view.py 实现 ADR 对比流图、分层拓扑+圆柱真源派生架构图、时序泳道分叉图、状态机转移弧+三色胶囊图、跨波次工单依赖 DAG 五类 SVG，将批准开关原位挂载于各图右上角并配浮动进度跳转条，输出 shlex 绝对路径直跑命令、file:// 剪贴板回退、Agent 回执与 POST /api/sign 一键直签交互 | 01-review-units-ir#01.1 | 04-docs-and-bootstrap | logical_view.render_html(change_dir, output_path=None) / logical_view.build_cli_commands(change_dir, sha, ack_token) / window.__OSMP_LIVE_REVIEW__ -> POST /api/sign {token, sha256, ack, approved_units} | 禁止引入任何外部 CDN 脚本/字体/样式，禁止使用 emoji 字符，禁止把会话令牌写入磁盘静态 HTML，禁止反向导入 osmp 或 plan_compile |
| 03-direct-sign-server | 在 scripts/osmp.py 新增 osmp review <change-dir> 回环微服务端（GET / 内存注入令牌、GET /api/status、POST /api/sign 校验令牌与 100% 图表单元确认后调用 cmd_sign 落锁），更新 cmd_step 输出绑定真实绝对路径的 osmp review 与掩码签字命令，并完成 osmp:审阅会话令牌非法 在 antipattern/registry.tsv/rules.tsv 的闭合登记 | 01-review-units-ir#01.1 | 04-docs-and-bootstrap | osmp.cmd_review_server(change_dir, repo_root=None, host='127.0.0.1', port=0, open_browser=True, once=False) / osmp.create_review_http_server(change_dir, repo_root=None, host='127.0.0.1', port=0, once=False) -> (server, token, url) | 禁止监听非 127.0.0.1/localhost 外部网卡，禁止在 osmp step 终端输出中泄露 --ack 明文（✗R42），禁止创建 state.json 或在磁盘 HTML 残留会话令牌，禁止漏登记任何 verdict fail 规则号 |
| 04-docs-and-bootstrap | 更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 osmp review 一键直签、绝对路径双模回退及五类 SVG 图上原位点批协议，扩充 tests/test_docs_wiring.py 正负锚并验证四条端到端直译症状锚全绿 | 02-svg-diagram-view#02.1、03-direct-sign-server#03.1 | 无 | SKILL.md / apply-orchestration.md / review-checklist.md / scripts/validate.sh | 禁止破坏既有 C26/C36/C41 文档接线必检标记，禁止篡改首日锁定的 tests/test_diagram_review_direct.py 症状锚 AST（✗R38） |

## D3 波次表

| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |
|---|---|---|---|
| W1 | 01-review-units-ir#01.1 | 拓扑波次自动推导与触碰集合单 | S5 主动审阅 --ack 签字与首日红在档 |
| W2 | 02-svg-diagram-view#02.1 ∥ 03-direct-sign-server#03.1 | 拓扑波次自动推导与触碰集合单 | W1 前置叶完成落账 |
| W3 | 04-docs-and-bootstrap#04.1 | 拓扑波次自动推导与触碰集合单 | W2 前置叶完成落账 |

## D4 合并规则

### 叶级精确写面

- `01-review-units-ir#01.1`：`scripts/plan_ir.py`, `tests/test_plan_ir.py`
- `02-svg-diagram-view#02.1`：`scripts/logical_view.py`, `tests/test_logical_view.py`
- `03-direct-sign-server#03.1`：`scripts/osmp.py`, `scripts/antipattern.py`, `scripts/rules.tsv`, `references/anti-patterns/registry.tsv`, `tests/test_osmp_stepper.py`, `tests/test_antipattern.py`
- `04-docs-and-bootstrap#04.1`：`SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `scripts/validate.sh`, `tests/test_docs_wiring.py`

### 架构禁止依赖边

- 禁止依赖边 `plan_ir -> osmp`：底层真源 IR 严禁反向导入顶层步进与微服务端
- 禁止依赖边 `plan_ir -> plan_compile`：底层真源 IR 严禁反向导入物理层编译器
- 禁止依赖边 `plan_ir -> logical_view`：底层真源 IR 严禁反向导入 SVG HTML 渲染层
- 禁止依赖边 `plan_compile -> osmp`：编译器严禁反向导入顶层步进门面
- 禁止依赖边 `plan_compile -> logical_view`：物理编译器与 HTML 视图层正交隔离，禁止互相导入
- 禁止依赖边 `logical_view -> osmp`：HTML 渲染层严禁反向导入顶层步进与 HTTP 服务端
- 禁止依赖边 `logical_view -> plan_compile`：HTML 视图层只读 Plan IR 与台账，禁止导入物理编译器
- 禁止依赖边 `antipattern -> osmp`：反模式诊断底座严禁反向导入顶层步进门面

## D5 三级验收

- 一级直译症状锚：`python3 -m unittest tests.test_diagram_review_direct -v`（首日红日志 `acceptance/red/diagram-review-day1.log`）
- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合
- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账

## 约束

- [C42] (MUST, witness=test) 人话化审阅表述导出、图表认知决策单元聚合与 100% 增量 --ack 摘要闭合：当 从 v2 Plan IR 导出 derive_review_checkpoints、derive_review_units 与 review_ack_digest，则 彻底消除 owner=... | derived_from=- 与 failure_post(disk=...) 机器键值拼接，输出面向人类决策的通顺中文表述与 unit_id 归属，按 ADR、架构与状态主权、时序分叉、状态机聚合导出图表审阅单元且 100% 覆盖底层非 keep 增量参与 review_ack_digest 计算
- [C43] (MUST, witness=test) 五类零 CDN 原生 SVG 工程图、图上原位点批进度导航与绝对路径双模签字台：当 从 v2 Plan IR 渲染离线自包含 LOGICAL_PLAN.html，则 零外部 CDN 渲染 ADR 方案对比流图、分层拓扑+圆柱真源派生架构图、参与者泳道时序分叉图、有向转移弧+三色胶囊状态机图、跨波次前置连线工单 DAG 五类原生 SVG，取消独立键值文字墙改为各图右上角原位批准开关与浮动进度跳转条，并输出 shlex 转义真实绝对路径命令、file:// 剪贴板回退、Agent 回执及微服务端一键直签按钮
- [C44] (MUST, witness=test) 127.0.0.1 会话令牌审阅微服务端一键直签、绝对路径步进指引与 R42 全单元确认门控：当 运行 osmp step 或启动 osmp review 本地审阅微服务端调用 /api/sign，则 osmp step 输出绑定真实绝对路径的 osmp review 与掩码签字命令（不泄露 --ack 明文），osmp review 仅绑定 127.0.0.1 并在内存注入一次性令牌，/api/sign 严格拦截缺失/错误令牌（osmp:审阅会话令牌非法）与未全选图表单元（osmp:审阅焦点未确认，R42），全确认后直调 cmd_sign 写入 plan.lock.json 并通过 checkcov 与 antipattern coverage
- [C45] (MUST, witness=test) 技能文档四件套接线图表原位审阅与双模直签协议及本变更五图自举闭合：当 检查 SKILL.md、apply-orchestration.md、review-checklist.md、scripts/validate.sh 与本变更自举产物，则 完整写明 osmp review 本地一键直签与静态绝对路径双模签字协议、五类原生 SVG 图表与图上原位点批审阅规范，保持 C26/C36/C41 兼容，重绘本变更五图 LOGICAL_PLAN.html 并通过四条端到端直译症状锚
