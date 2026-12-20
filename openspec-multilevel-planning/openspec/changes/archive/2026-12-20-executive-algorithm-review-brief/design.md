# Design: executive-algorithm-review-brief

## D1 症状与修法

| 症状编号 | 用户原话 | 修法路径 | 承载叶 |
|---|---|---|---|
| P1 | logical plan的审阅难度还是很大，你review当前实现，是否和最开始讨论的预期还存在偏差，是否有没正确完善细化的设计 | ADR-1: 在计划契约中增设高层设计简报结构（覆盖背景目标、概念架构导览、核心算法机理卡与关键取舍），由校验器强制拦截源码路径后缀、函数参数返回值签名、机器键值拼接与叶编号混入并卡控单块字数上限；当读取未声明该结构的历史计划时，由投影层自动剥离编码噪音合成四幕简报。；ADR-2: 将每项核心算法或核心控制流渲染为左侧三至六步精炼机理卡（固定覆盖输入前提、核心判据或状态分支、边界与正确性不变量）与右侧常驻流程、时序或状态分叉图左右同屏并排；移除引导栏内导致竖排碎裂的三列宽表与内部字段名前缀，控制概念节点数量与短名宽度确保并排净空。；ADR-3: 主视口自上而下固定为背景目标、高层架构全景、核心算法与关键机制、关键方案取舍单张满宽表四幕，令顶栏胶囊与键盘步进顺序同页面流向严格一致；未修改背景模块仅在图中弱化展示而不列文字表，端口签名、符号、波次工单与全量代码差异统一收进页尾唯一默认折叠附录；隐藏冗余追问入口，取消点击图节点强制弹窗劫持，补齐批注草稿单条编辑与删除回退。 | `01-brief-ir-schema#01.1`, `02-four-act-view#02.1`, `03-docs-checkcov-e2e#03.1` |
| P2 | 还是有很多字，很多的技术细节名词，全部铺开非常难审阅。这个阶段应该是让人能够充分审阅高层设计，理解变更背景、技术概要和目标，不做细节评估 | ADR-1: 在计划契约中增设高层设计简报结构（覆盖背景目标、概念架构导览、核心算法机理卡与关键取舍），由校验器强制拦截源码路径后缀、函数参数返回值签名、机器键值拼接与叶编号混入并卡控单块字数上限；当读取未声明该结构的历史计划时，由投影层自动剥离编码噪音合成四幕简报。；ADR-2: 将每项核心算法或核心控制流渲染为左侧三至六步精炼机理卡（固定覆盖输入前提、核心判据或状态分支、边界与正确性不变量）与右侧常驻流程、时序或状态分叉图左右同屏并排；移除引导栏内导致竖排碎裂的三列宽表与内部字段名前缀，控制概念节点数量与短名宽度确保并排净空。；ADR-3: 主视口自上而下固定为背景目标、高层架构全景、核心算法与关键机制、关键方案取舍单张满宽表四幕，令顶栏胶囊与键盘步进顺序同页面流向严格一致；未修改背景模块仅在图中弱化展示而不列文字表，端口签名、符号、波次工单与全量代码差异统一收进页尾唯一默认折叠附录；隐藏冗余追问入口，取消点击图节点强制弹窗劫持，补齐批注草稿单条编辑与删除回退。 | `01-brief-ir-schema#01.1`, `02-four-act-view#02.1`, `03-docs-checkcov-e2e#03.1` |
| P3 | ok，当然核心算法也需要披露，因为一些关键实现细节是重要的。编码是不重要的；都同意 | ADR-1: 在计划契约中增设高层设计简报结构（覆盖背景目标、概念架构导览、核心算法机理卡与关键取舍），由校验器强制拦截源码路径后缀、函数参数返回值签名、机器键值拼接与叶编号混入并卡控单块字数上限；当读取未声明该结构的历史计划时，由投影层自动剥离编码噪音合成四幕简报。；ADR-2: 将每项核心算法或核心控制流渲染为左侧三至六步精炼机理卡（固定覆盖输入前提、核心判据或状态分支、边界与正确性不变量）与右侧常驻流程、时序或状态分叉图左右同屏并排；移除引导栏内导致竖排碎裂的三列宽表与内部字段名前缀，控制概念节点数量与短名宽度确保并排净空。；ADR-3: 主视口自上而下固定为背景目标、高层架构全景、核心算法与关键机制、关键方案取舍单张满宽表四幕，令顶栏胶囊与键盘步进顺序同页面流向严格一致；未修改背景模块仅在图中弱化展示而不列文字表，端口签名、符号、波次工单与全量代码差异统一收进页尾唯一默认折叠附录；隐藏冗余追问入口，取消点击图节点强制弹窗劫持，补齐批注草稿单条编辑与删除回退。 | `01-brief-ir-schema#01.1`, `02-four-act-view#02.1`, `03-docs-checkcov-e2e#03.1` |

## ADR 架构决策记录

### ADR-1：规划源头物理分层：高层设计简报与机器围栏契约分离，辅以静态反编码噪音硬门与旧计划自动净化投影（高风险）

- **决策**：在计划契约中增设高层设计简报结构（覆盖背景目标、概念架构导览、核心算法机理卡与关键取舍），由校验器强制拦截源码路径后缀、函数参数返回值签名、机器键值拼接与叶编号混入并卡控单块字数上限；当读取未声明该结构的历史计划时，由投影层自动剥离编码噪音合成四幕简报。
- **否决备选方案**：不调整计划源头结构，仅在网页渲染阶段对既有长字段做正则截断（否决理由：源头未区分人类审阅语言与机器校验契约时，智能体仍会把内部符号和路径塞入描述，仅靠事后正则无法凭空提炼高质量背景概括与算法不变量。）
- **权衡**：智能体编写新计划时需额外提炼简明高层简报与核心算法三要素，但彻底阻断编译器中间表示直接倾倒至人类审阅主视口。
- **承载叶**：`01-brief-ir-schema#01.1`

### ADR-2：核心算法三要素机理卡 + 常驻流程分叉图左右同屏并排披露，零具体语言代码与窄栏挤表（高风险）

- **决策**：将每项核心算法或核心控制流渲染为左侧三至六步精炼机理卡（固定覆盖输入前提、核心判据或状态分支、边界与正确性不变量）与右侧常驻流程、时序或状态分叉图左右同屏并排；移除引导栏内导致竖排碎裂的三列宽表与内部字段名前缀，控制概念节点数量与短名宽度确保并排净空。
- **否决备选方案**：在主视口直接铺开伪代码块、源码片段或异常后置三态键值矩阵（否决理由：代码片段与三态键值大表会迅速推高页面屏数与阅读心智负担，掩盖真正决定成败的算法判据和系统不变量。）
- **权衡**：异常三态明细矩阵与原始分叉对照表退居底部折叠附录按需查阅，主视口专注传达核心机制因果与关键分支。
- **承载叶**：`01-brief-ir-schema#01.1`, `02-four-act-view#02.1`

### ADR-3：主视口收敛为单轴同序四幕 + 唯一默认折叠底层契约附录 + 单一闭环原位批注交互（高风险）

- **决策**：主视口自上而下固定为背景目标、高层架构全景、核心算法与关键机制、关键方案取舍单张满宽表四幕，令顶栏胶囊与键盘步进顺序同页面流向严格一致；未修改背景模块仅在图中弱化展示而不列文字表，端口签名、符号、波次工单与全量代码差异统一收进页尾唯一默认折叠附录；隐藏冗余追问入口，取消点击图节点强制弹窗劫持，补齐批注草稿单条编辑与删除回退。
- **否决备选方案**：继续在主视口默认展开波次工单泳道、每个决策独立大面板以及全部未修改模块属性表（否决理由：工单叶号、文件写面与数十行保留模块属性属于执行编排与编码账目，在高层设计拍板阶段默认展开会稀释核心风险注意力并撑爆页面高度。）
- **权衡**：查看具体函数签名、工单排期或代码差异需多点击一次展开页尾附录或使用页面搜索自动定位，换取默认两至三点五屏内极高信噪比的高层审阅体验。
- **承载叶**：`02-four-act-view#02.1`, `03-docs-checkcov-e2e#03.1`

## 架构组件端口与状态主权增量

- **strict_edges**：开启（闭合拓扑拦截未声明跨模块暗边）

### 模块与端口增量

| 模块 (Op) | 路径前缀 | 端口 (Op / Breaking) | 签名 | 公开符号 | 承载叶 |
|---|---|---|---|---|---|
| `verdict` (`keep`) | `scripts/verdict.py` | `verdict_exit` (`keep`, compat) | fail(lines, msg, rule) -> int / ok(lines, msg, rule) -> int | `fail`, `ok` | - |
| `leaf` (`keep`) | `scripts/leaf.py` | `ledger_reader` (`keep`, compat) | read_ledger(change_dir) -> list | `read_ledger` | - |
| `witness` (`keep`) | `scripts/witness.py` | `witness_gate` (`keep`, compat) | check_change(change_dir) -> tuple[int, list[str]] | `check_change` | - |
| `comments` (`keep`) | `scripts/comments.py` | `comments_gate` (`keep`, compat) | check_change(change_dir, root=None, files=None) -> tuple[int, list[str]] | `check_change` | - |
| `plan_ir` (`~ modify`) | `scripts/plan_ir.py` | `plan_ir_projection_and_envelope_api` (`~ modify`, compat) | strip_coding_noise(text) -> str / build_executive_brief_projection(plan) -> dict / build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict | `load_plan`, `validate_plan`, `semantic_hash`, `derive_review_checkpoints`, `derive_review_units`, `review_ack_digest`, `safe_archify_id`, `compute_truth_envelope`, `strip_coding_noise`, `build_executive_brief_projection`, `build_canonical_review_projection` | `01-brief-ir-schema#01.1` |
| `plan_compile` (`keep`) | `scripts/plan_compile.py` | `plan_compiler_api` (`keep`, compat) | compile_change(change_dir, repo_root=None) -> tuple / check_drift(change_dir) -> tuple | `compile_change`, `check_drift` | - |
| `logical_view` (`~ modify`) | `scripts/logical_view.py` | `archify_console_compiler_api` (`~ modify`, compat) | resolve_archify_cli() -> tuple / render_html(change_dir, output_path=None) -> tuple / check_view_drift(change_dir) -> tuple / build_cli_commands(change_dir, sha, ack_token) -> dict | `resolve_archify_cli`, `render_html`, `check_view_drift`, `compute_work_orders`, `ready_work_orders`, `batch_by_wave_concurrency`, `lock_status_of`, `build_cli_commands`, `normalize_touch`, `group_touch_components` | `02-four-act-view#02.1` |
| `ephemeral_engine` (`keep`) | `scripts/ephemeral_engine.py` | `ephemeral_v3_feedback_and_ruling_api` (`keep`, compat) | derive_v3_step_state(change_dir, repo_root=None) -> tuple / sign_v3(change_dir, given_sha, given_ack, repo_root=None) -> tuple / apply_rulings(change_dir, rulings_input, repo_root=None) -> tuple | `derive_v3_step_state`, `sign_v3`, `done_v3`, `cmd_probe`, `cmd_synth`, `apply_rulings`, `cmd_rule`, `cmd_fold`, `compute_cand_tree_sha256` | - |
| `antipattern` (`keep`) | `scripts/antipattern.py` | `antipattern_diagnose` (`keep`, compat) | diagnose_lines(verdict_lines) -> list[str] / check_coverage(...) -> tuple | `diagnose_lines`, `check_coverage`, `report` | - |
| `osmp` (`keep`) | `scripts/osmp.py` | `osmp_cas_review_and_feedback_api` (`keep`, compat) | cmd_step(change_dir, ...) / cmd_sign(change_dir, ...) / cmd_feedback(change_dir, feedback_input, ...) / create_review_http_server(change_dir, ...) | `cmd_step`, `cmd_sign`, `cmd_feedback`, `cmd_done`, `cmd_review_server`, `create_review_http_server`, `active_feedback_of` | - |

### 依赖边增量

| 依赖边 | Op | 契约 | 理由 | 承载叶 |
|---|---|---|---|---|
| `plan_ir -> verdict` | `~ modify` | `verdict_exit` | 输出高层简报字数失格、核心算法披露缺失与高层混入编码噪音三条规划期硬门判决 | `01-brief-ir-schema#01.1` |
| `leaf -> verdict` | `keep` | `verdict_exit` | 输出叶生命周期判决 | - |
| `witness -> verdict` | `keep` | `verdict_exit` | 输出承诺见证三分类判决 | - |
| `comments -> verdict` | `keep` | `verdict_exit` | 输出约束性注释登记判决 | - |
| `antipattern -> verdict` | `keep` | `verdict_exit` | 输出反模式覆盖与生命周期判决 | - |
| `plan_compile -> plan_ir` | `keep` | `plan_ir_projection_and_envelope_api` | 读取计划真源编译物理四件套 | - |
| `plan_compile -> leaf` | `keep` | `ledger_reader` | 只读台账推导已证叶勾选态 | - |
| `plan_compile -> verdict` | `keep` | `verdict_exit` | 输出编译与防漂移判决 | - |
| `logical_view -> plan_ir` | `~ modify` | `plan_ir_projection_and_envelope_api` | 消费四幕高层设计简报投影、紧凑概念拓扑与核心算法机理步骤单向编译审阅台与折叠契约附录 | `02-four-act-view#02.1` |
| `logical_view -> leaf` | `keep` | `ledger_reader` | 只读台账计算附录内并发波次工单状态 | - |
| `logical_view -> verdict` | `keep` | `verdict_exit` | 输出视图编译与依赖校验判决 | - |
| `ephemeral_engine -> plan_ir` | `keep` | `plan_ir_projection_and_envelope_api` | 校验计划语义哈希与真源信封一致性 | - |
| `ephemeral_engine -> logical_view` | `keep` | `archify_console_compiler_api` | 读取锁状态与重绘审阅视图 | - |
| `ephemeral_engine -> verdict` | `keep` | `verdict_exit` | 输出沙箱与反例裁决判决 | - |
| `osmp -> plan_ir` | `keep` | `plan_ir_projection_and_envelope_api` | 核验真源信封与审阅单元确认集合 | - |
| `osmp -> plan_compile` | `keep` | `plan_compiler_api` | 触发物理四件套编译与防漂移门禁 | - |
| `osmp -> logical_view` | `keep` | `archify_console_compiler_api` | 渲染四幕审阅控制台并提供本地会话直签服务 | - |
| `osmp -> ephemeral_engine` | `keep` | `ephemeral_v3_feedback_and_ruling_api` | 路由双树对抗与裁决动作 | - |
| `osmp -> antipattern` | `keep` | `antipattern_diagnose` | 富化门禁失败四要素处方诊断 | - |
| `osmp -> comments` | `keep` | `comments_gate` | 校验源码约束性注释见证 | - |
| `osmp -> witness` | `keep` | `witness_gate` | 校验承诺见证三分类闭合 | - |
| `osmp -> leaf` | `keep` | `ledger_reader` | 触发叶运行器验证与台账写入 | - |
| `osmp -> verdict` | `keep` | `verdict_exit` | 输出顶层门控判决 | - |

### 状态主权表（Authority / Projection）

| 状态ID | 类型 | Op | 载体 | 承载模块 | derived_from | invalidated_by | rebuilt_by | 承载叶 |
|---|---|---|---|---|---|---|---|---|
| `plan_source` | `authority` | `~ modify` | `openspec/changes/<top>/plan.json` | `plan_ir` | - | - | - | `01-brief-ir-schema#01.1` |
| `sign_lock` | `authority` | `keep` | `openspec/changes/<top>/.osmp/plan.lock.json` | `osmp` | - | - | - | - |
| `feedback_receipt` | `authority` | `keep` | `openspec/changes/<top>/.osmp/feedback.json` | `osmp` | - | - | - | - |
| `execution_ledger` | `authority` | `keep` | `openspec/changes/<top>/acceptance/ledger.tsv` | `leaf` | - | - | - | - |
| `logical_plan_html` | `projection` | `~ modify` | `openspec/changes/<top>/LOGICAL_PLAN.html` | `logical_view` | plan_source + sign_lock + feedback_receipt + execution_ledger | 真源信封任一指纹变化、高层简报内容演进或视图清单失配 | 单向编译四幕高层与核心算法主视口并注入唯一默认折叠底层契约附录 | `02-four-act-view#02.1` |
| `architecture_delta_html` | `projection` | `keep` | `openspec/changes/<top>/.osmp/archify/ARCHITECTURE_DELTA.html` | `logical_view` | plan_source | 架构模块、端口或契约边语义哈希变化 | 单向原子重编全图架构前后三态对照抽屉 | - |
| `physical_openspec_docs` | `projection` | `keep` | `proposal.md + design.md + tasks.md + specs/*/spec.md + claims.tsv + derived.tsv` | `plan_compile` | plan_source + execution_ledger | 计划真源语义变化或已证叶集合更新 | 单向确定性重编物理四件套 | - |

## 核心逻辑增量（时序分叉与状态机异常三态）

#### 时序分叉 SEQ-FOUR-ACT-EXECUTIVE-ALGORITHM-PROJECTION：高层设计简报静态去噪、四幕左右同屏并排投影与底层编码契约折叠收底分叉机制

- **参与者**：PlanAuthor、plan_ir、logical_view、archify、HumanReviewer | **等价性**：`behavioral_change` | **承载叶**：`01-brief-ir-schema#01.1`, `02-four-act-view#02.1`
- **共享前置（shared_prefix）**：`PlanAuthor -> plan_ir`: 提交计划契约与高层设计简报
- **分叉点（divergence_point）**：规划期表达分层门控与网页主视口信息披露粒度

| 维度 | 变更前（Before） | 变更后（After） |
|---|---|---|
| 守卫条件 | 旧版将给机器门禁校验的路径、函数签名、保留模块属性表、工单叶号与两百余屏代码差异全部平铺至主视口，且导览栏混入宽表导致左右并排崩塌与焦点反向乱跳 | 源头校验高层简报字数预算、核心算法三要素与零编码噪音（旧计划自动去噪合成），主视口仅渲染同序四幕并保证图表左右同屏常驻，全部底层契约与代码差异收进唯一默认折叠附录 |
| 控制流分支 | `logical_view -> HumanReviewer`: 平铺键值大表与两百屏代码切片（整页长达两百余屏，架构图滚出视口导致步进聚光失明） | `plan_ir -> logical_view`: 静态去噪并导出紧凑拓扑与算法三要素（历史旧计划自动经编码噪音剥离器合成为四幕简报投影）；`logical_view -> archify`: 编译四幕左右并排画布与折叠契约附录（顶栏胶囊与键盘步进严格对齐四幕自上而下阅读流）；`archify -> HumanReviewer`: 三屏内审阅高层设计与算法并原位拍板（按需展开附录或页面全文检索即可零截断核查底层契约与真实代码差异） |

- **共享收尾（shared_suffix）**：`HumanReviewer -> plan_ir`: 核签落锁或写入无状态返工批注

#### 状态机 SM-BRIEF-GATE-AND-CRITIQUE-DRAFT-LIFECYCLE：高层简报静态门控与原位批注草稿增删回退状态机

- **状态集**：`BRIEF_VALIDATING`, `BRIEF_REJECTED`, `FOUR_ACT_READY_TO_SIGN`, `DRAFT_CRITIQUE_ACTIVE`, `FEEDBACK_PERSISTED`, `SIGNED_LOCKED`
- **不变量**：
  - 主视口可见区域始终保持零编码路径、零函数参数签名与零机器键值墙
  - 本地批注草稿删空后必无条件回退至可核签态，且磁盘锁与批注文件在点击提交前保持零副作用

| 转移 | 状态迁移 | 事件 / 守卫 / 动作 | 异常后置 disk | 异常后置 memory | 异常后置 retry | 承载叶 |
|---|---|---|---|---|---|---|
| `T-BRIEF-STATIC-GATE` (`+ add`) | `BRIEF_VALIDATING -> FOUR_ACT_READY_TO_SIGN` | `执行规划静态校验与四幕视图编译` / 高层简报各块字数未超限 ∧ 核心算法完整披露输入前提/核心判据/正确性不变量三要素 ∧ 零路径签名键值叶号噪音 ∧ 四幕单元双射闭合 / 原子产出四幕同屏并排审阅台与默认折叠的底层契约附录 | 任一简报预算、算法三要素或反编码噪音校验失败时拒绝改写既有审阅网页与编译清单 | 返回精确规则号（plan:高层简报失格 / plan:核心算法披露缺失 / plan:高层混入编码噪音）与四要素处方诊断 | 剔除混入高层字段的编码符号并补齐核心算法三要素后重跑即幂等通过 | `01-brief-ir-schema#01.1`, `02-four-act-view#02.1` |
| `T-DRAFT-NOTE-ADD` (`+ add`) | `FOUR_ACT_READY_TO_SIGN -> DRAFT_CRITIQUE_ACTIVE` | `通过单一批注按钮、快捷键或划词新增批注草稿` / 批注正文非空 ∧ 点击图节点保持原生聚光检视而不误弹批注框 / 在对应四幕单元或取舍行内展示带编辑与删除按钮的批注草稿胶囊，主按钮切换为琥珀色提交返工批注态 | 草稿仅存于按真源哈希隔离的本地存储，未点击提交前零磁盘副作用 | 空白草稿不入列，既有勾选进度与其余草稿保持无损 | 可随时点击编辑修正措辞或继续补充多条草稿 | `02-four-act-view#02.1` |
| `T-DRAFT-NOTE-DELETE-REVERT` (`+ add`) | `DRAFT_CRITIQUE_ACTIVE -> FOUR_ACT_READY_TO_SIGN` | `点击单条批注草稿右侧删除按钮清空最后一条草稿` / 当前本地草稿列表归零 ∧ 磁盘无同哈希未决批注文件 / 即时更新本地存储与单元高亮计数，底栏主按钮自动回退为核签锁定计划态 | 不触碰磁盘锁文件或批注文件 | 仅移除目标草稿项，保留已勾选的四幕确认状态 | 删除操作幂等，重新勾选全部单元即可直接提交签字 | `02-four-act-view#02.1` |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-brief-ir-schema | 在 scripts/plan_ir.py 实现 strip_coding_noise、build_executive_brief_projection 与 design_brief 规划期校验门（plan:高层简报失格、plan:核心算法披露缺失、plan:高层混入编码噪音），打通显式简报的 semantic_hash / review_ack_digest / derive_review_units 联动以及历史计划零漂移自动净化四幕投影，并消除概念拓扑组件中的机器 key=value 拼接墙 | 无 | 02-four-act-view | plan_ir.strip_coding_noise(text: str) -> str / plan_ir.build_executive_brief_projection(plan: dict) -> dict / plan_ir.build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict | 禁止在 plan_ir 中导入 osmp/logical_view/plan_compile，禁止改动未声明 design_brief 的历史计划 semantic_hash 或 review_ack_digest，禁止有损删除底层机器契约原字段 |
| 02-four-act-view | 重构 scripts/logical_view.py 将主视口收敛为单轴同序四幕（背景目标 #answer → 高层架构全景 .guided 左右并排 → 核心算法机理 .guided 左右并排 → 关键方案取舍单张满宽表），将端口签名、符号、KEEP 模块/状态表、异常三态、波次工单 DAG 与全量 Git Diff 零截断迁入默认关闭的 #osmp-contract-appendix，对齐顶栏与 J/K/Space 顺序，隐藏冗余追问入口、恢复图节点原生点击并补齐批注草稿编辑与 × 删除回退 | 01-brief-ir-schema#01.1 | 03-docs-checkcov-e2e | logical_view.render_html(change_dir, output_path=None) -> tuple / logical_view.check_view_drift(change_dir) -> tuple | 禁止删减离线 DOM 中的底层端口签名、DISK/MEM/RETRY 三态、#work-orders-dag 或真实 Git Diff（必须 100% 零截断置于默认折叠附录），禁止破坏 Stage-B 硬阻断与反例三态裁决契约，禁止引入外部 CDN 或 emoji |
| 03-docs-checkcov-e2e | 在 scripts/rules.tsv 与 references/anti-patterns/registry.tsv 登记三条新规划门控规则并通过 checkcov 降级击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 接线四幕高层+核心算法审阅与 design_brief 规范，打通端到端直译锚 tests/test_executive_brief_direct.py 与全仓回归 | 02-four-act-view#02.1 | 无 | validate.sh checkcov / validate.sh antipattern coverage / tests.test_docs_wiring / tests.test_executive_brief_direct | 禁止破坏既有 C26/C36/C41/C45/C49 文档接线断言与 206 条存量规则降级击杀覆盖 |

## D3 波次表

| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |
|---|---|---|---|
| W1 | 01-brief-ir-schema#01.1 | 拓扑波次自动推导与触碰集合单 | S5 主动审阅 --ack 签字与首日红在档 |
| W2 | 02-four-act-view#02.1 | 拓扑波次自动推导与触碰集合单 | W1 前置叶完成落账 |
| W3 | 03-docs-checkcov-e2e#03.1 | 拓扑波次自动推导与触碰集合单 | W2 前置叶完成落账 |

## D4 合并规则

### 叶级精确写面

- `01-brief-ir-schema#01.1`：`scripts/plan_ir.py`, `tests/test_plan_ir.py`
- `02-four-act-view#02.1`：`scripts/logical_view.py`, `tests/test_logical_view.py`
- `03-docs-checkcov-e2e#03.1`：`scripts/rules.tsv`, `references/anti-patterns/registry.tsv`, `SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `tests/test_docs_wiring.py`

### 架构禁止依赖边

- 禁止依赖边 `plan_ir -> osmp`：计划真源与投影底座严禁反向依赖顶层步进或微服务端
- 禁止依赖边 `plan_ir -> plan_compile`：计划真源与投影底座严禁反向依赖物理文档编译器
- 禁止依赖边 `plan_ir -> logical_view`：计划真源与投影底座严禁反向依赖网页视图渲染器
- 禁止依赖边 `plan_ir -> ephemeral_engine`：计划真源与投影底座严禁反向依赖双树沙箱引擎
- 禁止依赖边 `logical_view -> osmp`：网页视图编译器严禁反向导入顶层步进门面
- 禁止依赖边 `logical_view -> plan_compile`：网页视图编译器与物理文档编译器正交隔离，禁止互相导入
- 禁止依赖边 `plan_compile -> logical_view`：物理文档编译器与网页视图编译器正交隔离，禁止互相导入

## D5 三级验收

- 一级直译症状锚：`python3 -m unittest tests.test_executive_brief_direct -v`（首日红日志 `acceptance/red/executive-algorithm-review-brief-day1.log`）
- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合
- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账

## 约束

- [C50] (MUST, witness=test) design_brief 高层设计简报字数预算、核心算法三要素与反编码噪音静态硬门及历史计划自动去噪投影：当 校验包含或省略 design_brief 的 Plan IR 并构建 CanonicalReviewProjection，则 对显式声明的 design_brief 强制校验背景目标、概念架构与核心算法字数上限（违例报 plan:高层简报失格）、核心算法三要素输入前提+核心判据/状态分支+边界与不变量共 3~6 步及叶映射闭合（违例报 plan:核心算法披露缺失）、拦截源码路径后缀/函数参数返回值签名/机器 key=value/domain#leaf 叶号混入（违例报 plan:高层混入编码噪音）并纳入 semantic_hash 与 review_ack_digest；对历史未声明 design_brief 的计划经 strip_coding_noise 自动合成纯净四幕 executive_brief 投影且保持既有语义哈希零漂移
- [C51] (MUST, witness=test) 四幕高层与核心算法主视口、左右同屏并排引导布局、零编码噪音与唯一默认折叠底层契约附录：当 调用 logical_view.render_html 编译显式 design_brief 或历史兼容计划的 LOGICAL_PLAN.html，则 主视口 .board 自上而下固定为四幕（①#answer 变更背景与目标三要点 → ②高层架构全景左 2~5 步人话因果导览右常驻紧凑概念拓扑图 .panel-body.guided → ③核心算法与关键机制左 3~6 步三要素机理卡右常驻流程/分叉图 .panel-body.guided → ④#panel-tradeoffs-impact 关键方案取舍与外部影响单张满宽表），主视口可见文本零 _format_module_detail 键值墙、零 KEEP 模块文字表、零窄栏挤压三列对比表且 1440x900 默认总高度不超过 3200px；端口签名、符号、状态载体、异常三态 DISK/MEM/RETRY、#work-orders-dag 波次泳道与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的 <details id="osmp-contract-appendix">
- [C52] (MUST, witness=test) 单轴 100% 同序焦点步进、统一原位批注入口、图节点原生点击恢复与批注草稿编辑删除回退：当 审阅者在 LOGICAL_PLAN.html 使用顶栏胶囊、J/K/Space 键盘步进、点击 SVG 图节点或增删改原位批注草稿，则 DOCK.units 与顶栏 [data-jump-unit] 胶囊严格对齐页面 DOM 自上而下单元出现顺序（Act 2 -> Act 3 -> Act 4）零反向跳动，CSS 隐藏冗余 Archify .ask-button 追问入口，移除 [data-node-id] 点击弹窗劫持以恢复图节点原生聚光与源码卡检视，且每条批注草稿提供 [data-edit-note] 编辑与 [data-del-note] × 删除控件，删空草稿后主 CTA 即时从提交返工批注态回退至核签锁定态
- [C53] (MUST, witness=test) 新增三条简报规则 checkcov 变异击杀闭合、技能文档接线四幕高层+核心算法审阅规范及真实视口端到端验收：当 运行 checkcov、antipattern coverage、test_docs_wiring 与端到端直译症状锚 test_executive_brief_direct，则 scripts/rules.tsv 与 references/anti-patterns/registry.tsv 完整登记 plan:高层简报失格、plan:核心算法披露缺失、plan:高层混入编码噪音 并 100% 击杀降级变异，SKILL.md、apply-orchestration.md、review-checklist.md 完整接线 design_brief 高层设计+核心算法三要素披露与 #osmp-contract-appendix 编码收底协议且保持 C26/C36/C41/C45/C49 兼容，真实浏览器或几何门禁验证 1440x900 主视口高度 <= 3200px、左右同屏并排生效且全仓 selftest 全绿
