# Design: archify-evidence-console-review

## D1 症状与修法

| 症状编号 | 用户原话 | 修法路径 | 承载叶 |
|---|---|---|---|
| P1 | 坦白地说，我不满意当前的审阅交互，只是一些小修小补，而且由于交互太差效率反而更低了。我觉得你并没有充分理解和考虑如何设计审阅面板 | ADR-1: 对标 openspec CLI 建立 resolve_archify_cli 硬依赖探测与健康 Node>=18 解析器，删除 logical_view.py 中 2800+ 行手搓 SVG 布局、内嵌 _wrap_pan_viewport 与时间轴播放器代码；将变更按注意力热力解缠结编译为 Archify Explainer（置顶 #answer 结论先行且严禁机器自评 SAFE/LOW RISK、左 @steps 因果步骤与精准代码 diff + 右 1-Hop 变更超集图并排、linkTerms 词图自动双向悬停聚光、1/N 原位步进条、点击节点打开原生 Semantic Passport）与全图 Architecture Delta（Before/Delta/After 模态抽屉）。；ADR-2: 在 plan_ir.py 建立唯一规范化投影 build_canonical_review_projection 与 6-Hash 真源信封 compute_truth_envelope（封存 plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256），严禁对 HTML 或 .osmp/archify/*.json 执行反向 patch；编译期强制断言面板审阅单元集合等于 derive_review_units，前端 localStorage 按 <change>:<plan_sha>:<ce_sha> 内容寻址隔离，提交端对 /api/sign、/api/feedback、/api/rule 执行 CAS 原子核验，任一哈希失配立即返回 409 VIEW_STALE（osmp:视图真源过期）。；ADR-3: 提供 J/K/Space/C/Cmd+Enter 全键盘审阅流并打通 Archify CSS.highlights 划词指纹与图节点原位批注：0 异议且全焦点确认时走签字锁定；一旦存在 >=1 条批注，Stage-A 经 POST /api/feedback 或 CLI osmp feedback 写入绑定 target_semantic_sha256 的 .osmp/feedback.json，硬拦截 osmp sign 并由 osmp step 纯函数推导 OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）指导主代理局部修 plan.json；Stage-B 批注直接作为结构化 notes[] 并入 .osmp/rulings.json 的 reject 项并失效对应工单收据。 | `01-truth-projection#01.1`, `02-archify-console#02.1`, `03-cas-feedback-server#03.1`, `04-docs-checkcov-e2e#04.1` |
| P2 | 充分搜集社区经验，学习一下如何设计和优化交互，以人为本作为第一性原理；也在社交网络上充分搜索和学习一些问题和经验 | ADR-1: 对标 openspec CLI 建立 resolve_archify_cli 硬依赖探测与健康 Node>=18 解析器，删除 logical_view.py 中 2800+ 行手搓 SVG 布局、内嵌 _wrap_pan_viewport 与时间轴播放器代码；将变更按注意力热力解缠结编译为 Archify Explainer（置顶 #answer 结论先行且严禁机器自评 SAFE/LOW RISK、左 @steps 因果步骤与精准代码 diff + 右 1-Hop 变更超集图并排、linkTerms 词图自动双向悬停聚光、1/N 原位步进条、点击节点打开原生 Semantic Passport）与全图 Architecture Delta（Before/Delta/After 模态抽屉）。；ADR-2: 在 plan_ir.py 建立唯一规范化投影 build_canonical_review_projection 与 6-Hash 真源信封 compute_truth_envelope（封存 plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256），严禁对 HTML 或 .osmp/archify/*.json 执行反向 patch；编译期强制断言面板审阅单元集合等于 derive_review_units，前端 localStorage 按 <change>:<plan_sha>:<ce_sha> 内容寻址隔离，提交端对 /api/sign、/api/feedback、/api/rule 执行 CAS 原子核验，任一哈希失配立即返回 409 VIEW_STALE（osmp:视图真源过期）。；ADR-3: 提供 J/K/Space/C/Cmd+Enter 全键盘审阅流并打通 Archify CSS.highlights 划词指纹与图节点原位批注：0 异议且全焦点确认时走签字锁定；一旦存在 >=1 条批注，Stage-A 经 POST /api/feedback 或 CLI osmp feedback 写入绑定 target_semantic_sha256 的 .osmp/feedback.json，硬拦截 osmp sign 并由 osmp step 纯函数推导 OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）指导主代理局部修 plan.json；Stage-B 批注直接作为结构化 notes[] 并入 .osmp/rulings.json 的 reject 项并失效对应工单收据。 | `01-truth-projection#01.1`, `02-archify-console#02.1`, `03-cas-feedback-server#03.1`, `04-docs-checkcov-e2e#04.1` |
| P3 | archify可以作为依赖项，就好像openspec也是一个依赖项；追问卡的建议我都同意 | ADR-1: 对标 openspec CLI 建立 resolve_archify_cli 硬依赖探测与健康 Node>=18 解析器，删除 logical_view.py 中 2800+ 行手搓 SVG 布局、内嵌 _wrap_pan_viewport 与时间轴播放器代码；将变更按注意力热力解缠结编译为 Archify Explainer（置顶 #answer 结论先行且严禁机器自评 SAFE/LOW RISK、左 @steps 因果步骤与精准代码 diff + 右 1-Hop 变更超集图并排、linkTerms 词图自动双向悬停聚光、1/N 原位步进条、点击节点打开原生 Semantic Passport）与全图 Architecture Delta（Before/Delta/After 模态抽屉）。；ADR-2: 在 plan_ir.py 建立唯一规范化投影 build_canonical_review_projection 与 6-Hash 真源信封 compute_truth_envelope（封存 plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256），严禁对 HTML 或 .osmp/archify/*.json 执行反向 patch；编译期强制断言面板审阅单元集合等于 derive_review_units，前端 localStorage 按 <change>:<plan_sha>:<ce_sha> 内容寻址隔离，提交端对 /api/sign、/api/feedback、/api/rule 执行 CAS 原子核验，任一哈希失配立即返回 409 VIEW_STALE（osmp:视图真源过期）。；ADR-3: 提供 J/K/Space/C/Cmd+Enter 全键盘审阅流并打通 Archify CSS.highlights 划词指纹与图节点原位批注：0 异议且全焦点确认时走签字锁定；一旦存在 >=1 条批注，Stage-A 经 POST /api/feedback 或 CLI osmp feedback 写入绑定 target_semantic_sha256 的 .osmp/feedback.json，硬拦截 osmp sign 并由 osmp step 纯函数推导 OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）指导主代理局部修 plan.json；Stage-B 批注直接作为结构化 notes[] 并入 .osmp/rulings.json 的 reject 项并失效对应工单收据。 | `02-archify-console#02.1`, `04-docs-checkcov-e2e#04.1` |
| P4 | 注意真源对齐，这里是怎么保障多方数据一致性的 | ADR-1: 对标 openspec CLI 建立 resolve_archify_cli 硬依赖探测与健康 Node>=18 解析器，删除 logical_view.py 中 2800+ 行手搓 SVG 布局、内嵌 _wrap_pan_viewport 与时间轴播放器代码；将变更按注意力热力解缠结编译为 Archify Explainer（置顶 #answer 结论先行且严禁机器自评 SAFE/LOW RISK、左 @steps 因果步骤与精准代码 diff + 右 1-Hop 变更超集图并排、linkTerms 词图自动双向悬停聚光、1/N 原位步进条、点击节点打开原生 Semantic Passport）与全图 Architecture Delta（Before/Delta/After 模态抽屉）。；ADR-2: 在 plan_ir.py 建立唯一规范化投影 build_canonical_review_projection 与 6-Hash 真源信封 compute_truth_envelope（封存 plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256），严禁对 HTML 或 .osmp/archify/*.json 执行反向 patch；编译期强制断言面板审阅单元集合等于 derive_review_units，前端 localStorage 按 <change>:<plan_sha>:<ce_sha> 内容寻址隔离，提交端对 /api/sign、/api/feedback、/api/rule 执行 CAS 原子核验，任一哈希失配立即返回 409 VIEW_STALE（osmp:视图真源过期）。；ADR-3: 提供 J/K/Space/C/Cmd+Enter 全键盘审阅流并打通 Archify CSS.highlights 划词指纹与图节点原位批注：0 异议且全焦点确认时走签字锁定；一旦存在 >=1 条批注，Stage-A 经 POST /api/feedback 或 CLI osmp feedback 写入绑定 target_semantic_sha256 的 .osmp/feedback.json，硬拦截 osmp sign 并由 osmp step 纯函数推导 OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）指导主代理局部修 plan.json；Stage-B 批注直接作为结构化 notes[] 并入 .osmp/rulings.json 的 reject 项并失效对应工单收据。 | `01-truth-projection#01.1`, `02-archify-console#02.1`, `03-cas-feedback-server#03.1`, `04-docs-checkcov-e2e#04.1` |

## ADR 架构决策记录

### ADR-1：将 archify 确立为一等硬依赖，以 Explainer + 1-Hop 变更超集 + Architecture Delta 彻底替代手搓 SVG 与 6-Tab 孤岛（高风险）

- **决策**：对标 openspec CLI 建立 resolve_archify_cli 硬依赖探测与健康 Node>=18 解析器，删除 logical_view.py 中 2800+ 行手搓 SVG 布局、内嵌 _wrap_pan_viewport 与时间轴播放器代码；将变更按注意力热力解缠结编译为 Archify Explainer（置顶 #answer 结论先行且严禁机器自评 SAFE/LOW RISK、左 @steps 因果步骤与精准代码 diff + 右 1-Hop 变更超集图并排、linkTerms 词图自动双向悬停聚光、1/N 原位步进条、点击节点打开原生 Semantic Passport）与全图 Architecture Delta（Before/Delta/After 模态抽屉）。
- **否决备选方案**：保留 Python 手搓 SVG 渲染器作为软依赖双轨回退（否决理由：长期背负两套完全异构的排版引擎与测试矩阵，且手搓布局无法根除边标签撞线、单词硬断行与字号缩略失真。）；继续维持按 ADR/架构/逻辑/工单/Diff 拆分的 6-Tab 结构仅美化配色（否决理由：违背空间邻近与解缠结认知规律，仍迫使人类在多个孤岛 Tab 之间人肉记忆对照架构承诺与代码改动。）
- **权衡**：运行环境须同 openspec 一样具备 Node>=18 与 archify CLI，换取经过严格几何净空与 10px 字号底线校验的高可读离线单文件证据控制台，并消减近三千行脆弱前端拼接代码。
- **承载叶**：`02-archify-console#02.1`

### ADR-2：单向 CanonicalReviewProjection 投影、6-Hash 真源信封 CAS 硬门与内容寻址 localStorage 保障七方真源对齐（高风险）

- **决策**：在 plan_ir.py 建立唯一规范化投影 build_canonical_review_projection 与 6-Hash 真源信封 compute_truth_envelope（封存 plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256），严禁对 HTML 或 .osmp/archify/*.json 执行反向 patch；编译期强制断言面板审阅单元集合等于 derive_review_units，前端 localStorage 按 <change>:<plan_sha>:<ce_sha> 内容寻址隔离，提交端对 /api/sign、/api/feedback、/api/rule 执行 CAS 原子核验，任一哈希失配立即返回 409 VIEW_STALE（osmp:视图真源过期）。
- **否决备选方案**：允许调用 archify patch explainer 直接局部改写已交付 HTML（否决理由：会使 HTML 与唯一契约真源 plan.json 发生双真源撕裂，直接违反 R36 派生文件零手改铁律。）；仅校验 plan_semantic_sha256 而不校验 probe/cand_tree/counterexamples 联合信封及 localStorage 版本前缀（否决理由：当工作树代码、动态探针或反例重跑更新时，旧页面仍可能提交过期裁决或复用上一版残留勾选绕过 R42 重审。）
- **权衡**：每次审阅提交多携带并核验 6 项 SHA-256 指纹字段，从物理上彻底根除跨时刻 TOCTOU 误签与同页多图统计口径分裂。
- **承载叶**：`01-truth-projection#01.1`, `02-archify-console#02.1`, `03-cas-feedback-server#03.1`

### ADR-3：阅读驱动焦点确认 + 原位划词/节点指纹批注驱动无状态局部返工闭环（零 state.json）（高风险）

- **决策**：提供 J/K/Space/C/Cmd+Enter 全键盘审阅流并打通 Archify CSS.highlights 划词指纹与图节点原位批注：0 异议且全焦点确认时走签字锁定；一旦存在 >=1 条批注，Stage-A 经 POST /api/feedback 或 CLI osmp feedback 写入绑定 target_semantic_sha256 的 .osmp/feedback.json，硬拦截 osmp sign 并由 osmp step 纯函数推导 OMEGA_PLAN_REPAIR（SUBSTATE: FEEDBACK_PENDING）指导主代理局部修 plan.json；Stage-B 批注直接作为结构化 notes[] 并入 .osmp/rulings.json 的 reject 项并失效对应工单收据。
- **否决备选方案**：维持仅支持打勾批准的单向审阅面板，异议靠人工切回终端手写描述（否决理由：丢失精确 unit_id、node_id 与引用文本指纹锚点，跨窗口解释成本高且极易导致主代理全盘重写已确认部分。）；引入可变 state.json 记录当前处于批注返工态还是待签字态（否决理由：违背 osmp 无状态纯函数推导铁律，且一旦人工编辑 plan.json 极易与指针文件失步死锁。）
- **权衡**：osmp.py 与 ephemeral_engine.py 增加约 160 行批注凭证核验与 CAS 路由逻辑，打通从单向打勾台到双向精准纠偏工作台的完整人机闭环。
- **承载叶**：`02-archify-console#02.1`, `03-cas-feedback-server#03.1`

## 架构组件端口与状态主权增量

- **strict_edges**：开启（闭合拓扑拦截未声明跨模块暗边）

### 模块与端口增量

| 模块 (Op) | 路径前缀 | 端口 (Op / Breaking) | 签名 | 公开符号 | 承载叶 |
|---|---|---|---|---|---|
| `verdict` (`keep`) | `scripts/verdict.py` | `verdict_exit` (`keep`, compat) | fail(lines, msg, rule) -> int / ok(lines, msg, rule) -> int | `fail`, `ok` | - |
| `leaf` (`keep`) | `scripts/leaf.py` | `ledger_reader` (`keep`, compat) | read_ledger(change_dir) -> list | `read_ledger` | - |
| `witness` (`keep`) | `scripts/witness.py` | `witness_gate` (`keep`, compat) | check_change(change_dir) -> tuple[int, list[str]] | `check_change` | - |
| `comments` (`keep`) | `scripts/comments.py` | `comments_gate` (`keep`, compat) | check_change(change_dir, root=None, files=None) -> tuple[int, list[str]] | `check_change` | - |
| `plan_ir` (`~ modify`) | `scripts/plan_ir.py` | `plan_ir_projection_and_envelope_api` (`~ modify`, compat) | build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict / compute_truth_envelope(change_dir, plan=None, repo_root=None) -> dict / derive_review_units(plan) -> list[dict] | `load_plan`, `validate_plan`, `semantic_hash`, `derive_review_checkpoints`, `derive_review_units`, `review_ack_digest`, `safe_archify_id`, `compute_truth_envelope`, `build_canonical_review_projection` | `01-truth-projection#01.1` |
| `plan_compile` (`keep`) | `scripts/plan_compile.py` | `plan_compiler_api` (`keep`, compat) | compile_change(change_dir, repo_root=None) -> tuple / check_drift(change_dir) -> tuple | `compile_change`, `check_drift` | - |
| `logical_view` (`~ modify`) | `scripts/logical_view.py` | `archify_console_compiler_api` (`~ modify`, compat) | resolve_archify_cli() -> tuple / render_html(change_dir, output_path=None) -> tuple / check_view_drift(change_dir) -> tuple / build_cli_commands(change_dir, sha, ack_token) -> dict | `resolve_archify_cli`, `render_html`, `check_view_drift`, `compute_work_orders`, `ready_work_orders`, `batch_by_wave_concurrency`, `lock_status_of`, `build_cli_commands` | `02-archify-console#02.1` |
| `ephemeral_engine` (`~ modify`) | `scripts/ephemeral_engine.py` | `ephemeral_v3_feedback_and_ruling_api` (`~ modify`, compat) | derive_v3_step_state(change_dir, repo_root=None) -> tuple / sign_v3(change_dir, given_sha, given_ack, repo_root=None) -> tuple / apply_rulings(change_dir, rulings_input, repo_root=None) -> tuple | `derive_v3_step_state`, `sign_v3`, `done_v3`, `cmd_probe`, `cmd_synth`, `apply_rulings`, `cmd_rule`, `cmd_fold`, `compute_cand_tree_sha256` | `03-cas-feedback-server#03.1` |
| `antipattern` (`~ modify`) | `scripts/antipattern.py` | `antipattern_diagnose` (`~ modify`, compat) | diagnose_lines(verdict_lines) -> list[str] / check_coverage(...) -> tuple | `diagnose_lines`, `check_coverage`, `report` | `03-cas-feedback-server#03.1` |
| `osmp` (`~ modify`) | `scripts/osmp.py` | `osmp_cas_review_and_feedback_api` (`~ modify`, compat) | cmd_step(change_dir, ...) / cmd_sign(change_dir, ...) / cmd_feedback(change_dir, feedback_input, ...) / create_review_http_server(change_dir, ...) | `cmd_step`, `cmd_sign`, `cmd_feedback`, `cmd_done`, `cmd_review_server`, `create_review_http_server`, `active_feedback_of` | `03-cas-feedback-server#03.1` |

### 依赖边增量

| 依赖边 | Op | 契约 | 理由 | 承载叶 |
|---|---|---|---|---|
| `plan_ir -> verdict` | `keep` | `verdict_exit` | 输出规划期契约校验判决规则号 | - |
| `leaf -> verdict` | `keep` | `verdict_exit` | 输出叶生命周期判决 | - |
| `witness -> verdict` | `keep` | `verdict_exit` | 输出承诺见证三分类判决 | - |
| `comments -> verdict` | `keep` | `verdict_exit` | 输出约束性注释登记判决 | - |
| `antipattern -> verdict` | `keep` | `verdict_exit` | 输出反模式覆盖与生命周期判决 | - |
| `plan_compile -> plan_ir` | `keep` | `plan_ir_projection_and_envelope_api` | 读取 Plan IR 编译物理 OpenSpec 四件套 | - |
| `plan_compile -> leaf` | `keep` | `ledger_reader` | 只读台账推导已证叶勾选态 | - |
| `plan_compile -> verdict` | `keep` | `verdict_exit` | 输出编译与防漂移判决 | - |
| `logical_view -> plan_ir` | `~ modify` | `plan_ir_projection_and_envelope_api` | 读取 CanonicalReviewProjection 同源投影与 6-Hash 真源信封单向编译 Archify Explainer 与 Architecture Delta | `02-archify-console#02.1` |
| `logical_view -> leaf` | `keep` | `ledger_reader` | 只读台账计算并发工单状态泳道 | - |
| `logical_view -> verdict` | `~ modify` | `verdict_exit` | 输出 view:计划缺失、view:archify依赖缺失 与 view:archify编译失败 硬门判决 | `02-archify-console#02.1` |
| `ephemeral_engine -> plan_ir` | `~ modify` | `plan_ir_projection_and_envelope_api` | 校验 v3 计划语义哈希与 6-Hash 真源信封一致性 | `03-cas-feedback-server#03.1` |
| `ephemeral_engine -> logical_view` | `keep` | `archify_console_compiler_api` | 惰性读取 lock_status_of、ready_work_orders 与重绘审阅台 | - |
| `ephemeral_engine -> verdict` | `keep` | `verdict_exit` | 输出 v3 沙箱、校准器与反例裁决判决 | - |
| `osmp -> plan_ir` | `~ modify` | `plan_ir_projection_and_envelope_api` | 在 /api/status、/api/sign、/api/feedback、/api/rule 实时计算并 CAS 比对 6-Hash 真源信封与审阅单元集合 | `03-cas-feedback-server#03.1` |
| `osmp -> plan_compile` | `keep` | `plan_compiler_api` | 步进与签字时触发物理四件套单向编译与防漂移校验 | - |
| `osmp -> logical_view` | `~ modify` | `archify_console_compiler_api` | 调用 Archify 证据控制台渲染器、校验视图清单并在 127.0.0.1 服务内存注入会话配置 | `03-cas-feedback-server#03.1` |
| `osmp -> ephemeral_engine` | `~ modify` | `ephemeral_v3_feedback_and_ruling_api` | 驱动支持未决批注拦截与 Stage-B 原位批注透传的 v3 步进、签字与裁决回路 | `03-cas-feedback-server#03.1` |
| `osmp -> antipattern` | `~ modify` | `antipattern_diagnose` | 对视图真源过期 CAS 冲突、存在未决批注拒签及 Archify 依赖异常输出四要素诊断 | `03-cas-feedback-server#03.1` |
| `osmp -> comments` | `keep` | `comments_gate` | 交单与收尾期校验约束性注释见证 | - |
| `osmp -> witness` | `keep` | `witness_gate` | 签字后校验承诺见证三分类闭合 | - |
| `osmp -> leaf` | `keep` | `ledger_reader` | 触发叶级运行器核验与台账写入 | - |
| `osmp -> verdict` | `~ modify` | `verdict_exit` | 输出 osmp:视图真源过期 与 osmp:存在未决批注 等硬门判决 | `03-cas-feedback-server#03.1` |

### 状态主权表（Authority / Projection）

| 状态ID | 类型 | Op | 载体 | 承载模块 | derived_from | invalidated_by | rebuilt_by | 承载叶 |
|---|---|---|---|---|---|---|---|---|
| `plan_source` | `authority` | `keep` | `openspec/changes/<top>/plan.json` | `plan_ir` | - | - | - | - |
| `sign_lock` | `authority` | `~ modify` | `openspec/changes/<top>/.osmp/plan.lock.json` | `osmp` | - | - | - | `03-cas-feedback-server#03.1` |
| `feedback_receipt` | `authority` | `+ add` | `openspec/changes/<top>/.osmp/feedback.json` | `osmp` | - | - | - | `03-cas-feedback-server#03.1` |
| `rulings_receipt` | `authority` | `~ modify` | `openspec/changes/<top>/.osmp/rulings.json` | `ephemeral_engine` | - | - | - | `03-cas-feedback-server#03.1` |
| `execution_ledger` | `authority` | `keep` | `openspec/changes/<top>/acceptance/ledger.tsv` | `leaf` | - | - | - | - |
| `logical_plan_html` | `projection` | `~ modify` | `openspec/changes/<top>/LOGICAL_PLAN.html` | `logical_view` | plan_source + sign_lock + feedback_receipt + rulings_receipt + execution_ledger | lock_status_of 检测到 6-Hash 真源信封变化、批注落盘或视图清单失配 | render_html 调用 archify finalize explainer 单向原子重编并注入 OSMP Decision Dock | `02-archify-console#02.1` |
| `architecture_delta_html` | `projection` | `+ add` | `openspec/changes/<top>/.osmp/archify/ARCHITECTURE_DELTA.html` | `logical_view` | plan_source | lock_status_of 检测到架构模块、端口或契约边语义哈希变化 | render_html 调用 archify compare architecture 单向原子重编 Before/Delta/After 拓扑图 | `02-archify-console#02.1` |
| `physical_openspec_docs` | `projection` | `keep` | `proposal.md + design.md + tasks.md + specs/*/spec.md + claims.tsv + derived.tsv` | `plan_compile` | plan_source + execution_ledger | check_drift 检测到 plan.json 语义变更或已证叶集合变化 | compile_change 单向确定性重编物理四件套 | - |

## 核心逻辑增量（时序分叉与状态机异常三态）

#### 时序分叉 SEQ-ARCHIFY-CONSOLE-AND-FEEDBACK-LOOP：Archify 一页式证据控制台审阅、6-Hash CAS 核验与双向原位批注返工闭环分叉对比

- **参与者**：Omega、osmp、logical_view、archify、HumanReviewer | **等价性**：`behavioral_change` | **承载叶**：`01-truth-projection#01.1`, `02-archify-console#02.1`, `03-cas-feedback-server#03.1`
- **共享前置（shared_prefix）**：`Omega -> osmp`: 调用 osmp step 汇总 plan.json、probe.json、git diff 与 counterexamples.json 计算 6-Hash 真源信封
- **分叉点（divergence_point）**：审阅面板渲染架构、多方数据一致性保障与人类异议纠偏闭环

| 维度 | 变更前（Before） | 变更后（After） |
|---|---|---|
| 守卫条件 | 旧版由 Python 手搓 SVG、堆叠 45% 首屏顶栏与 6-Tab 孤岛，无 6-Hash CAS 视图防过期门控且仅支持单向机械打勾 | 新版经 CanonicalReviewProjection 单向编译并调 archify finalize/compare 硬校验，支持阅读即确认与原位划词/节点批注返工 + 6-Hash CAS 防过期核验 |
| 控制流分支 | `logical_view -> HumanReviewer`: 输出 6-Tab 孤岛、内嵌滚轮劫持缩放框与时间轴播放器，出现边标签叠压与单词硬断行（审阅者被迫跨 Tab 人肉拼凑架构图与代码 Diff，效率反降）；`HumanReviewer -> Omega`: 发现设计不妥无法原位批注，只能关闭页面切回聊天手写长段说明；过期页面提交亦无 6-Hash CAS 拦截（极易触发全盘重写或跨时刻误签） | `logical_view -> archify`: 按注意力热力编译 Explainer（#answer 结论先行 + 左 Steps/Diff 右 1-Hop 超集图）与 Architecture Delta 并过几何净空及双射校验（原子交付单文件离线 HTML，内嵌 6-Hash #osmp-truth-envelope，localStorage 按真源哈希隔离）；`HumanReviewer -> osmp`: J/K/Space 顺流确认焦点调 POST /api/sign（或 Stage-B /api/rule），或划词/点节点留批注调 POST /api/feedback 写 .osmp/feedback.json（服务端 CAS 比对 6-Hash（过期返 409 VIEW_STALE）；存在批注时阻断签字并由 osmp step 路由 OMEGA_PLAN_REPAIR 驱动局部修订） |

- **共享收尾（shared_suffix）**：`osmp -> Omega`: 全焦点确认且零未决异议时原子落锁 .osmp/plan.lock.json（或 Stage-B .osmp/rulings.json）推进下一状态机阶段

#### 状态机 SM-TRUTH-ALIGNED-REVIEW-CONSOLE：真源对齐的一页式证据控制台审阅、批注返工与 CAS 落锁状态机

- **状态集**：`ARCHIFY_COMPILED_UNSIGNED`, `FEEDBACK_BLOCKED_REPAIR`, `SIGNED_LOCKED`, `STAGE_B_RULING_PENDING`, `STAGE_B_RULED`
- **不变量**：
  - □ LOGICAL_PLAN.html 与 ARCHITECTURE_DELTA.html 100% 由 CanonicalReviewProjection 经 archify CLI 单向编译，严禁反向 patch 或手改（✗R36）
  - □ 编译期恒有 set(rendered_panel_unit_ids) == set(derive_review_units(plan)) 且零外部 http(s) 脚本/样式引用、零 emoji
  - □ 任一提交请求携带的 6-Hash 真源信封与磁盘实时真源不一致时，服务端必返 409 VIEW_STALE（osmp:视图真源过期 ✗R29）且零落盘副作用
  - □ 凡 .osmp/feedback.json 非空且 target_semantic_sha256 等于当前 plan_semantic_sha256，osmp sign 必拒签（osmp:存在未决批注 ✗R42）且 osmp step 唯一推导 OMEGA_PLAN_REPAIR

| 转移 | 状态迁移 | 事件 / 守卫 / 动作 | 异常后置 disk | 异常后置 memory | 异常后置 retry | 承载叶 |
|---|---|---|---|---|---|---|
| `T-ARCHIFY-ATOMIC-COMPILE` (`+ add`) | `FEEDBACK_BLOCKED_REPAIR -> ARCHIFY_COMPILED_UNSIGNED` | `Omega 按批注局部修订 plan.json 推进 semantic_sha256 后运行 render_html / osmp step` / resolve_archify_cli 就绪 ∧ archify finalize explainer 与 compare architecture 校验 exit 0 ∧ unit_id 双射断言通过 / 在 .osmp/archify/ 暂存并通过全部校验后 os.replace 原子替换 LOGICAL_PLAN.html 与 ARCHITECTURE_DELTA.html，写入 view-manifest.json 并切换全新 localStorage 命名空间 | 清理暂存候选文件，保留既有 LOGICAL_PLAN.html 与 manifest 字节不变 | 记录精确 archify diagnostics 或依赖缺失规则号（view:archify依赖缺失 / view:archify编译失败）并返回非零退出码 | 安装修复 archify 或修正输入契约后重跑 render_html 幂等生成完全一致字节 | `01-truth-projection#01.1`, `02-archify-console#02.1` |
| `T-SUBMIT-INLINE-FEEDBACK` (`+ add`) | `ARCHIFY_COMPILED_UNSIGNED -> FEEDBACK_BLOCKED_REPAIR` | `POST /api/feedback 或 validate.sh osmp feedback <change-dir> --feedback-json` / 会话令牌合法（在线） ∧ 请求 6-Hash 信封与当前磁盘真源 CAS 一致 ∧ items 非空且含精确锚点 / 原子写入绑定 target_semantic_sha256 的 .osmp/feedback.json（若同哈希锁存在则吊销），使 osmp step 进入 OMEGA_PLAN_REPAIR (FEEDBACK_PENDING) | 令牌错误、6-Hash 过期或 items 非法时拒绝写入或覆盖 .osmp/feedback.json | 返回 403/409/400 JSON 及四要素诊断，保持服务会话存活供审阅者刷新或修正 | 刷新至最新真源视图重新锚定批注提交即可幂等写入 | `02-archify-console#02.1`, `03-cas-feedback-server#03.1` |
| `T-CAS-DIRECT-SIGN` (`~ modify`) | `ARCHIFY_COMPILED_UNSIGNED -> SIGNED_LOCKED` | `POST /api/sign 或 validate.sh osmp sign` / 6-Hash 信封 CAS 一致 ∧ 当前哈希无未决 feedback.json ∧ approved_units 100% 覆盖 derive_review_units ∧ 首日红锚为红 / 原子写入 .osmp/plan.lock.json 并重编物理四件套与 SIGNED 态证据控制台 | 视图过期（409）、存在未决批注或漏批任一焦点时拒绝创建或改写 plan.lock.json | 返回精确规则号（osmp:视图真源过期 / osmp:存在未决批注 / osmp:审阅焦点未确认）与四要素诊断 | 清除异议或刷新确认全部焦点单元后再次提交即幂等落锁 | `01-truth-projection#01.1`, `03-cas-feedback-server#03.1` |
| `T-CAS-STAGE-B-RULE` (`~ modify`) | `STAGE_B_RULING_PENDING -> STAGE_B_RULED` | `POST /api/rule 或 validate.sh osmp rule（支持携带 reject 原位批注 notes[]）` / 6-Hash 信封 CAS 匹配当前 plan_sha256/cand_tree_sha256/counterexamples_sha256 ∧ 硬阻断未豁免 ∧ waive/fold_as_law 满足 R48 / 将三态裁决与原位批注 notes[] 原子落盘至单一 .osmp/rulings.json，若含 reject 则失效关联工单收据并将精确批注透传回 S2 返工提示 | 信封过期或违反 R48 时拒绝写入 .osmp/rulings.json 且不误删既有已证工单收据 | 返回 409 VIEW_STALE 或 400 osmp:反例裁决非法 诊断信息 | 刷新对齐最新反例快照并补全必填理由或定律目标后重交即幂等生效 | `02-archify-console#02.1`, `03-cas-feedback-server#03.1` |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-truth-projection | 在 scripts/plan_ir.py 实现 safe_archify_id、compute_truth_envelope 与 build_canonical_review_projection，保证全局 1:1 稳定 ID、1-Hop 诱导子图、分桶统计计数与 derive_review_units 严格同源闭合 | 无 | 02-archify-console、03-cas-feedback-server | plan_ir.safe_archify_id(raw_id) -> str / plan_ir.compute_truth_envelope(change_dir, plan=None, repo_root=None) -> dict / plan_ir.build_canonical_review_projection(plan, probe=None, git_diff=None, counterexamples=None) -> dict | 禁止在 plan_ir 中导入 osmp/logical_view/ephemeral_engine，禁止输出 SAFE/LOW RISK 等机器越权风险评语，禁止有损截断任何端口签名或状态字段 |
| 02-archify-console | 重写 scripts/logical_view.py 删除手搓 SVG/6-Tab/播放器代码，接入 resolve_archify_cli 硬依赖与 archify finalize explainer / compare architecture 原子编译，注入极薄 OSMP Decision Dock（单行顶栏、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流、划词/节点原位批注、Stage-B 三态裁决与 Architecture Delta 抽屉）并同步更新视图单测 | 01-truth-projection#01.1 | 04-docs-checkcov-e2e | logical_view.resolve_archify_cli() -> tuple / logical_view.render_html(change_dir, output_path=None) -> tuple / logical_view.check_view_drift(change_dir) -> tuple | 禁止保留 6-Tab 孤岛、_wrap_pan_viewport 滚轮劫持框或时间轴重型播放器，禁止在 archify 缺失或失败时静默回退手搓 HTML，禁止外部 CDN 引用或 emoji 字符，禁止把会话令牌落盘静态 HTML |
| 03-cas-feedback-server | 升级 scripts/osmp.py、scripts/ephemeral_engine.py、scripts/antipattern.py 与 references/anti-patterns/registry.tsv，实现 /api/status 实时 6-Hash 输出、/api/sign 与 /api/feedback 与 /api/rule 的 409 VIEW_STALE CAS 硬门、osmp feedback CLI、未决批注拒签并路由 OMEGA_PLAN_REPAIR，以及 Stage-B reject 原位批注 notes[] 落盘与工单收据失效 | 01-truth-projection#01.1 | 04-docs-checkcov-e2e | osmp.cmd_feedback(change_dir, feedback_input, repo_root=None) -> tuple / osmp.active_feedback_of(change_dir, plan_sha) -> Optional[dict] / POST /api/feedback {token, envelope, items} | 禁止创建或读取任何 state.json，禁止在存在同哈希未决 feedback.json 时放行 osmp sign，禁止在 6-Hash 信封失配时落盘任何锁或裁决文件 |
| 04-docs-checkcov-e2e | 在 scripts/rules.tsv 登记四条新规则负例通过 checkcov 变异击杀，更新 SKILL.md、apply-orchestration.md、review-checklist.md 与 scripts/validate.sh 接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 协议，重编本变更 Archify 证据控制台并全通直译锚与 selftest | 02-archify-console#02.1、03-cas-feedback-server#03.1 | 无 | scripts/validate.sh osmp feedback <change-dir> --feedback-json '<json>' / scripts/validate.sh checkcov scripts/rules.tsv | 禁止遗漏任何新增 verdict 规则的 rules.tsv 降级击杀登记，禁止破坏 C26/C36/C41/C45 既有文档接线断言，禁止篡改已锁定的首日症状锚测试文件 AST |

## D3 波次表

| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |
|---|---|---|---|
| W1 | 01-truth-projection#01.1 | 拓扑波次自动推导与触碰集合单 | S5 主动审阅 --ack 签字与首日红在档 |
| W2 | 02-archify-console#02.1 ∥ 03-cas-feedback-server#03.1 | 拓扑波次自动推导与触碰集合单 | W1 前置叶完成落账 |
| W3 | 04-docs-checkcov-e2e#04.1 | 拓扑波次自动推导与触碰集合单 | W2 前置叶完成落账 |

## D4 合并规则

### 叶级精确写面

- `01-truth-projection#01.1`：`scripts/plan_ir.py`, `tests/test_plan_ir.py`
- `02-archify-console#02.1`：`scripts/logical_view.py`, `tests/test_logical_view.py`, `tests/test_diagram_review_direct.py`, `tests/test_arch_logic_delta_direct.py`
- `03-cas-feedback-server#03.1`：`scripts/osmp.py`, `scripts/ephemeral_engine.py`, `scripts/antipattern.py`, `references/anti-patterns/registry.tsv`, `tests/test_osmp_stepper.py`, `tests/test_v3_review_and_concurrency.py`, `tests/test_v3_ephemeral_e2e.py`
- `04-docs-checkcov-e2e#04.1`：`scripts/rules.tsv`, `scripts/validate.sh`, `SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `tests/test_docs_wiring.py`, `tests/test_antipattern.py`

### 架构禁止依赖边

- 禁止依赖边 `plan_ir -> osmp`：唯一契约与投影底座严禁反向导入顶层步进与 HTTP 微服务端
- 禁止依赖边 `plan_ir -> plan_compile`：唯一契约与投影底座严禁反向导入物理文档编译器
- 禁止依赖边 `plan_ir -> logical_view`：唯一契约与投影底座严禁反向导入 Archify HTML 渲染层
- 禁止依赖边 `plan_ir -> ephemeral_engine`：唯一契约与投影底座严禁反向导入 v3 沙箱引擎
- 禁止依赖边 `plan_compile -> osmp`：物理编译器严禁反向导入顶层步进门面
- 禁止依赖边 `plan_compile -> logical_view`：物理文档编译器与 Archify HTML 渲染层正交隔离，禁止互相导入
- 禁止依赖边 `logical_view -> osmp`：Archify 证据控制台编译器严禁反向导入顶层步进与 HTTP 服务端
- 禁止依赖边 `logical_view -> plan_compile`：Archify 证据控制台编译器只读 Plan IR 与台账，禁止导入物理编译器
- 禁止依赖边 `antipattern -> osmp`：反模式诊断底座严禁反向导入顶层步进门面

## D5 三级验收

- 一级直译症状锚：`python3 -m unittest tests.test_archify_evidence_console_direct -v`（首日红日志 `acceptance/red/archify-evidence-console-day1.log`）
- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合
- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账

## 约束

- [C46] (MUST, witness=test) 单一规范化投影 CanonicalReviewProjection、全局 1:1 稳定 ID 同构与 6-Hash 真源信封计算：当 从 Plan IR、probe.json、工作树代码快照与 counterexamples.json 构建审阅投影与真源信封，则 导出全局唯一稳定 Archify ID、同源分桶爆炸半径计数、1-Hop 诱导子图与 100% 闭合 derive_review_units 的面板映射，并确定性计算 6-Hash 真源信封（plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256）
- [C47] (MUST, witness=test) 基于 Archify 硬依赖的一页式 Explainer 证据控制台、Architecture Delta 三态图与零孤岛双向交互：当 调用 logical_view.render_html 编译 Stage-A 与 Stage-B 离线审阅台，则 硬校验 archify CLI 就绪（缺失报 view:archify依赖缺失），单向编译并通过 archify finalize explainer 与 compare architecture 校验（失败报 view:archify编译失败 且不污染目标文件），原子输出零外部 CDN、零 emoji、零 6-Tab 孤岛、零重型播放器、零截断的单轴证据控制台（含 #answer 结论先行、左 Steps/Diff 右 1-Hop 超集图、Architecture Delta 模态抽屉、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流及划词/节点原位批注），并落盘 .osmp/archify/view-manifest.json 支持 check_view_drift
- [C48] (MUST, witness=test) 6-Hash CAS 视图防过期门控（409 VIEW_STALE）、.osmp/feedback.json 无状态返工回路与 Stage-B 批注并入裁决：当 通过 osmp review（/api/status、/api/sign、/api/feedback、/api/rule）或 CLI（osmp sign、osmp feedback、osmp rule、osmp step）提交审阅动作，则 实时比对请求 6-Hash 信封与磁盘真源（失配返 409 osmp:视图真源过期 ✗R29），Stage-A 批注写入绑定 target_semantic_sha256 的 .osmp/feedback.json 后硬拦截 osmp sign（osmp:存在未决批注 ✗R42）并驱动 v2/v3 osmp step 纯函数返回 OMEGA_PLAN_REPAIR（FEEDBACK_PENDING）直至 plan.json 哈希演进，Stage-B reject 原位批注 notes[] 原子写入 .osmp/rulings.json 并失效关联已证工单收据
- [C49] (MUST, witness=test) 新增四条规则 checkcov 降级击杀闭合、技能四件套文档接线 Archify 证据控制台及自举端到端验收：当 运行 checkcov、antipattern coverage、test_docs_wiring 与端到端直译症状锚，则 scripts/rules.tsv 完整登记 view:archify依赖缺失、view:archify编译失败、osmp:视图真源过期、osmp:存在未决批注 并 100% 击杀降级变异，SKILL.md、apply-orchestration.md、review-checklist.md、scripts/validate.sh 完整接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 真源对齐协议且兼容 C26/C36/C41/C45，本变更自举产物与全仓 selftest 全绿
