# Design: arch-logic-delta-review

## D1 症状与修法

| 症状编号 | 用户原话 | 修法路径 | 承载叶 |
|---|---|---|---|
| P1 | 按照新的技能约束推进了一版本，有点像了，但是架构、核心逻辑的变更还没有充分体现出来。 | ADR-1: 在 plan_ir 中移除 dataflow 与 allow_edges，强制建模组件端口签名、带 op 的契约依赖边、Authority/Projection 状态主权，以及 core_logic（对齐时序分叉 sequences 与扩展状态机 state_machines 必填其一或组合），一切非 keep 增量必须绑定承载叶。；ADR-2: 将 LOGICAL_PLAN.html 重排为「Why & ADR 焦点确认台 -> 架构与状态主权同构叠加 Diff SVG -> 核心逻辑对齐分叉/状态转移三态 Diff -> 合单排期 DAG」，从高风险增量确定性导出审阅焦点卡，网页全勾选后方解锁 --ack 凭证，osmp step 终端不直吐 --ack 明文，osmp sign 无有效 --ack 一律拒签（✗R42）。；ADR-3: 在 osmp done 与收尾 _check_f_gates 中除 forbidden_edges 外，新增 AST 实测核验 op=remove 依赖边清零、strict_edges=true 未声明跨模块暗边零存在及 add/modify 端口声明 symbols 真实在场（✗R43），并同步编译完整设计增量入 design.md。 | `01-plan-ir#01.1`, `02-compile-and-view#02.1`, `02-compile-and-view#02.2`, `03-sign-and-refinement-fence#03.1`, `04-wiring-and-bootstrap#04.1` |
| P2 | 回顾软件工程和计算机科学，系统架构和核心逻辑是如何表示的？变更导致的差异该如何展示？人类如何审阅和确认？这些问题其实都是有答案的 | ADR-1: 在 plan_ir 中移除 dataflow 与 allow_edges，强制建模组件端口签名、带 op 的契约依赖边、Authority/Projection 状态主权，以及 core_logic（对齐时序分叉 sequences 与扩展状态机 state_machines 必填其一或组合），一切非 keep 增量必须绑定承载叶。；ADR-2: 将 LOGICAL_PLAN.html 重排为「Why & ADR 焦点确认台 -> 架构与状态主权同构叠加 Diff SVG -> 核心逻辑对齐分叉/状态转移三态 Diff -> 合单排期 DAG」，从高风险增量确定性导出审阅焦点卡，网页全勾选后方解锁 --ack 凭证，osmp step 终端不直吐 --ack 明文，osmp sign 无有效 --ack 一律拒签（✗R42）。；ADR-3: 在 osmp done 与收尾 _check_f_gates 中除 forbidden_edges 外，新增 AST 实测核验 op=remove 依赖边清零、strict_edges=true 未声明跨模块暗边零存在及 add/modify 端口声明 symbols 真实在场（✗R43），并同步编译完整设计增量入 design.md。 | `01-plan-ir#01.1`, `02-compile-and-view#02.1`, `02-compile-and-view#02.2`, `03-sign-and-refinement-fence#03.1`, `04-wiring-and-bootstrap#04.1` |
| P3 | 用最高的标准彻底完善（破坏性废弃 v1 重写旧夹具） | ADR-1: 在 plan_ir 中移除 dataflow 与 allow_edges，强制建模组件端口签名、带 op 的契约依赖边、Authority/Projection 状态主权，以及 core_logic（对齐时序分叉 sequences 与扩展状态机 state_machines 必填其一或组合），一切非 keep 增量必须绑定承载叶。；ADR-2: 将 LOGICAL_PLAN.html 重排为「Why & ADR 焦点确认台 -> 架构与状态主权同构叠加 Diff SVG -> 核心逻辑对齐分叉/状态转移三态 Diff -> 合单排期 DAG」，从高风险增量确定性导出审阅焦点卡，网页全勾选后方解锁 --ack 凭证，osmp step 终端不直吐 --ack 明文，osmp sign 无有效 --ack 一律拒签（✗R42）。；ADR-3: 在 osmp done 与收尾 _check_f_gates 中除 forbidden_edges 外，新增 AST 实测核验 op=remove 依赖边清零、strict_edges=true 未声明跨模块暗边零存在及 add/modify 端口声明 symbols 真实在场（✗R43），并同步编译完整设计增量入 design.md。 | `01-plan-ir#01.1`, `02-compile-and-view#02.1`, `02-compile-and-view#02.2`, `03-sign-and-refinement-fence#03.1`, `04-wiring-and-bootstrap#04.1` |

## ADR 架构决策记录

### ADR-1：破坏性废弃 v1 散文 dataflow 与裸 allow_edges，采用架构状态主权 + 双核心逻辑一等增量 IR（高风险）

- **决策**：在 plan_ir 中移除 dataflow 与 allow_edges，强制建模组件端口签名、带 op 的契约依赖边、Authority/Projection 状态主权，以及 core_logic（对齐时序分叉 sequences 与扩展状态机 state_machines 必填其一或组合），一切非 keep 增量必须绑定承载叶。
- **否决备选方案**：保留 schema_version=1 向后兼容归一化垫片（否决理由：违背废弃字段彻底清除纪律，导致旧散文路径长期作为偷懒逃生门存活。）；强制所有无状态管道变更同时伪造状态机表（否决理由：违背结构不得自证原则，双核心逻辑模型按变更形态必填其一或组合即可精确表达。）
- **权衡**：需一次性升级仓内既有单测夹具至 v2 结构，换取零历史包袱与单一严格契约真源。
- **承载叶**：`01-plan-ir#01.1`

### ADR-2：落地 C4 渐进披露视图与 Parnas 主动式设计审阅 --ack 签字硬门（高风险）

- **决策**：将 LOGICAL_PLAN.html 重排为「Why & ADR 焦点确认台 -> 架构与状态主权同构叠加 Diff SVG -> 核心逻辑对齐分叉/状态转移三态 Diff -> 合单排期 DAG」，从高风险增量确定性导出审阅焦点卡，网页全勾选后方解锁 --ack 凭证，osmp step 终端不直吐 --ack 明文，osmp sign 无有效 --ack 一律拒签（✗R42）。
- **否决备选方案**：仅重排 HTML 视觉顺序但保持单一 --sha256 签字（否决理由：机器无法区分人类是否逐项审过状态真源迁移与破坏性接口，极易退化为终端复制命令橡皮图章。）；要求人类手写外部独立 Markdown 审阅意见书（否决理由：离线交互割裂且手写格式脆弱，网页勾选生成确定性 --ack 摘要兼具零外部依赖与机判确定性。）
- **权衡**：所有调用 osmp sign 的自动化测试需显式计算或提取 review_ack_digest 传入 --ack。
- **承载叶**：`02-compile-and-view#02.2`, `03-sign-and-refinement-fence#03.1`

### ADR-3：以 AST 架构适应度函数闭合删除边、闭合模式暗边与端口公开符号精化映射（高风险）

- **决策**：在 osmp done 与收尾 _check_f_gates 中除 forbidden_edges 外，新增 AST 实测核验 op=remove 依赖边清零、strict_edges=true 未声明跨模块暗边零存在及 add/modify 端口声明 symbols 真实在场（✗R43），并同步编译完整设计增量入 design.md。
- **否决备选方案**：仅在规划期校验 JSON 内填写了 leaf 字段而不扫源码 AST（否决理由：无法拦截图上声明删边或闭合边界、代码里仍残留旧 import 或私拉跨模块暗边的图码两张皮。）
- **权衡**：交单围栏增加模块级 Python AST 扫描开销（毫秒级标准库 ast 解析，零外部依赖）。
- **承载叶**：`02-compile-and-view#02.1`, `03-sign-and-refinement-fence#03.1`

## 架构组件端口与状态主权增量

- **strict_edges**：开启（闭合拓扑拦截未声明跨模块暗边）

### 模块与端口增量

| 模块 (Op) | 路径前缀 | 端口 (Op / Breaking) | 签名 | 公开符号 | 承载叶 |
|---|---|---|---|---|---|
| `verdict` (`keep`) | `scripts/verdict.py` | `verdict_exit` (`keep`, compat) | fail(lines, msg, rule) -> int / ok(lines, msg, rule) -> int | `fail`, `ok` | - |
| `leaf` (`keep`) | `scripts/leaf.py` | `ledger_reader` (`keep`, compat) | read_ledger(change_dir) -> list | `read_ledger` | - |
| `witness` (`keep`) | `scripts/witness.py` | `witness_gate` (`keep`, compat) | check_change(change_dir) -> tuple[int, list[str]] | `check_change` | - |
| `comments` (`keep`) | `scripts/comments.py` | `comments_gate` (`keep`, compat) | check_change(change_dir, root=None, files=None) -> tuple[int, list[str]] | `check_change` | - |
| `antipattern` (`~ modify`) | `scripts/antipattern.py` | `antipattern_diagnose` (`~ modify`, compat) | diagnose_lines(verdict_lines) -> list[str] / check_coverage(...) -> tuple | `diagnose_lines`, `check_coverage`, `report` | `03-sign-and-refinement-fence#03.1` |
| `plan_ir` (`~ modify`) | `scripts/plan_ir.py` | `plan_ir_v2_api` (`~ modify`, BREAKING) | load_plan(target) -> dict / validate_plan(plan, ...) -> tuple / semantic_hash(plan) -> str / derive_review_checkpoints(plan) -> list / review_ack_digest(plan) -> str | `load_plan`, `validate_plan`, `semantic_hash`, `derive_review_checkpoints`, `review_ack_digest` | `01-plan-ir#01.1` |
| `plan_compile` (`~ modify`) | `scripts/plan_compile.py` | `plan_compiler_api` (`~ modify`, compat) | compile_change(change_dir, repo_root=None) -> tuple / check_drift(change_dir, repo_root=None) -> tuple | `compile_change`, `check_drift` | `02-compile-and-view#02.1` |
| `logical_view` (`~ modify`) | `scripts/logical_view.py` | `logical_view_renderer` (`~ modify`, compat) | render_html(change_dir, output_path=None) -> tuple / compute_work_orders(plan, proven_set=None) -> list | `render_html`, `compute_work_orders`, `lock_status_of` | `02-compile-and-view#02.2` |
| `osmp` (`~ modify`) | `scripts/osmp.py` | `osmp_sign_and_refinement_fence` (`~ modify`, BREAKING) | cmd_step(change_dir, ...) / cmd_sign(change_dir, expected_sha256, ack_token=None, ...) / cmd_done(change_dir, order_id, ...) | `cmd_step`, `cmd_sign`, `cmd_done`, `_check_architecture_refinement` | `03-sign-and-refinement-fence#03.1` |

### 依赖边增量

| 依赖边 | Op | 契约 | 理由 | 承载叶 |
|---|---|---|---|---|
| `plan_ir -> verdict` | `keep` | `verdict_exit` | 输出规划期结构与精化映射判决规则号 | - |
| `leaf -> verdict` | `keep` | `verdict_exit` | 输出叶生命周期判决 | - |
| `witness -> verdict` | `keep` | `verdict_exit` | 输出见证三分类判决 | - |
| `comments -> verdict` | `keep` | `verdict_exit` | 输出约束注释登记判决 | - |
| `antipattern -> verdict` | `keep` | `verdict_exit` | 输出反模式覆盖与生命周期判决 | - |
| `plan_compile -> plan_ir` | `~ modify` | `plan_ir_v2_api` | 读取 v2 架构端口、状态主权、ADR 与双核心逻辑编译物理文档 | `02-compile-and-view#02.1` |
| `plan_compile -> leaf` | `keep` | `ledger_reader` | 只读台账推导已证叶勾选态 | - |
| `plan_compile -> verdict` | `keep` | `verdict_exit` | 输出编译与防漂移判决 | - |
| `logical_view -> plan_ir` | `~ modify` | `plan_ir_v2_api` | 读取 v2 架构/逻辑增量与 derive_review_checkpoints 渲染渐进披露视图与勾选解锁台 | `02-compile-and-view#02.2` |
| `logical_view -> leaf` | `keep` | `ledger_reader` | 只读台账标记工单节点状态 | - |
| `logical_view -> verdict` | `keep` | `verdict_exit` | 输出视图渲染判决 | - |
| `osmp -> plan_ir` | `~ modify` | `plan_ir_v2_api` | 校验 v2 语义哈希与 review_ack_digest 主动审阅确认凭证 | `03-sign-and-refinement-fence#03.1` |
| `osmp -> plan_compile` | `keep` | `plan_compiler_api` | 触发单向编译与派生防漂移检测 | - |
| `osmp -> logical_view` | `keep` | `logical_view_renderer` | 刷新离线视图并复用触碰集合单结果 | - |
| `osmp -> antipattern` | `~ modify` | `antipattern_diagnose` | 富化 R01-R43 四要素诊断处方并产出完成期反模式报告 | `03-sign-and-refinement-fence#03.1` |
| `osmp -> comments` | `keep` | `comments_gate` | 交单与收尾期校验约束性注释见证 | - |
| `osmp -> witness` | `keep` | `witness_gate` | 签字后校验承诺见证分类闭合 | - |
| `osmp -> leaf` | `keep` | `ledger_reader` | 触发叶级运行器核验与落账 | - |
| `osmp -> verdict` | `keep` | `verdict_exit` | 输出步进、签字与围栏判决 | - |

### 状态主权表（Authority / Projection）

| 状态ID | 类型 | Op | 载体 | 承载模块 | derived_from | invalidated_by | rebuilt_by | 承载叶 |
|---|---|---|---|---|---|---|---|---|
| `plan_source` | `authority` | `~ modify` | `openspec/changes/<top>/plan.json` | `plan_ir` | - | - | - | `01-plan-ir#01.1` |
| `sign_lock` | `authority` | `~ modify` | `openspec/changes/<top>/.osmp/plan.lock.json` | `osmp` | - | - | - | `03-sign-and-refinement-fence#03.1` |
| `execution_ledger` | `authority` | `keep` | `openspec/changes/<top>/acceptance/ledger.tsv` | `leaf` | - | - | - | - |
| `logical_plan_html` | `projection` | `~ modify` | `openspec/changes/<top>/LOGICAL_PLAN.html` | `logical_view` | plan_source + sign_lock + execution_ledger | plan.json 语义变更、签字锁更新或新叶落账 | logical_view.render_html / osmp step\|sign\|done\|view | `02-compile-and-view#02.2` |
| `physical_openspec_docs` | `projection` | `~ modify` | `proposal.md + design.md + tasks.md + specs/*/spec.md + claims.tsv + derived.tsv` | `plan_compile` | plan_source + execution_ledger | plan.json 变更或台账已证叶集合变化（compiled-manifest.json SHA-256 校验） | plan_compile.compile_change / osmp step\|sign\|done\|compile | `02-compile-and-view#02.1` |

## 核心逻辑增量（时序分叉与状态机异常三态）

#### 时序分叉 SEQ-SIGN-REVIEW：人类规划审阅与主动确认签字流水线分叉对比

- **参与者**：Omega、plan_ir、logical_view、HumanReviewer、osmp | **等价性**：`behavioral_change` | **承载叶**：`01-plan-ir#01.1`, `02-compile-and-view#02.2`, `03-sign-and-refinement-fence#03.1`
- **共享前置（shared_prefix）**：`Omega -> osmp`: 调用 osmp step <change-dir> 请求编译并评估当前规划态
- **分叉点（divergence_point）**：规划静态校验、可视化 Diff 渲染与人类签字放行协议

| 维度 | 变更前（Before） | 变更后（After） |
|---|---|---|
| 守卫条件 | v1 仅要求两列散文 dataflow 与无增量静态模块图，且仅核对整包单一 --sha256 | v2 强制架构/状态主权/双核心逻辑增量与叶映射闭合，并要求 --sha256 + --ack 双凭证 |
| 控制流分支 | `plan_ir -> logical_view`: 输出无 op 静态网格图与未对齐散文列表，工单排期喧宾夺主（人类无法直观识别架构边界改线、真源迁移与状态异常风险）；`osmp -> HumanReviewer`: 终端直接打印完整 osmp sign --sha256 命令（极易不看 HTML 直接复制命令盲签（橡皮图章）） | `plan_ir -> logical_view`: 校验非 keep 增量叶映射并导出高风险主动审阅焦点卡与 review_ack_digest（渐进披露置顶 ADR、同构叠加架构 SVG(+/-/~/1跳上下文)与对齐行为分叉 Diff）；`HumanReviewer -> logical_view`: 在离线网页逐项勾选确认高风险焦点项，前端动态解锁含 --ack 摘要的签字命令（osmp step 终端不泄露 --ack 明文，阻断盲签路径）；`HumanReviewer -> osmp`: 执行 osmp sign --sha256 <hex> --ack <digest> 锁定语义锁与确认账（缺 --ack 或摘要失配立即触发 osmp:审阅焦点未确认（✗R42）） |

- **共享收尾（shared_suffix）**：`osmp -> Omega`: 写入 .osmp/plan.lock.json（含首日红锚 AST 与 ack_digest）并解锁后续派单

#### 时序分叉 SEQ-FENCE-REFINEMENT：子代理交单与收尾图码精化一致性核验分叉对比

- **参与者**：Subagent、osmp、plan_ir、ASTScanner、leaf | **等价性**：`behavioral_change` | **承载叶**：`03-sign-and-refinement-fence#03.1`
- **共享前置（shared_prefix）**：`Subagent -> osmp`: 编码自测后调用 osmp done --order <WO> 交单
- **分叉点（divergence_point）**：交单围栏对签字架构增量的代码实测深度

| 维度 | 变更前（Before） | 变更后（After） |
|---|---|---|
| 守卫条件 | v1 围栏 ② 仅扫描 forbidden_edges | v2 围栏 ② 升级为全量架构 AST 适应度精化核验（同步接入 F 收尾门） |
| 控制流分支 | `osmp -> ASTScanner`: 仅检查显式 forbidden_edges 是否出现 import（图上声明删除的旧边残留、未声明跨模块暗边与缺失端口符号均被漏放） | `osmp -> ASTScanner`: 核验 forbidden_edges 零触犯 + 已完成叶承载的 op=remove 边零残留 + strict_edges 未声明跨模块暗边零存在 + add/modify 端口 symbols 在源码 AST 真实声明（违例具名定位 file:line 并富化 R02/R43 四要素处方打回 SUBAGENT_FENCE_REPAIR） |

- **共享收尾（shared_suffix）**：`osmp -> leaf`: 通过围栏 ①-④ 后调用 leaf done 核验真实运行器事件并落账

#### 状态机 SM-OSMP-REVIEW-LIFECYCLE：OSMP 主动审阅签字与架构精化状态机

- **状态集**：`S2_PLAN_BLOCKED`, `S5_UNSIGNED`, `S5_DRIFTED`, `S6_SIGNED_READY`, `M2_INDEPENDENT_AUDIT`, `F_READY_TO_ARCHIVE`
- **不变量**：
  - □ 全仓零 state.json 持久指针，一切状态由磁盘真源与 Git Tree 纯函数幂等推导
  - □ ∀ delta ∈ (architecture ∪ core_logic ∪ adrs): delta.op ≠ keep ⇒ delta.leaves ≠ ∅
  - □ SIGNED 态下 plan.lock.json 的 semantic_sha256 与 ack_digest 必须同时匹配当前 Plan IR
  - □ 已落账叶与 F 收尾态下源码 AST 满足 forbidden=∅ ∧ removed_edges=∅ ∧ (¬strict_edges ∨ actual_edges ⊆ active_edges) ∧ declared_port_symbols ⊆ ast_symbols

| 转移 | 状态迁移 | 事件 / 守卫 / 动作 | 异常后置 disk | 异常后置 memory | 异常后置 retry | 承载叶 |
|---|---|---|---|---|---|---|
| `T-VALIDATE-V2` (`~ modify`) | `S2_PLAN_BLOCKED -> S5_UNSIGNED` | `osmp step` / 零废弃 dataflow/allow_edges ∧ 架构状态主权合法 ∧ 双核心逻辑至少具其一 ∧ 非 keep 增量全绑定叶 / 编译含 ADR/架构/逻辑 Diff 的物理四件套并渲染渐进披露 LOGICAL_PLAN.html | 不写编译产物与签字锁，仅追加 .osmp/diagnostics.log 四要素诊断记录 | 无驻留进程内存态（单次 CLI 纯函数退出 exit=1） | 修复 plan.json 后重跑 osmp step 幂等进入 S5_UNSIGNED | `01-plan-ir#01.1`, `02-compile-and-view#02.1`, `02-compile-and-view#02.2` |
| `T-ACTIVE-SIGN` (`~ modify`) | `S5_UNSIGNED -> S6_SIGNED_READY` | `osmp sign --sha256 <sha> --ack <digest>` / sha == semantic_hash(plan) ∧ ack == review_ack_digest(plan) ∧ 首日症状锚实跑为红且无 mock / 写入 .osmp/plan.lock.json（锁定语义哈希、ack_digest 与首日红锚 AST）并刷新 SIGNED 横幅 | 拒绝创建或覆写 plan.lock.json，保持 UNSIGNED 未锁定态 | 无脏状态残留（exit=1 输出 R42/R33 处方） | 在 LOGICAL_PLAN.html 勾选全部焦点获取匹配 --ack 后重签幂等成功 | `03-sign-and-refinement-fence#03.1` |
| `T-DRIFT-REVERT` (`~ modify`) | `S6_SIGNED_READY -> S5_DRIFTED` | `osmp step (检测到契约/架构/核心逻辑变更)` / lock.semantic_sha256 ≠ semantic_hash(plan) ∨ lock.ack_digest ≠ review_ack_digest(plan) / 立即冻结派单并打回 HUMAN_DRIFT_RULING 法定停点，刷新 DRIFTED 告警横幅 | 保留原 plan.lock.json 与既有已证台账不丢失，拒绝派发新工单 | 无内存残留 | 回退私改契约或经人类重新勾选 --ack 重签后恢复推进 | `03-sign-and-refinement-fence#03.1` |
| `T-REFINEMENT-DONE` (`~ modify`) | `S6_SIGNED_READY -> M2_INDEPENDENT_AUDIT` | `osmp done --order <WO> (末张工单通过)` / 写面白名单通过 ∧ forbidden/removed/strict暗边/端口符号 AST 核验通过 ∧ 症状锚未篡改 ∧ 注释已登记 ∧ leaf done 运行器全绿 / 写入 ledger.tsv 与 proven-touches.json，重编文档并冻结 M'' 审核包络 | 任一围栏失败均不写入 ledger.tsv 勾选凭据，不推进 proven-touches.json | 子进程隔离执行无内存污染 | 子代理在白名单内修复 AST 依赖/端口或测试违例后重跑 osmp done 幂等交单 | `03-sign-and-refinement-fence#03.1` |
| `T-FINAL-SETTLE` (`~ modify`) | `M2_INDEPENDENT_AUDIT -> F_READY_TO_ARCHIVE` | `osmp step` / verify f 独立终审放行 ∧ witness/comments/closure/claims f 全绿 ∧ 全树架构 AST 精化核验全绿 / 自动勾选一级 tasks.md F1-F3，停于 ◉ HUMAN_ARCHIVE_CHECKPOINT 待人类明示归档 | F1-F3 保持未勾选，吐出 OMEGA_GATE_TRIAGE 与具体失败规则处方 | 无状态退出 | 修复缺口并补齐终审报告后重跑 osmp step 逐字节幂等收敛 | `03-sign-and-refinement-fence#03.1`, `04-wiring-and-bootstrap#04.1` |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-plan-ir | 破坏性移除 v1 dataflow/allow_edges，实现组件端口签名、依赖边 op、状态主权、ADR、双核心逻辑（时序分叉+状态转移三态）、叶级精化映射校验与主动审阅焦点摘要导出，升级共享测试夹具 | 无 | 04-wiring-and-bootstrap | plan_ir.load_plan / plan_ir.validate_plan / plan_ir.semantic_hash / plan_ir.derive_review_checkpoints / plan_ir.review_ack_digest | 禁止保留 v1 dataflow/allow_edges 兼容分支，禁止引入非标准库硬依赖，禁止反向导入 osmp/plan_compile/logical_view |
| 02-compile-and-view | 将 ADR、架构端口与状态主权增量、双核心逻辑分叉与转移三态单向编译入 design.md，并渲染置顶主动审阅勾选台与同构叠加 Diff SVG 的 LOGICAL_PLAN.html | 无 | 04-wiring-and-bootstrap | plan_compile.compile_change / logical_view.render_html | 禁止外部 CDN 脚本或样式，禁止保留硬编码修法套话，禁止 plan_compile 与 logical_view 互相导入或反向导入 osmp |
| 03-sign-and-refinement-fence | 在 osmp sign 强制核验 --ack 焦点确认摘要（R42），在 osmp done 与收尾门以 AST 实测删除边清零、strict_edges 暗边拦截与端口符号在场（R43），完成 R01-R43 与 rules.tsv 变异元门闭合 | 无 | 04-wiring-and-bootstrap | osmp.cmd_step / osmp.cmd_sign / osmp.cmd_done / osmp._check_architecture_refinement / antipattern.check_coverage | 禁止在 osmp step 终端输出中泄露 --ack 明文绕过网页审阅，禁止创建 state.json，禁止漏登记任何 verdict 判决规则号 |
| 04-wiring-and-bootstrap | 更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 validate.sh 用法接线，清除本变更过渡字段完成纯 v2 自举并通过五条端到端直译症状锚 | 01-plan-ir#01.1、02-compile-and-view#02.1、02-compile-and-view#02.2、03-sign-and-refinement-fence#03.1 | 无 | SKILL.md / apply-orchestration.md / review-checklist.md / scripts/validate.sh | 禁止破坏 C26 wave 与 C36 Ω 分工引导接线，禁止在本变更终态 plan.json 残留任何 v1 过渡字段，禁止篡改首日锁定症状锚 AST |

## D3 波次表

| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |
|---|---|---|---|
| W1 | 01-plan-ir#01.1 ∥ 02-compile-and-view#02.1 ∥ 02-compile-and-view#02.2 ∥ 03-sign-and-refinement-fence#03.1 | 拓扑波次自动推导与触碰集合单 | S5 主动审阅 --ack 签字与首日红在档 |
| W2 | 04-wiring-and-bootstrap#04.1 | 拓扑波次自动推导与触碰集合单 | W1 前置叶完成落账 |

## D4 合并规则

### 叶级精确写面

- `01-plan-ir#01.1`：`scripts/plan_ir.py`, `scripts/rules.tsv`, `tests/test_plan_ir.py`, `tests/test_osmp_direct.py`
- `02-compile-and-view#02.1`：`scripts/plan_compile.py`, `tests/test_plan_compile.py`, `tests/test_osmp_direct.py`
- `02-compile-and-view#02.2`：`scripts/logical_view.py`, `tests/test_logical_view.py`, `tests/test_osmp_direct.py`
- `03-sign-and-refinement-fence#03.1`：`scripts/osmp.py`, `scripts/antipattern.py`, `scripts/rules.tsv`, `references/anti-patterns/R42-橡皮图章盲签.md`, `references/anti-patterns/R43-架构精化脱节.md`, `references/anti-patterns/README.md`, `references/anti-patterns/relations.md`, `references/anti-patterns/registry.tsv`, `tests/test_osmp_stepper.py`, `tests/test_osmp_fence.py`, `tests/test_antipattern.py`, `tests/test_osmp_direct.py`
- `04-wiring-and-bootstrap#04.1`：`SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `scripts/validate.sh`, `tests/test_docs_wiring.py`

### 架构禁止依赖边

- 禁止依赖边 `plan_ir -> osmp`：底层真源 IR 严禁反向导入顶层步进喂食器
- 禁止依赖边 `plan_ir -> plan_compile`：底层真源 IR 严禁反向导入物理层编译器
- 禁止依赖边 `plan_ir -> logical_view`：底层真源 IR 严禁反向导入 HTML 渲染层
- 禁止依赖边 `plan_compile -> osmp`：编译器严禁反向导入顶层步进门面
- 禁止依赖边 `plan_compile -> logical_view`：物理编译器与 HTML 视图层正交隔离，禁止互相导入
- 禁止依赖边 `logical_view -> osmp`：HTML 渲染层严禁反向导入顶层步进门面
- 禁止依赖边 `logical_view -> plan_compile`：HTML 视图层只读 Plan IR 与台账，禁止导入物理编译器
- 禁止依赖边 `antipattern -> osmp`：反模式诊断底座严禁反向导入顶层步进门面

## D5 三级验收

- 一级直译症状锚：`python3 -m unittest tests.test_arch_logic_delta_direct -v`（首日红日志 `acceptance/red/arch-delta-day1.log`）
- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合
- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账

## 约束

- [C37] (MUST, witness=test) 全维架构状态主权与双核心逻辑增量真源校验、v1 废弃拦截及主动审阅焦点导出：当 加载并校验 v2 plan.json 或 plan.yaml 并派生主动审阅焦点摘要，则 拒绝残留 dataflow/allow_edges 废弃字段，强制校验模块端口签名、依赖边 op、Authority/Projection 状态主权、ADR 否决项与双核心逻辑（时序分叉或状态转移三态），拦截任何无承载叶映射的非 keep 增量，并确定性生成 review_checkpoints 与 review_ack_digest
- [C38] (MUST, witness=test) 架构端口、状态主权、ADR 与双核心逻辑增量单向编译入 design.md 及派生账：当 从 v2 Plan IR 单向编译物理 OpenSpec 四件套与防漂移清单，则 design.md 完整呈现 ADR 取舍、组件端口与依赖边增量、状态主权表、对齐控制流分叉及状态机转移异常三态（消除硬编码修法套话），100% 通过 validate.sh review 并拦截人工私改派生文件
- [C39] (MUST, witness=test) 渐进披露离线 HTML、同构叠加架构 SVG、核心逻辑对齐分叉 Diff 与勾选解锁 --ack 签字台：当 从 v2 Plan IR 渲染离线自包含 LOGICAL_PLAN.html，则 零外部 CDN 依赖按渐进披露置顶 ADR 与主动审阅勾选台、同构叠加染色架构与状态主权 SVG（+/-/~/keep 1跳爆炸半径）、对齐时序分叉与状态转移三态 Diff、末位合单工单 DAG，且未全勾选焦点前锁定 --ack 签字命令
- [C40] (MUST, witness=test) Parnas 主动审阅 --ack 签字硬门、AST 架构精化围栏与 R01-R43 全覆盖处方闭合：当 运行 osmp step/sign/done 或校验反模式注册表，则 osmp step 不直吐 --ack 明文，osmp sign 缺有效 --ack 拒签并报 R42，osmp done 与收尾门以 AST 实测拦截删除边残留依赖、strict_edges 未声明跨模块暗边与缺失端口符号并报 R43，R01-R43 注册表与 checkcov 100% 闭合
- [C41] (MUST, witness=test) 技能文档四件套接线架构逻辑增量与主动审阅协议及本变更纯 v2 自举闭合：当 检查 SKILL.md、apply-orchestration.md、review-checklist.md、validate.sh 与本变更自举产物，则 完整写明架构状态主权与双核心逻辑增量表示、同构叠加与对齐分叉 Diff、--ack 主动审阅签字硬门及 AST 精化围栏，清除本变更过渡字段完成纯 v2 plan.json 与 LOGICAL_PLAN.html 自举并通过全套端到端直译锚
