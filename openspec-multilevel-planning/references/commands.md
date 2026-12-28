# ⚙ 强制调用（完整说明）

由 [SKILL.md §四](../SKILL.md) 索引；执行任一命令前读本文件对应条目。

□ ⚙exit0 = 卫条件唯一判据 □ 机器可拦项→⚙ ；语义偏差→S5 人审∨M'' 审

□ 工具边界 ≔ ⚙ 只判结构/字面在场（`sub` 传**域目录**，顶层走 `review`；逐叶锚由 ⚙anchors 判形（命令非空、三锚同行、正负锚名进命令、消费者锚 路径#记号 可解析——路径先按仓根解析，仓根没有时依 `CLOSURE_EXTRA_ROOTS` 各扩展根依次解析），锚的语义质量仍归 S5 c10；`closure` 只判声明、引用与证据项在场，post_* 三态条件充分性归 S5 c13/M''/独立审计）——⊘ 以 ⚙绿 宣称语义正确
□ 语义偏移（保证强度漂移，如「有界」滑成无条件保证）≡ 条件语义问题，检测分四层：①锚作法院（正常绿锚＋故障可破锚成对钉死语义，措辞越界即与锚矛盾）②承诺登记表＋引用闭合（每条性质 id/claim/condition/anchors，canonical 家唯一，他处只引用）③强度词扫描器＝发现清单（warn-only，词表可绕过 ⊘ 当门）④条件充分性归 S5 c11 与 M'' 人审，永不宣布风险消除
□ 审核收敛 ✗R41 ≔ 每轮派发前冻结审核包络{待验声明，T，不变量，排除，探针预算，收敛判据}；blocker 入 frontier，包络外观察入 observations，同根因变体合并；放行须包络全覆盖+frontier 空+根因关闭+观察处置（[apply §十一](apply-orchestration.md)）
□ 节点短标（可选，推荐）≔ `plan.json` 可在 `architecture.modules[].label`、时序步 `{from,to,action,label}`、`fork.divergence_label`（≤ 7 字宽）与 `fork.merge_label` 写作者预置图节点短标（显示宽度 ≤ 8 个中文字宽，英文按半宽计，超宽由 `plan_ir` 拦截）；未写时编译器按显示宽度自动收束，英文标识符整词保留或整词舍弃、绝不劈半。长英文标识符密集的模块/分叉点应写短标，否则自动收束可能丢失核心词。短标计入 `semantic_sha256`，签字后改动需重签；仅重绘页面（`osmp view`）不影响签字。
□ 四幕高层设计与核心算法审阅台 ≔ S2–S3 规划推荐并在 `plan.json` 声明 `design_brief`（物理分离人类高层审阅层与机器围栏契约层，历史旧计划自动去噪兼容投影），由 `plan_ir` 强制执行三重静态硬门：`plan:高层简报失格`（必填段与字数预算校验）、`plan:核心算法披露缺失`（每项核心算法完整披露「输入前提 → 核心判据/状态分支 → 边界与正确性不变量」3~6 步三要素机理与已声明承载叶映射）、`plan:高层混入编码噪音`（拦截文件路径、函数参数签名、`key=value` 与 `domain#leaf` 叶号混入高层描述，支持无路径分隔符的 `Node.js` 等生态技术专名豁免）；S5 `LOGICAL_PLAN.html` 主视口控制在 2~3.5 屏（1440×900 下 ≤ 3200px）并按顶栏及 `J`/`K`/`Space` 焦点流同序固定为四幕：①变更背景与目标（`#answer` / `act-1-background`，首幕纯中文披露常驻核心端到端套件 `core_suite` 守护态势）→ ②高层架构全景（`act-2-architecture`，左人话因果导览 + 右常驻紧凑概念图 `.guided` 左右同屏并排）→ ③核心算法与关键机制（`act-3-algorithms`，左 3~6 步三要素机理卡 + 右常驻流程图 `.guided` 左右同屏并排）→ ④关键方案取舍与外部影响（`act-4-tradeoffs` / `#panel-tradeoffs-impact` 单张原生满宽 `comparison` 方案取舍表）；主视口完全委托单次 Archify 原生 `.guided` 全亮画布与第四幕原生满宽 `comparison` 方案取舍表（零二次抠图、零常驻 `.focusing` 置灰、零底层枚举三态回漏）；`LOGICAL_PLAN.html` 与 `.osmp/archify/*.html` 属于按需编译、`.gitignore` 忽略不入库的 `Projection` 派生物（严禁随归档提交入 Git）；端口函数签名、公开符号、保留模块明细、异常三态 `DISK`/`MEM`/`RETRY`、`#work-orders-dag` 波次泳道与`core_suite` 完整契约与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的唯一折叠附录 `<details id="osmp-contract-appendix">`（完整契约收底 `#osmp-contract-appendix`），同时统一 `[C 批注]` 入口（隐藏冗余追问按钮、恢复图节点原生点击检视、支持批注草稿单条编辑 `data-edit-note` 与删除 `data-del-note` 并按 `state.notes.length` 回退签字态）
□ 常见结构 FAIL（已拦项自查）：验证并入 `- [ ]` 行内（缩进续行=红）｜ORCHESTRATION 用「一、结论/二、编排四问/三、明细/四、台账」字面｜域 proposal 四要素含「接口面」｜逐叶锚缺项（命令为空、三锚不同行、命令漏点名锚、消费者锚不可解析）｜一级 tasks 混入叶形行｜已勾叶无台账凭据（台账存在时）
□ 归档级联（实测）：`openspec archive` CLI 只合**一级** delta，二级域 delta 须人工转正主 spec（原字节搬运，禁 `## ADDED` 直写；直写 `#### Scenario:` 规格的变更在转正主 `openspec/specs/`、刷新 `leaf guard` 与编译勾选 `F4` 后，以 `openspec archive <name> --yes --skip-specs --no-validate` 归档）；转正后主 spec **首次进入** spec-hygiene/doc-links/doc-budget 扫描集 ⇒ 归档提交前预跑 `check-openspec.sh`＋`check_spec_hygiene.py`＋`check_doc_budget.py`（规格转正的结构增长走 raises 具名登记）；hygiene 是变异门 control，红则 mutations 作废并连坐 required/preflight。归档目录冻结：`claims`/`verify` 按活跃路径三层深度与变更名解析，全通凭据与 F 勾选须在 `archive` **之前**落盘冻结，否则凭据只能记在 PR/commit（只附勘误不改写）

□ 单按钮喂食器（`v3` 双树临时对抗与结构折叠 + 向后兼容 `v2` + 零 `state.json` 第二真相 + 任务类型路由）：以 `plan.json`（`v3` `schema_version: 3` 含 `expected_breaks` 与按文件分叶契约，向后兼容 `v2` 与 `plan.yaml`，已废弃 `v1` `dataflow`/`allow_edges`；与 `openspec/topology.json` 单源支持常驻核心端到端套件 `core_suite`，孤儿 `golden/` 未纳管报 `plan:核心套件契约非法`）为唯一结构化计划真源——建模 `adrs`、组件端口签名（`ports`/`symbols`）、带 `op` 的契约依赖边与 `strict_edges`、`state_ownership`（`Authority`/`Projection` 状态主权）及双核心逻辑 `core_logic`（对齐控制流分叉 `sequences` 与扩展状态机 `state_machines` 异常后置 `failure_post`（`disk`/`memory`/`retry`）三态），一切非 `keep` 增量绑定承载 `leaves`（`✗R43`）；向上渲染自包含离线交互式网页 `LOGICAL_PLAN.html`（C4 渐进披露四视图与五类零 CDN 原生 `SVG` 图表：置顶 Why & ADR 方案对比流图、同构叠加分层拓扑+圆柱真源派生架构与状态主权染色 Diff `SVG`、核心逻辑对齐参与者泳道时序分叉图与有向转移弧+三色胶囊状态机三态 Diff `SVG`、末位跨波次工单依赖 DAG `SVG`，并在各决策图右上角提供按单元聚合的原位点批审阅开关与 Stage-A 签字 / Stage-B 反例裁决双态视图），向下单向编译物理四件套。任何时刻运行 `scripts/validate.sh osmp step <change-dir>` 纯函数推导当前唯一动作（v3 覆盖 `S0_NEED_PROBE -> S1_DIFF_PLAN_AND_SIGN -> S2_SANDBOX_EXEC -> S3_BLIND_ADVERSARY_SYNTH -> [human > 0: S4_COUNTEREXAMPLE_RULING | human == 0: 零打扰直通] -> S5_READY_TO_FOLD` 及超 `MAX_RETRY = 2` 熔断 `FUSE_HALTED`），并在头部固定返回 **`NEXT_TASK_TYPE`**、**`EXECUTOR_ROLE`**（`OMEGA` / `SUBAGENT` / `HUMAN_VIA_OMEGA`）、可选 **`RECOMMENDED_SUBAGENT`** 与 **`OMEGA_GUIDANCE`**，且在签字检查点终端输出绑定真实绝对路径的 `osmp review` 启动命令与掩码静态签字命令而绝不直吐 `--ack` 明文（防橡皮图章盲签 `✗R42`）；人类可运行 `scripts/validate.sh osmp review <change-dir>` 启动本地 `127.0.0.1` 一次性会话令牌微服务端（内存态注入令牌绝不写入磁盘静态 HTML）在网页完成全部图表单元原位点批后直调 `POST /api/sign` 一键直签（Stage-B 调 `POST /api/rule` 裁决反例），或以 `file://` 离线打开全选解锁绑定真实绝对路径的 `scripts/validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>` 双模回退命令双凭证锁定 `semantic_sha256`、`ack_digest` 与首日红锚 AST（v3 同时挂只读 `tree-base` 证 `harness/symptom_witness` 为红）；子代理完成工单运行 `scripts/validate.sh osmp done <change-dir> --order <WO>`（及 v3 `osmp synth` / v2 终态 `F` 收尾门）以 AST 实测架构精化围栏（`op=remove` 删除边清零、`strict_edges` 未声明跨模块暗边拦截、`add`/`modify` 及在盘 `keep` 端口 `symbols` 真实声明，`✗R43`）与零驻留单变更测试围栏（`✗R45`，仅对 `core_suite.case_paths` 定向开窗并拦截未经 `modify`/`remove` 删减核心用例），输出 `R01–R48`（兼容 `v2` `R01–R43`）四要素诊断处方及交回 Ω 的下一步类型。
□ **按文件分叶与单波并发度合批铁律（`✗R44`）**：
- **按文件分叶（File-level leaf granularity）**：v3 `plan_ir` 硬门控强制**一具体生产文件一叶**（禁止目录前缀 `touches`，无 `atomic_reason` 禁止单叶塞入多文件 `✗R44`）。
- **按叶编排（Leaf-level dependency DAG）**：禁止粗粒度整域 `domain.depends_on` 制造全叶串行栅栏，一切前置依赖精确下沉至 `leaf.depends_on`（`✗R44`）。
- **合批唯一考量点 = 单波并发度（最小单批有效变更量）**：彻底废除按域、按目录簇、按 spec 场景的过早合批；除物理同文件写面互斥外，只要单叶体量达标（`weight >= min_batch_weight`）或单波独立叶可撑起充分并发（`>= 3`），严格 **1 叶 = 1 并发工单零合批**；仅在碎叶变更内容过少（`weight < min_batch_weight`）或单波总叶数 `< 3` 且均为微小改动时，才按均衡装箱合并碎叶，以在保住单波最大并发度的同时避免单次派发内容过少。
□ **现代 H5 高时维信息熵多模态审阅（`LOGICAL_PLAN.html`，遵循 `GoogleChrome/modern-web-guidance`）**：
- **零截断铁律**：严禁任何端口签名、状态、触碰文件列表或源码 Diff 的省略截断，100% 变更内容写入离线自包含 DOM。
- **多模态三通道提升时维信息熵**：①**时间/动画帧通道**：View Transitions API（`$S_t \leftrightarrow \Delta \leftrightarrow S_{t+1}$` 拓扑平滑形变）+ Web Animations API（时序/状态机/反例分叉时间轴脉冲步进播放器），以每秒帧量传达动态因果；②**空间拓扑通道**：`scroll-axis-lock: none` 二维无锁平移画布 + `Macro/Meso/Micro` 三级语义缩放 + 原生 `[popover]` 锚点探照灯，以每秒实体-关系量传达边界主权与 `probe.json` 隐式暗耦合边；③**全量代码 Diff 与 `Cmd+F` 穿透检索通道**：原生 `<details name>` 互斥手风琴 + `hidden="until-found"` / `beforematch` 自动展开 + 全量真实 `git diff` 检视，大幅压降首屏散文阅读负担。

| `NEXT_TASK_TYPE` | `EXECUTOR_ROLE` | 执行主体与主代理 Ω 标准路由动作 |
|---|---|---|
| `SUBAGENT_PROBE_SYNTH` | `SUBAGENT` (`probe`) | v3 `S0_NEED_PROBE`：Ω 派 `probe` 在仓外 `Sandbox_ephemeral/harness/` 合成 `probe_slice` & `probe_trace`（消费可选 `openspec/entry-seeds.json`），执行 `validate.sh osmp probe <change-dir>` 产 `.osmp/probe.json` |
| `OMEGA_PLAN_REPAIR` / `OMEGA_DRIFT_RECONCILE` | `OMEGA` | Ω 亲修 `plan.json` 规划期反模式（含 `✗R43/R44` 门控违例）与 `harness/symptom_witness`，或还原被私改派生文件 / `osmp compile` 同步真源（`✗R36`），再跑 `osmp step` |
| `HUMAN_SIGN_CHECKPOINT` / `HUMAN_DRIFT_RULING` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v3 `S1_DIFF_PLAN_AND_SIGN` / v2 `S5`）：引导人类运行 `validate.sh osmp review <change-dir>`（本地 `127.0.0.1` 一次性会话令牌微服务端）在 Stage-A `LOGICAL_PLAN.html` 五类 `SVG` 图表右上角完成原位点批后经 `/api/sign` 网页一键直签，或 `file://` 离线审阅全选解锁绑定真实绝对路径的 `osmp sign <change-dir> --sha256 <hex> --ack <hex>` 双模回退签字（终端不直吐 `--ack`；v3 同时挂只读 `tree-base` 证 `symptom_witness` 为红；漂移须回退或请示重签，`⊘` 盲签/代签 `✗R29/R42`） |
| `SUBAGENT_DAY1_RED` | `SUBAGENT` (`implement`) | v2 兼容：Ω 分派 `implement` 子代理落地或复跑首日直译症状红锚并落盘失败红日志（`⊘` mock 被测模块 `✗R14/R33`） |
| `SUBAGENT_IMPLEMENTATION` | `SUBAGENT` (`implement`) | v3 `S2_SANDBOX_EXEC` / v2 `S6`：Ω 按九要素派发令并发分派 `implement`（每张 `WORK_ORDER` 一名，`⊘` 主代理亲自写叶代码；v3 只写生产代码至 `Tree_cand`、零驻留单变更测试 `✗R45`（仅对 `core_suite.case_paths` 定向开窗并拦截未经 `modify`/`remove` 删减核心用例），临时验证写 `harness/wo_<id>_verify` 且严禁串联全仓慢测）；子代理经 `osmp done` 过单脚本局部快验耗时硬预算门禁（默认 `15s` / `OSMP_WO_VERIFY_MAX_SEC`，超时以 `[osmp:探针脚本失格]` 阻断）交单落 `.osmp/proven/<WO>.json`（含 `verify_elapsed_sec`）并回报五段战报 |
| `SUBAGENT_FENCE_REPAIR` / `OMEGA_RESYNC_STEP` | `SUBAGENT` / `OMEGA` | `osmp done` 拒收时：围栏违例由当前 `implement` 子代理在白名单内按 `R01–R48` 处方自修重交；未签字或非就绪单交回 Ω 重跑 `osmp step` |
| `OMEGA_FIVE_CHECKS_AND_STEP` | `OMEGA` | `osmp done` 放行后：子代理立即交回五段战报停手（`⊘` 自领下一单）；Ω 完成五查与轮间集成后重跑 `osmp step` |
| `SUBAGENT_BLIND_ADVERSARY` | `SUBAGENT` (`blind-adversary`, `diff-mutator`) | v3 `S3_BLIND_ADVERSARY_SYNTH`：Ω 隔离分派 `blind-adversary`（必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收 `plan.json` 端口/状态机契约 + 基线不变量，严禁挂载或读 `Tree_cand` 且静态拦截 `..` / `.parents` 相对路径越界 `✗R47`，产 `harness/blind_pbt` 且 `executed_cases > 0`）与 `diff-mutator`（产仅针对可执行生产代码 Diff Hunk 按每决策分支 1~2 个高信号行为变异收敛的 `harness/diff_mutator`，剥离内联测试块与纯导入/属性/类型声明 Hunk，编译型工程可配 `harness/mutant_prebuild` 单次增量预构建复用产物），再按 `osmp step` 引导（大变更优先 `--pilot` 小批量试跑校准并沉淀断点缓存，再按实测无封顶 `EXEC_HINT` 执行全量或 `--time-budget` 分片续跑）运行 `validate.sh osmp synth <change-dir>` 过三校准器（`CALIBRATION_FAIL:SLICER_INCOMPLETE`、`INVARIANT_DRIFT`、去注释及 Python AST 剥离 docstring 与类型注解伪变异的 `CALIBRATION_FAIL:MUTATOR_FAKE` + `tree-scratch` 全量击杀〔`touches` 命中优先 + 基于实测耗时的无损成本升序短路与动态脚本超时、多生态包级依赖图防火墙与结构化导入闭包剪枝、叶子包优先局部性排序、每 Worker 独立 CoW 增量构建槽与两级动态编译线程配额 `OSMP_BUILD_JOBS`、同分支冗余变异信号分级收敛 `OSMP_MAX_MUTANTS_PER_BRANCH`、资源与吞吐感知 AIMD 无封顶自适应并发工作池 `OSMP_SYNTH_WORKERS=auto`（纯相对 80% 资源红线 + 2 的次幂档位伸缩）、内存态补丁快验与内容寻址增量断点续跑及残留 worker worktree 自动清理〕，`breaking: false` 稳定公开端口正常调用免报 `UNDECLARED_BLAST` `✗R46`）核验 `ci_manifests` 非注释调用接线（违者报 `osmp:核心套件未接CI`），以 `OSMP_CORE_SUITE_MAX_SEC`（默认 `120s`）独立预算实跑 `core_suite.runner_command`（失败产 `escalation: "agent_repair"` 的 `CORE_SUITE_REGRESSION`），产 `.osmp/counterexamples.json` 并按 `escalation`（`human` | `agent_repair` | `engineering`）分流（有效变异体零击杀或击杀率低于 `min_mutation_kill_rate` / `OSMP_MIN_MUTATION_KILL_RATE` 时将 `SURVIVING_MUTANT` 升级为 `agent_repair` 自动打回子代理修复；工程项记入附录审计账，`human == 0` 且无 `agent_repair` 时零打扰跳过 `S4` 直通 `S5_READY_TO_FOLD`） |
| `HUMAN_RULING_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v3 `S4_COUNTEREXAMPLE_RULING`，仅 `escalation: "human"` 真契约越界或未声明外部行为漂移时停机）：呈交主视口零编码噪音（零文件路径/调用栈/机器状态码、零手搓折叠簇 DOM 拼接）的 Stage-B `LOGICAL_PLAN.html`——概念组件原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表（自动预填默认豁免理由与铁律目标锚点），经 `/api/rule` 或 `validate.sh osmp rule <change-dir> --rulings-json '...'` 逐条裁决并兼容 `reject`（打回 `S2`）/ `waive`（非空 `reason` `✗R48`）/ `fold_as_law`（`type_or_visibility` \| `entry_assertion` \| `topology_rule` + `law_target` `✗R48`） |
| `SUBAGENT_LAW_INTERNALIZE` | `SUBAGENT` (`implement`) | v3 `S5_READY_TO_FOLD`：Ω 派 `implement` 将已裁定的 `fold_as_law` 守卫/断言内化进 `Tree_cand` 生产入口并完成双树复验 |
| `HUMAN_FOLD_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v3 `S5_READY_TO_FOLD`）：人类确认执行 `validate.sh osmp fold <change-dir>`，基于 `synth` 快照的新增非注释 Diff 行核验代码铁律并强制复跑全部 `wo_*_verify` 与常驻核心端到端套件 `core_suite`（失败报 `osmp:核心套件回归未清`，未接 CI 报 `osmp:核心套件未接CI`），并将有效 `core_suite` 定长写入常数体积 $O(\|M\|)$ `openspec/topology.json`（及可选 `entry-seeds.json`/`specs/`，保护顶层 `openspec/specs/orchestration/spec.md` 不被子变更覆盖），输出 `FOLD_RECEIPT` 并物理焚毁 `tree-base`、`tree-scratch`、`Sandbox_ephemeral` 与 `openspec/changes/<change>/` |
| `SUBAGENT_READONLY_AUDIT` | `SUBAGENT` (`readonly-auditor`) | v2 兼容：Ω 分派全新独立只读审计子代理（`≠实施者 ∧ ≠Ω`，无历史上下文 `✗R35/R39`）按冻结包络隔离实测（若上轮 `frontier` 未修须先派 `implement` 修复），Ω 原文落盘报告后重跑 `osmp step` |
| `OMEGA_GATE_TRIAGE` / `FUSE_HALTED` | `OMEGA` / `HUMAN_VIA_OMEGA` | `OMEGA_GATE_TRIAGE` 按归因三分处置 `F` 门禁失败；任意阶段连续失败超 `MAX_RETRY = 2` 触发 `FUSE_HALTED` 熔断停机，由 Ω 汇总实证上报人类定夺 |
| `HUMAN_ARCHIVE_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v2 `F4`）：Ω 完成运行层亲验后呈交 DoD 与终审凭据待人类明示，获准后转正主 spec 并执行 `F4 openspec archive` |

```
scripts/validate.sh osmp step <change-dir>           # 无状态单按钮步进喂食器：驱动 v3 六态(S0–S5+FUSE_HALTED)与 v2 兼容态 / 刷新零截断多模态 LOGICAL_PLAN.html / 按文件分叶与单波并发度约束并发吐单(✗R44)
scripts/validate.sh osmp probe <change-dir>          # v3 S0：执行仓外 Sandbox_ephemeral/harness/probe_slice & probe_trace（可选消费 openspec/entry-seeds.json）生成 .osmp/probe.json
scripts/validate.sh osmp review <change-dir> [--no-browser] [--once] # 以 archify 一等硬依赖（tt-a1i/archify v3.4+ 或 OSMP_ARCHIFY_BIN）基于 CanonicalReviewProjection 渲染 Explainer 结论先行 + 1-Hop 变更超集 + Architecture Delta 一页式证据控制台与内容寻址 localStorage；启动本地 127.0.0.1 一次性会话令牌审阅微服务端（内存注入令牌不落盘），全程校验 6-Hash truth_envelope CAS（真源变化返 409 VIEW_STALE / [osmp:视图真源过期]）：Stage-A 五类 SVG 图上原位点批后 POST /api/sign 一键直签（✗R42）；POST /api/feedback 写入无状态 .osmp/feedback.json 驱动 OMEGA_PLAN_REPAIR；Stage-B POST /api/rule 裁决反例（✗R48）
scripts/validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex> # file:// 离线双模回退：在 LOGICAL_PLAN.html 完成全部图表单元原位点批解锁绑定真实绝对路径命令与 --ack 后双凭证锁定 semantic_sha256、ack_digest 与首日症状锚 AST（v3 挂只读 tree-base 证 symptom_witness 红，✗R42）
scripts/validate.sh osmp feedback <change-dir> --feedback-json '<json>' # 校验 6-Hash truth_envelope CAS（过期拒 VIEW_STALE）并原子落盘或清除无状态 .osmp/feedback.json；未决批注阻断 osmp sign（[osmp:存在未决批注]）并由 osmp step 路由 OMEGA_PLAN_REPAIR（FEEDBACK_PENDING）
scripts/validate.sh osmp done <change-dir> --order <WO>   # 子代理交单围栏：写面越界（同轮就绪兄弟单写面放行，并放行 reopen --cascade 冻结下游） / 禁止依赖边与 AST 架构精化（删除边清零·strict_edges 暗边·端口 symbols ✗R43） / v3 零驻留单变更测试文件(✗R45，仅对 core_suite.case_paths 定向开窗并拦截未经 modify/remove 删减核心用例)·Shell 探针 set -e 裸捕获防呆与脆锚提示·mtime-guard 防 cp -p 旧产物·单脚本局部快验耗时硬预算门禁（默认 15s / OSMP_WO_VERIFY_MAX_SEC，首次冷编译略超预算自动温测复验稳态耗时，真慢测阻断 [osmp:探针脚本失格]）与 .osmp/proven/<WO>.json 落账（记录 verify_elapsed_sec） / 症状锚防篡改 / 约束注释见证 / 运行器真实事件
scripts/validate.sh osmp reopen <change-dir> --order <WO> [--order <WO2> ...] [--cascade] # v3 事务化 DAG 工单重开：默认仅撤销指定工单收据并保留下游收据；加 --cascade 按拓扑撤销下游收据同时将其已证文件哈希冻结入 .osmp/reopen_preserved_hashes.json 免误报 R17，并刷新 mtime-guard 水位（严禁手删 .osmp/proven/*.json 或 cp -p 挪动下游文件）
scripts/validate.sh osmp check-harness <change-dir>      # v3 零熔断轻量预检（不计 MAX_RETRY）：一次校验全部探针非假桩与 set -e 裸捕获防呆、blind_pbt 视野隔离、diff_mutator 覆盖（自动豁免 Token 级纯格式化折行 Hunk）及跨语言变异体结构语法（括号配平、Rust if/while let 禁 ||、可选 OSMP_SYNTAX_CHECK_CMD）
scripts/validate.sh osmp synth <change-dir> [--pilot [N]] [--time-budget SEC] # v3 S3：运行三大语言无关校准器（CALIBRATION_FAIL:SLICER_INCOMPLETE / 双树 probe_trace INVARIANT_DRIFT & blind_pbt / 去注释、Python AST 剥离 docstring 与类型注解及跨语言 Token 级纯格式化折行豁免的 CALIBRATION_FAIL:MUTATOR_FAKE 与 tree-scratch 全量变异击杀〔touches 命中优先 + 基于实测耗时的无损成本升序短路与动态脚本超时、资源与吞吐感知 AIMD 无封顶自适应并发工作池 OSMP_SYNTH_WORKERS=auto（纯相对 80% 资源红线 + 2 的次幂档位伸缩）、按脚本哈希细粒度无损断点复用（改单 wo_*_verify 或 diff_mutator 不作废其余未变脚本的 KILLED 断点）、--pilot 分层试跑校准（显式分桶 PILOT_VERDICTS、ANOMALY_TRIAGE/TIMEOUT_TRIAGE 并在出现 EMPTY_OUTPUT/COMPILE_ERROR 时零熔断早停）与 --time-budget 可续跑分片、反例编号确定性并自动清理临时及残留 worker worktree〕；breaking: false 稳定公开端口正常调用免报 UNDECLARED_BLAST ✗R46）核验 ci_manifests 非注释调用接线（违者报 osmp:核心套件未接CI），以 OSMP_CORE_SUITE_MAX_SEC（默认 120s）独立预算实跑 runner_command（失败产 escalation: "agent_repair" 的 CORE_SUITE_REGRESSION），输出 .osmp/counterexamples.json 并按 escalation（human|agent_repair|engineering）程序化分流（有效变异体零击杀或击杀率低于 min_mutation_kill_rate / OSMP_MIN_MUTATION_KILL_RATE 时将 SURVIVING_MUTANT 升级为 agent_repair 自动打回子代理修复；其余 SURVIVING_MUTANT/ORPHAN_SYMBOL 等工程项入附录审计账，human == 0 且无 agent_repair 时零打扰跳过 S4 直通 S5_READY_TO_FOLD）
scripts/validate.sh osmp rule <change-dir> --rulings-json '...' # v3 S4（仅 escalation: "human" 停机，Stage-B 投影原生 .guided 影响引导图 + 满宽 comparison 纯中文一键三选一拍板表并自动预填默认豁免理由与铁律目标锚点）：提交反例裁决（硬校准不可豁免；保留 reject[透传原位批注 notes[]]/waive[非空 reason]/fold_as_law[type_or_visibility|entry_assertion|topology_rule + law_target] 底层协议兼容 ✗R48）
scripts/validate.sh osmp fold <change-dir>           # v3 S5：基于 synth 快照的新增非注释 Diff 行核验 fold_as_law 代码铁律并强制复跑全部 wo_*_verify（含双树复验）与常驻核心端到端套件 core_suite（失败报 osmp:核心套件回归未清，未接 CI 报 osmp:核心套件未接CI），将有效 core_suite 定长写入常数体积 O(|M|) openspec/topology.json（及可选 entry-seeds.json/specs/，保护顶层 openspec/specs/orchestration/spec.md 不被子变更覆盖），打印 FOLD_RECEIPT 并物理焚毁 tree-base、tree-scratch、Sandbox_ephemeral 与 openspec/changes/<change>/
scripts/validate.sh osmp compile|view|status <change-dir> # 单向编译物理四件套与防漂移清单 / 重绘 LOGICAL_PLAN.html / 只读输出签字锁与已证叶摘要
scripts/validate.sh witness <change-dir>             # 承诺见证三分类硬门：test / detector / unjudged
scripts/validate.sh comments <change-dir> [--root DIR] # 约束性注释见证登记门（防 ✗R37）
scripts/validate.sh antipattern coverage|diagnose|report|retire|escalate ... # R01–R48（兼容 v2 R01–R43）全覆盖注册表、四要素诊断富化与退役/升层生命周期
scripts/validate.sh top|sub|orch|sub/orch|review <dir> # 规划结构；sub/orch 传顶层目录；逐叶锚与一级叶形行由 anchors.py 判
scripts/validate.sh r-ids references/anti-patterns/  # R 定义唯一+max+文件名编号一致（回写守追加）
scripts/validate.sh claims <change-dir> <s5|f>     # 承诺登记表机判（12 列含 witness）：spec [Cn] 双向闭合 / 非空转 / 运行器事件归属与测试声明 / red-green 真实 / 首日红日志 / require-forbid / 变异击杀
scripts/validate.sh closure <change-dir>              # 产品叶覆盖 / Go·Py·Rs 声明 / 内部入口生产引用 / E2E 入口引用 / 三态 / 恢复 / 派生闭合
scripts/validate.sh verify <change-dir> <s5|f>     # 独立验证报告机判：字段与顺序无关 / 末轮包络五键与完成报告哈希绑定 / frontier 空+verdict 放行
scripts/validate.sh constants <change-dir>           # 契约常数闭合：[K<n>] 恰一个定义点，字面值不得在定义点以外出现
scripts/validate.sh checkcov <rules.tsv>            # 元门：逐条登记规则做降级变异，负例必须变红；表所在目录内引用判决出口的模块，其未登记判决判红
scripts/validate.sh runtime-evidence <manifest.tsv> # 真机证据绑定 source/artifact/installed SHA-256
scripts/validate.sh doctor                           # 环境健康度自检：检测 Python>=3.9 / Git / Node>=18 / Archify>=v3.4 / openspec CLI（兼容 validate.sh osmp doctor）
scripts/validate.sh selftest                           # 检查器改规则必跑（正反样例内嵌）
scripts/after-write.sh <file> <anchor>                 # 写后三连：wc⊢; tail3⊢; 锚grep⊢
scripts/validate.sh wave <change-dir>              # 调度器：每回报/叶 done 后即跑，就绪≥2 按 DISPATCH 并发派发；依赖不可解析判红
scripts/validate.sh leaf ready <change> | done <域目录> <叶号> [--cwd DIR] | status <change> | guard <域目录>   # 叶生命周期：完成只由脚本在验证 exit 0 后写入，凭据入 acceptance/ledger.tsv
```

□ CLI 备忘：schema 列表用 `openspec schemas`；建变更用 `openspec new change <name>`；status/instructions 需 artifact 齐全，缺则报 blocked ⊘ 硬调

例：`bash scripts/validate.sh closure openspec/changes/<top>`；域级可传 `openspec/changes/<top>/changes/<domain>`。被依赖代码在仓外时，用 `CLOSURE_EXTRA_ROOTS=<绝对路径1>:<绝对路径2>` 追加扫描根（entry_file/evidence_file 相对路径依次在各根下解析；不设则该行为与旧版一致）。
产品域建 `acceptance/closure.tsv`（TAB 分列）：`leaf_id entry_file entry_symbol e2e_anchor failure_anchor post_disk post_memory post_retry recovery_anchor derived`；派生结构另建 `acceptance/derived.tsv`：`structure authority invalidated_by rebuilt_by evidence_file`。小写内部 func/method 必须有生产代码引用（去掉声明后仍出现符号），不得只由测试直调；导出公共入口可无仓内生产调用，但 E2E 必须真实引用它。

## v3 验证完整性操作与诊断手册（契约 C6 / ADR-1..3）

### 1. 修正无效变异或探针后的重跑与断点失效机制

- **断点 schema 与版本绑定**：仓外缓存 `<Sandbox_ephemeral>/cache/synth_checkpoint.json` 已升级至 `SYNTH_CHECKPOINT_SCHEMA_VERSION = 2` 并绑定 `SYNTH_VERDICT_TAXONOMY_VERSION = 2`。上下文键 `ctx_key` 由 `cand_sha`、`base_commit`、`plan_sha`、`baseline_pbt_count` 与下列两项指纹共同计算：
  - `harness_fp`：绑定 `symptom_witness`、`blind_pbt`、`diff_mutator` 及全部已证 `wo_*_verify` 脚本的 SHA256。
  - `policy_fp`：绑定 `taxonomy_version`、`min_mutation_kill_rate`、`critical_ports`、`applicable_scenarios` 与 `product_budgets`。
- **旧版布尔断点自动失效**：`_load_synth_checkpoint` 与 `load_synth_checkpoint_summary` 校验 `schema_version`、`taxonomy_version`、`ctx_key`（摘要路径并核 `cand_sha` / `plan_sha` / `base_commit` / `policy_fp` / `harness_fp`）及每条结果是否存在合法 `verdict`（仅含 8 类标准判定词）。旧版 v1 仅含布尔 `"killed"`（缺 `"verdict"`）的击杀凭据，即使伪装成 v2 头或同指纹，也会被直接判定失效返回 `None`，不予复用。
- **修正后重跑方式**：修正 `diff_mutator` 无效变异（如 `COMPILE_ERROR`）、调整 `blind_pbt` / `wo_*_verify` 或变更策略阈值（如 `min_mutation_kill_rate`、`OSMP_MIN_MUTATION_KILL_RATE`）后，直接重跑以下命令即可自动丢弃旧缓存并复现/验证新结果（无需手工删缓存）：
  ```bash
  bash scripts/validate.sh osmp synth <change-dir>
  # 大变更先分层试跑校准，或按时间预算分片续跑：
  bash scripts/validate.sh osmp synth <change-dir> --pilot 12
  bash scripts/validate.sh osmp synth <change-dir> --time-budget 180
  ```
- **复核反例与断点复用计数**（确认旧缓存未误复用且无效变异清零）：
  ```bash
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); c=d["calibration"]; print("verdict_counts=",c.get("verdict_counts")); print("invalid_mutants=",c.get("invalid_mutants")); print("reused=",c.get("synth_checkpoint_reused")); print("hard_blocks=",d.get("hard_blocks"))' <change-dir>/.osmp/counterexamples.json
  ```
  - 变更策略或探针后首次重跑，应见 `synth_checkpoint_reused == 0`（若因 `CALIBRATION_FAIL:*` 提前阻断未写入该字段，核对 stdout `SYNTH_PROGRESS phase=kill ... cached=0`）；复跑未改动的同一候选树与探针时才应复用有效条目。

### 2. 产品预算复测与构建一致性检查方法

- **`synth` / `fold` 构建绑定与环境变量**：声明 `core_suite.product_budgets` 时，`osmp synth` 与 `osmp fold` 对同一候选构建产物注入以下环境变量并执行 `measurement_command`：
  - `OSMP_ARTIFACT_PATH`：产物相对仓根路径（`artifact_path`）。
  - `OSMP_ARTIFACT_SHA256`：当前产物文件实测 SHA256。
  - `OSMP_CAND_TREE_SHA256`：当前候选树哈希。
  - `fold` 阶段另比对 `synth` 冻结在 `.osmp/counterexamples.json`（`calibration.product_budgets`）中的 `artifact_sha256`，缺失记录或产物被替换均报 `osmp:核心套件回归未清`。
- **本地复跑 `measurement_command` 与产物哈希核对**：
  ```bash
  ART="<artifact_path>"
  ART_SHA="$(shasum -a 256 "$ART" | awk '{print $1}')"
  OSMP_REPO="$PWD" OSMP_ARTIFACT_PATH="$ART" OSMP_ARTIFACT_SHA256="$ART_SHA" <measurement_command>
  ```
- **常见预算与 CI 失败排查**：
  - **构建替换 / 过期旧构建 / 基线未重编**：重新编译目标产物确保产物 mtime 不早于最新生产源码改动且哈希与当前候选一致；测量输出若为 JSON，需避免 `"stale": true`，且若携带 `artifact_sha256` / `artifact_hash` / `build_id` / `unit` 必须与当前产物及已签契约完全匹配。
  - **无读数或阈值越界**：确保 `measurement_command` 退出码为 `0` 且 `stdout` 输出有限数值（禁空输出、`NaN`/`Inf`）；对照 `.osmp/counterexamples.json` 中 `PRODUCT_BUDGET_VIOLATION` 与 `calibration.product_budgets` 核查实测值与 `<`/`<=`/`>`/`>=` 阈值，修复实现或重新签字后重跑 `osmp synth` 与 `osmp fold`（未清零前 `fold` 报 `osmp:核心套件回归未清`）。
  - **CI 直接执行步骤接线**（违者报 `osmp:核心套件未接CI` / `CALIBRATION_FAIL:CORE_SUITE_CI_UNWIRED`）：`ci_manifest` 中对应 job 与测量 step 均不得含 `if` 条件、`continue-on-error`、shell 拼接符号（`;`/`&`/`|`/`<`/`>`/`$`/换行），不得引用旧版 `checkout ref` 或跳过构建标记，不得在测量前使用 `cache`/`download-artifact` 复用未重编的旧产物，也不得在测量步骤之后才构建产物。
- **折叠后拓扑继承检查**（确认下一变更可从 `openspec/topology.json` 读取 `core_suite` 继承规则）：
  ```bash
  python3 -c 'import json; d=json.load(open("openspec/topology.json")); print(json.dumps(d.get("core_suite"), ensure_ascii=False, indent=2))'
  ```
  - 核对 `runner_command`、`case_paths`、`ci_manifests`、`min_mutation_kill_rate`、`critical_ports`、`applicable_scenarios` 与 `product_budgets` 是否完整持久化。

### 3. 变异判定与盲审错误分类诊断速查

| 类别 / 阻断码 | 是否入击杀率分母 | 典型成因 | 定位与修复闭环 |
|---|---|---|---|
| `KILLED` / `SURVIVED` | 是（仅此二者计分） | 有效可运行生产变异被行为断言捕获 / 套件放行 | 仅在 `KILLED + SURVIVED > 0` 时按 `KILLED / (KILLED + SURVIVED)` 计分；无生产实质 Diff 时为 `NOT_APPLICABLE`。 |
| `COMPILE_ERROR` | 否 | 变异补丁导致语法/编译失败 | 查 `calibration.invalid_mutants` 修复 `diff_mutator` 生成合法可运行变异体后重跑 `osmp synth`；存在实质 hunk 且缺有效样本时触发 `CALIBRATION_FAIL:COMPILE_ERROR` 并阻断折叠。 |
| `APPLY_FAILED` | 否 | 补丁上下文行不匹配或目标文件错误 | 核对 `manifest.json` 的 `file`/`line` 与候选树真实 diff 上下文，修正补丁生成后重跑 `osmp synth`；若导致无有效样本则触发 `CALIBRATION_FAIL:NO_VALID_MUTANTS`。 |
| `TIMEOUT` | 否 | 变异运行超时（如死循环或挂起） | 区分死循环变异与过慢测试，调整变异点或局部快验脚本 `wo_*_verify` 后重跑 `osmp synth`。 |
| `EMPTY_OUTPUT` | 否 | 退出非零但 stdout/stderr 均无行为断言输出 | 补齐验证器明确失败断言输出，确认非零退出承载真实行为证据后重跑 `osmp synth`。 |
| `UNRELATED_ERROR` | 否 | 命中环境错误/缺失依赖/非预期异常而非目标断言 | 排查 `manifest` 中 `expected_assertion` 与沙箱环境，剔除环境噪声或修正探针后重跑 `osmp synth`。 |
| `NON_PRODUCTION_TARGET` | 否 | 变异仅命中测试文件、注释或文档而非生产逻辑 | 将 `diff_mutator` 目标限定到 `substantive_hunks` 内的生产代码行后重跑 `osmp synth`；缺少有效生产变异样本时触发 `CALIBRATION_FAIL:NO_VALID_MUTANTS`。 |
| `UNCOVERED_BRANCH` | 阻断项（`agent_repair`） | 生产 Diff 存在决策分支未被任何有效变异的 `touched_lines` 覆盖 | 按 `.osmp/counterexamples.json` 的 `branch_id`/`file`/行号在 `diff_mutator` 补齐对应分支的有效变异体，重跑 `osmp synth`。 |
| `BLIND_SCENARIO_GAP`（`SCENARIO_MISSING_OR_INVALID` / `CROSS_ENTRY_INCONSISTENT`） | 阻断项（`agent_repair`） | 盲审 `applicable_scenarios` 缺失、空观测、重复正例凑数，或多入口 `entry_observations` 输出不一致 | 查 `scenario_id` 与 `cand_output`：补齐 `harness/blind_pbt` 的真实故障/重试/重开/隔离场景执行证据，或修复生产实现的多入口语义分歧后重跑 `osmp synth`。 |
| `critical_ports` 关键幸存（`SURVIVING_MUTANT` + `critical_port`） | 独立阻断（`agent_repair`） | 即使总体击杀率达标，已签关键端口上的变异体仍幸存 | 按反例 `critical_port` 与 `patch_diff` 补强 `wo_*_verify`（或核心套件）对该端口行为不变量的断言后重跑 `osmp synth`。 |
| `CORE_SUITE_REGRESSION` / `PRODUCT_BUDGET_VIOLATION` | 阻断项（`agent_repair`） | 常驻核心套件 `runner_command` 失败，或产品预算缺失/过期/读数异常/越界 | 见第 2 节本地复跑定位并修复生产代码或构建产物，重跑 `osmp synth` 刷新冻结预算记录后再执行 `osmp fold`。 |
