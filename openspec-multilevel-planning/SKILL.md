---
name: openspec-multilevel-planning
description: Plans and executes large implementation work as multi-level OpenSpec changes — a top-level orchestrating change plus self-contained sub-changes and leaf tasks with frozen verification anchors, driven by Plan IR v3 (schema_version: 3, backward-compatible with v2 plan.json/plan.yaml), a stateless dual-tree ephemeral adversary and structural fold loop (probe -> diff-sign -> sandbox-exec -> blind-synth -> rule -> fold, plus FUSE_HALTED at MAX_RETRY = 2), strict file-level leaf splitting with single-wave concurrency-only batching (R44), zero-truncation high-temporal-entropy multimodal LOGICAL_PLAN.html review and --ack active signing, stateless osmp single-button stepper/feeder returning NEXT_TASK_TYPE/EXECUTOR_ROLE with AST refinement fences and language-agnostic adversary calibrators, and R01-R48 (preserving R01-R43 compatibility) four-tuple prescription diagnostics. By default the main agent strictly performs orchestrator (Omega) duties and delegates implementation, probing, blind adversary/mutator synthesis, and independent read-only audits to isolated subagents. Use when splitting work into domains/tasks, building orchestration waves, or executing/reviewing a plan.
---

# OpenSpec 多级变更规划（符号化状态机）

一级司编排、域（二级子变更）司边界、叶（孙任务）司执行；S5 审覆盖、S6 审一致、F 审证据。
R# 全案与实证：[references/anti-patterns/README.md](references/anti-patterns/README.md)（每条一个文件，含危害与正例；[relations.md](references/anti-patterns/relations.md) 为关系图）。

## 〇 符号表（全文唯一定义，读表达式前必过此表）

逻辑：`¬ ∧ ∨` 与或非｜`→` 蕴含｜`⇔` 当且仅当｜`;` 顺序复合｜`∥` 并发复合
集合/量词：`∀ ∃ ∈ ∪ ∅`｜`{x|p}` 概括｜`T(x)` 触碰集 ≔ 改写文件 ∪ 构建闭包 ∪ 验证读取目标
定义：`≔` 定义为｜`≡` 即｜`≢` 不是/不等价
纪律：`□` 不变量（任何状态成立）｜`⇥` 前置门（缺一勿发/勿转移）｜`⊘` 禁止｜`⊢` 凭据（可复跑输出原文，非汇报）｜`◉` 法定停点（必停+列清单待裁）
机器：`⚙` 脚本验证，exit 0 = 唯一判据，⊘ 目测/记忆替代
守卫：`✗R#` 反模式守卫（违则转移非法）
锚：`α⁺` 正锚 ≔ 点名测试+可复跑命令（测试名 ≡ `-run` 正则逐字符 ∧ 非空转⊢）｜`α⁻` 负锚 ≔ 具名错误路径测试（勾选硬门）｜`αᶜ` 消费者锚 ≔ 生产入口/真实路径调用⊢
实体：`Ω` 编排者（终态负责人，集成+裁决唯一越域者）｜`代理` 单内执行者｜`域` 二级子变更｜`叶` 孙任务｜`单` 派发单（原子=叶集合）｜`S#` 主流程状态｜`F` 收尾态｜`M'` 调度循环｜`M''` 放行环

□ **主代理 ≡ Ω 默认铁律（分工引导）**：一般情况下，**主代理仅负责 Ω（编排者）专属职责**，其余实施、探针、盲审对抗与独立审查工作一律按自动喂食器返回的 `NEXT_TASK_TYPE` / `EXECUTOR_ROLE` 分派子代理完成，⊘ 主代理亲自下场写工单叶代码或自审放行（保护主上下文免受实现细节污染，并守住 `✗R35/R39/R47` 隔离与独立性）：
- **Ω 专属（主代理亲做 ⊘ 外包）**：①`S1` 症状澄清、追问卡与法定停点 `◉` 呈交（引导人类经 `osmp review` 网页一键直签或 `file://` 离线审阅 Stage-A/Stage-B `LOGICAL_PLAN.html` 签 `osmp sign`、裁 `osmp rule`、确认 `osmp fold` / `F4` 归档，及 `FUSE_HALTED` 熔断上报）②建/修 `plan.json` 契约真源（v3 `schema_version: 3` 含 `expected_breaks` 及 `harness/symptom_witness`；兼容 v2）、收权共享可变资源（装依赖、Git 提交/索引、锁等待表 `✗R17/R18`）、调 `osmp step` 读取下一步任务类型并驱动状态转移 ③构造九要素派发令分派子代理，回收五段战报后亲做**五查**（`✗R7`）、**轮间集成验证**（`✗R9`）、**跨域情报唯一裁决**（`✗R8`）与台账回填（全叶 `osmp done` 落账前 ⊘ 改写前序已落账文件做全仓 lint/格式/级联清理，统一延至 F2 窗口执行，确阻塞当前单验证时经授权阶段性 `git commit` 或补 `touches` 重签，见 [apply-orchestration.md](apply-orchestration.md) 与 R17） ④终态**运行层亲验**与获准折叠/归档。
- **子代理分派（必派 ⊘ 主代理代劳；v3 四席隔离代理位 + v2 兼容位）**：①**探针子代理（`probe`，v3 `SUBAGENT_PROBE_SYNTH`）**：在仓外 `Sandbox_ephemeral/harness/` 合成 `probe_slice` 与 `probe_trace`，消费可选常数体积 `openspec/entry-seeds.json`，交 `validate.sh osmp probe` 产 `.osmp/probe.json` ②**实施子代理（`implement`）**：承接 `SUBAGENT_IMPLEMENTATION`（按文件分叶、仅按单波并发度合批 `✗R44` 吐出的无交集 `WORK_ORDER`；v3 严格只向 `Tree_cand` 写生产代码、零驻留单变更测试文件 `✗R45`，临时验证写至仓外 `harness/wo_<id>_verify`，经 `osmp done` 结单入 `.osmp/proven/<WO>.json`）、`SUBAGENT_LAW_INTERNALIZE`（`S5` 将 `fold_as_law` 守卫/断言内化至 `Tree_cand` 生产入口并过双树复验）及 v2 `SUBAGENT_DAY1_RED`/审后修复单 ③**盲审对抗子代理（`blind-adversary`，v3 `SUBAGENT_BLIND_ADVERSARY`）**：必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收 `plan.json` 端口/状态机契约 + 基线不变量（**绝不挂载或读取 `Tree_cand` 源码，且静态拦截 `..` / `.parents` 相对路径越界 `✗R47`**），写 `harness/blind_pbt`（`executed_cases > 0`，产出收缩 `STATE_FAULT_SEQ`） ④**变异体子代理（`diff-mutator`，v3 `SUBAGENT_BLIND_ADVERSARY`）**：写 `harness/diff_mutator` 仅对可执行生产代码 Diff Hunk 生成高信号行为变异补丁（自动排除内联测试块如 `#[cfg(test)]`/`#[test]`/`import.meta.vitest`/`test {}` 与纯导入/包声明/属性注解/纯类型别名 Hunk，禁止制造必幸存声明兜底变异或 CLI `help`/日志文案凑数变异，按每生产决策分支或无分支可执行块收敛为 1~2 个高判别力变异；`manifest.json` 中 `expected_assertion` 仅限填写验证器真实输出的字面断言标记，严禁填入变异算子描述，无特定标记须置空，防误触发 `UNRELATED_ERROR` 阻断早停），编译型语言可配套合成 `harness/mutant_prebuild` 单次预构建复用产物，由 `osmp synth` 在每槽位独立 CoW 增量构建缓存的 `tree-scratch` 上执行校准与击杀（`✗R46`） ⑤**独立只读审计子代理（`readonly-auditor`，v2 兼容，每轮新开 `≠实施者 ∧ ≠Ω`）**：承接 v2 `S5 round-1` 规划语义审查、波次收尾偏差评估（`✗R30`）、代码层 `CodeReview` 与 `SUBAGENT_READONLY_AUDIT`（`M''` 冻结包络独立终审）；`S1–S3` 广域调研可另派只读探查子代理。
- **例外准入（仅三类且必留痕）**：①同单重派 ≥3 次未清且不可再拆时 Ω 亲做并记台账（仍须过 `osmp done` 与盲审对抗/独立只读终审，⊘ Ω 自审）②共享面常数冻结（R22）或经实证确真的越域微小裁决修复（`✗R8`）③用户显式指令单代理直跑。

## 一 结构 □

```
openspec/
├── model/                                   # 持久项目建模真源（manifest.json、分面 overview/concepts/capabilities/architecture/data-model/constraints.json、分域 domains/<domain>/{model,mechanisms,scenarios}.json、决策 decisions/<adr>.json、证据索引 evidence/index.json）；清理临时变更后仍存，由 fold 原子同步
├── .generated/                              # 可离线重建派生渲染缓存（project/<mode>.html、changes/<change>/<mode|preview>.html、project-review/）；⊘ 手改 ✗R36，fold 回读通过后清理，随时可经 model render 重建
├── topology.json                            # v3 常数体积 O(|M|) 拓扑真相（含定长沉淀的常驻核心端到端套件 `core_suite`，fold 折叠写入；与 model/、specs/ 分权协作）
├── entry-seeds.json                         # 可选常数体积入口种子（probe 消费，fold 同步）
├── specs/                                   # 长期可验收规格真源（与 model/ 分权协作，可选随 fold / F4 转正）
└── changes/<top>/                           # 一级活跃变更（v3 fold 后物理焚毁，零 O(t) 历史验证债）
    ├── plan.json / LOGICAL_PLAN.html        # 唯一结构化计划真源 v3(schema_version: 3) / 兼容 v2(plan.yaml) + 按需编译、.gitignore 忽略不入库的 Projection 派生物（含 .osmp/archify/*.html，严禁随归档提交入 Git）零截断离线多模态 H5 Stage-A/B 审阅签字与反例裁决页
    ├── model/                                 # 变更态规范协作与增量目录（collaboration.json / research.json / alternatives.json / decisions.json / delta.json / candidates/<id>.json；自动兼容回退读取旧 <change>/openspec/model/）
    ├── .osmp/                                 # 无状态凭证目录（零 state.json）：probe.json / blind_contract.json / plan.lock.json(semantic_sha256+ack_digest+architectural_sha256) / compiled-manifest.json / proven/<WO>.json / counterexamples.json / feedback.json
    ├── proposal.md / design.md / tasks.md / ORCHESTRATION.md
    ├── specs/orchestration/spec.md          # 一级仅编排契约
    ├── acceptance/                          # v2 兼容：claims.tsv(含 witness) / constraint-comments.tsv / ledger.tsv / anti-patterns.tsv / red/ / mutations/ / verification/
    └── changes/<NN-domain>/                 # 域×N：CLI 不识别 ≔ 有意（可无损提升为顶层）
        ├── proposal.md / design.md / tasks.md   # proposal ∋ 边界与依赖节
        ├── acceptance/closure.tsv / derived.tsv # 产品域生产闭环与派生账
        └── specs/<capability>/spec.md           # 验收契约下沉域级

Sandbox_ephemeral/                           # 仓外物理脱树隔离区：<tempdir>/osmp-ephemeral-<repo-hash>/<change>/（支持 OSMP_EPHEMERAL_ROOT 覆盖，彻底脱离仓库父子目录树以阻断相对路径逃逸，fold 后物理焚毁）
├── tree-base/                               # 只读基线 worktree（S1 证 symptom_witness 红；S3 作为 blind-adversary 唯一工作根 BLIND_WORKTREE_ROOT 盲审，绝不泄露 Tree_cand ✗R47）
├── tree-scratch/                            # 临时变异 worktree（S3 diff_mutator AST 补丁击杀 ✗R46）
└── harness/                                 # 全部临时验证件（零驻留入 Tree_cand ✗R45）：probe_slice / probe_trace / symptom_witness / wo_<id>_verify / blind_pbt / diff_mutator
```

□ 一级 specs ≡ orchestration only（否则 CLI 4/4 不全）∧ 进度 = 一级 checkbox ≔ 叶状态派生视图（⚙leaf status 核对后由 Ω 更新，或由 `plan.json` 单向编译刷新；清单行勾选 ⊘ 凭记忆；派生文件 ⊘ 手改 ✗R36，`ORCHESTRATION.md` 第四节台账跨重编保留）
□ 三档文档边界：specs/orchestration ≡ 可验收契约 ｜ design ≡ 静态决策（D 表）｜ ORCHESTRATION ≡ 驱动方式+当场账
□ 长期架构原则与人机职责（配合上文 Ω 铁律，面向跨迭代持久模型）：OpenSpec（长期权威 `openspec/model/` + 变更态规范化目录 `<change>/model/`，自动兼容迁移旧 `<change>/openspec/model/` 并经 `inherited_context` 跨会话认知继承）专职持久语义建模（与 `openspec/specs/`、`openspec/topology.json`、`openspec/entry-seeds.json` 分权协作，清理临时变更后仍存）｜Archify v3.4+ 专职全原生多图表视觉渲染（内嵌 `tree`、`architecture` 合并超集 + `steps`、`sequence` 分叉、`lifecycle` 状态机含恢复策略、`workflow`、`erd`、`metric` 与 `nodeSources` 源码锚点；项目现状即空基线变更 $M_0 = \varnothing$，计划视图与模型视图经 `project_plan_via_model` 同源投影；OSMP 审阅台仅注入极薄非侵入式决策摘要、模式/计划互链与原位动作坞，离线可重建至 `openspec/.generated/`）｜Agent 负责现实世界与模型间语义转换（理解 / 提炼 / 调研 / 反证 / 推演 / 修订）｜程序负责一致性校验、增量影响、状态推导与可恢复演进｜人类负责目标、偏好、阻塞取舍与签核（操作细则见 `§七`）。

## 二 状态机 M（主流程）

```mermaid
stateDiagram-v2
    [*] --> S1澄清
    S1澄清 --> S2一级: 症状三件⊢
    S2一级 --> S3域构⟲: ⚙top
    S3域构⟲ --> S4落档: ⚙sub ∧ 全域齐
    S4落档 --> S5自审⟲: ⚙orch
    S5自审⟲ --> S6执行: 必答一问⊢
    S6执行 --> F收尾: DoD⊢
    F收尾 --> [*]: F1→F4⊢
```

导航视图仅拓扑，卫条件以表为准。

| # | 转移 | 表达式（卫 g / 动作 a） |
|---|---|---|
| t1 | S1─▶S2 澄清 | g：症状三件 ≔ {①问题定义∈用户原话 ②直译测试草案（用户视角端到端）③必答一问预答} ∧ 用户确认⊢ ∧ ✗R34（交接方案→候选修法，逐叶溯源症状）；a：问≤4{裁剪面，规模档，规范遵守度，症状锚} ∧ 重要问题一律发**追问卡**（必含三要素：**背景**、**选项及影响**、**推荐**；⊘ 静默收窄需求） |
| t2 | S2─▶S3 一级 | g：openspec new⊢ ∧ ⚙top；a：立纯 `v2` `plan.json`（兼容 `plan.yaml`，已废弃 `v1` `dataflow`/`allow_edges`：显式建模 `adrs`、组件端口签名 `ports`/`symbols`、带 `op` 契约依赖边与 `strict_edges`、`state_ownership` `Authority`/`Projection` 状态主权及双核心逻辑 `core_logic`〔对齐控制流分叉 `sequences` 与扩展状态机 `state_machines` 异常后置 `failure_post`（`disk`/`memory`/`retry`）三态〕，一切非 `keep` 增量绑定承载 `leaves` `✗R43`，并静态拦截无症状溯源叶/测试消费者锚/症状锚含 mock/依赖成环）单向编译或手写四件套{proposal；design ∋ D2 域表/D3 波次表（波次=汇报分组，解锁=依赖入 main）/D4 合并规则/D5 三级验收；specs/orchestration；tasks} |
| t3 | S3─▶S4 域⟲ | g：D2 冻结 ∧ ∀域: ⚙sub；a：每域四件套 ∧ proposal ∋ 边界与依赖{依赖（接口常数∨实现依赖），被依赖方，接口面，禁止} ∧ 叶行三要素{编号，动词开头产出+关键约束，`—— 验证：命令`} ∧ 三锚随叶行冻结 ✗R29 ✗R2 |
| t4 | S4─▶S5 落档 | g：⚙orch；a：tasks.md（mermaid+头部三行{只编排，启动门，波次语义}+清单行含叶级前置）+ ORCHESTRATION.md（金字塔四层⊘倒装：结论→四问→明细→台账）+ `LOGICAL_PLAN.html` 按 C4 渐进披露组织四大视图与五类零 CDN 原生 `SVG` 图表渲染（置顶 Why & ADR 方案对比流图 `SVG`、架构与状态主权同构叠加分层拓扑+圆柱真源派生架构染色 Diff `SVG`、核心逻辑对齐参与者泳道时序分叉图 `SVG` 与有向转移弧+磁盘/内存/重试三色胶囊状态机三态 Diff `SVG`、末位跨波次工单依赖 DAG `SVG`，各决策图右上角配按单元聚合的原位点批审阅开关与顶部浮动进度跳转，原始契约表收拢可折叠 `<details>`） ✗R27 ✗R1 |
| t5 | S5─▶S6 自审⟲ | g：⚙review ∧ ⚙witness ∧ ⚙comments ∧ ∀产品域: ⚙closure ∧ 独立语义审查 round-1（⚙verify s5 结构；语义偏差由子代理替代人，提前暴露）∧ 人审全绿（[review-checklist.md](review-checklist.md)）∧ 浏览器审阅 `LOGICAL_PLAN.html` C4 五类原生 `SVG` 图表并在各图右上角完成原位点批审阅单元全选后，经 `validate.sh osmp review <change-dir>` 本地 `127.0.0.1` 一次性会话令牌微服务端网页一键直签，或 `file://` 离线打开全选解锁绑定真实绝对路径的 `osmp sign <change-dir>`（`--sha256 <hex> --ack <hex>`）双模回退命令双凭证锁定 `semantic_sha256`、`ack_digest` 与首日红锚 AST⊢（防盲签 ✗R42）∧ 最小端到端垂直切片（真实 OpenTier/Commit/Invoke 等）先红转绿，再扩失败矩阵 ∧ 必答一问→「不会」∧ 证据=直译测试已存在∧红⊢；缺陷→即修⟲ ✗R10–R14 ✗R33–R35 ✗R42–R43 |
| t6 | S6─▶F 执行 | g：DoD⊢ ∧ ∀产品叶: {谁在生产调用？失败后磁盘/内存/重试分别是什么？重开与后续写是否一致？}已答⊢；a：`osmp step` 无状态按文件分叶与单波并发度合批（`✗R44`）吐单+`osmp done` 五重围栏（含 AST 架构精化核验：`op=remove` 删除边清零、`strict_edges` 未声明跨模块暗边拦截、`add`/`modify` 及在盘 `keep` 端口 `symbols` 真实声明 ✗R43；v3 另拦 `Tree_cand` 驻留单变更测试文件 ✗R45）交单 / M' 调度循环+M'' 放行环（[apply-orchestration.md](apply-orchestration.md)）∧ ◉∈{资源门缺凭据，提交归档需明示，重大取向裁定，blocked，DoD}→停+列清单 ✗R31 |
| t7 | F─▶归档 | F1 契约 diff=∅⊢ ；F2 全量门禁 exit0⊢ ；F3 DoD 逐条⊢ ∧ 直译锚红转绿双证据⊢ ∧ 完成期反模式报告 `acceptance/anti-patterns.tsv` 哈希绑定独立验证报告（⚙verify f）⊢ ∧ 真机证据当前构建绑定（⚙runtime-evidence，✗R40）∧ `osmp step` 经终态门与全树 AST 架构精化围栏（✗R43）幂等收敛 `F_READY_TO_ARCHIVE`（自动勾 F1–F3，停于 ◉ F4）；F4 主 spec 转正+archive+导览（run-id 逐字符核对）□ DoD 未过⊘归档 |

### v3 无状态双树临时对抗与结构折叠闭环（`probe -> diff-sign -> sandbox-exec -> blind-synth -> rule -> fold`）

`plan.json` 声明 `schema_version: 3` 时，`validate.sh osmp step <change-dir>` 驱动下列六主态（连续失败超过 `MAX_RETRY = 2` 自动熔断进 `FUSE_HALTED` 停机待裁；v2 `schema_version: 2` 变更继续向后兼容上表 `t1–t7` 与 `M''`）：

| v3 状态 | 触发 / 路由（`NEXT_TASK_TYPE` / 代理位） | 关键产物、硬校准与转移卫条件 |
|---|---|---|
| `S0_NEED_PROBE` | `SUBAGENT_PROBE_SYNTH` / `probe` | 在仓外 `Sandbox_ephemeral/harness/`（`<tempdir>/osmp-ephemeral-<repo-hash>/<change>/`，支持 `OSMP_EPHEMERAL_ROOT` 覆盖，彻底脱离仓库父子目录树以阻断相对路径逃逸）合成 `probe_slice` 与 `probe_trace`，消费可选常数体积 `openspec/entry-seeds.json`；跑 `validate.sh osmp probe <change-dir>` 产出 `.osmp/probe.json` 进 `S1` |
| `S1_DIFF_PLAN_AND_SIGN` | `OMEGA_PLAN_REPAIR` / `HUMAN_SIGN_CHECKPOINT` | Ω 写 `plan.json`（`schema_version: 3`，含 `expected_breaks` 与可选语言无关常驻核心端到端套件 `core_suite`〔含 `runner_command`/`case_paths`/`ci_manifests`/`min_mutation_kill_rate`/`critical_ports`/`applicable_scenarios`/`product_budgets`；非空 `golden/` 未纳管报 `plan:核心套件契约非法`〕，严守按文件分叶与 `leaf.depends_on` ✗R44）及 `harness/symptom_witness`；协同态经 `evaluate_change_readiness` 统一驱动步进、审阅、`osmp model compile` 与 `S1` 签核期 `model_binding.target_revision` 一致性联检（按影响闭包区分阻塞漂移与背景漂移）；`semantic_hash` 锁定 `min_mutation_kill_rate`（默认 `0.8`，显式值 `∈ (0, 1]`；无实质生产代码变更标 `NOT_APPLICABLE`）、`critical_ports`、`applicable_scenarios` 与 `core_suite.product_budgets`；高层架构语义锁（`architectural_hash` / `architectural_sha256`）与模块内叶切分解耦——在已签活跃模块 `path_prefix` 内拆补接线叶可经 `validate.sh osmp amend-leaves` 免打扰人类重签刷新锁并精准失效受影响叶收据（越界则须回退 Stage-A 重签）；**仅高层设计、架构契约或已签策略/预算变更需要回退 Stage-A 重新签字**，代码实现缺陷、探针脚本补强或反例自修直接走子代理修复闭环，无需重签打扰人类；渲染零截断多模态 Stage-A `LOGICAL_PLAN.html`（首幕零编码噪音披露核心守护态势，明细收底 `#osmp-contract-appendix`）；人类经 `validate.sh osmp review <change-dir>`（本地 `127.0.0.1` 一次性会话令牌 `/api/sign`）或 `file://` 绝对路径回退 `validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>` 签字（✗R42），挂载只读 `tree-base` worktree 并证明 `symptom_witness` 在 `tree-base` 上呈红⊢ 进 `S2` |
| `S2_SANDBOX_EXEC` | `SUBAGENT_IMPLEMENTATION` / `implement` | 按单波并发度约束并发分派 `implement`（✗R44）；严格**只向 `Tree_cand` 写生产代码**（实现**常驻核心端到端套件受CI守护与受控路径定向放行**：`✗R45` 仅对 `core_suite.case_paths` 受控核心用例路径定向开窗，继续拦截普通一次性单测驻留，零驻留单变更测试文件），临时验证脚本写仓外 `harness/wo_<id>_verify`；每单过 `validate.sh osmp done <change-dir> --order <WO>` 对 `harness/wo_<id>_verify` 强制执行单脚本局部快验耗时硬预算门禁（默认 `15s`，可通过 `OSMP_WO_VERIFY_MAX_SEC` 配置，超时即以 `[osmp:探针脚本失格]` 阻断交单，禁止在单工单验证中串联全仓慢测）并结单写入 `.osmp/proven/<WO>.json`（记录 `verify_elapsed_sec`），全叶落账进 `S3` |
| `S3_BLIND_ADVERSARY_SYNTH` | `SUBAGENT_BLIND_ADVERSARY` / `blind-adversary` + `diff-mutator` | 替代散文重审计：四席隔离中 `blind-adversary` 必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收脱敏 `.osmp/blind_contract.json`（零业务源码与 diff 泄露硬检）+ `plan.json` 端口/状态机契约 + 基线不变量（**绝不挂载或读取 `Tree_cand` 源码，且静态拦截 `..` / `.parents` 相对路径越界 ✗R47**），写 `harness/blind_pbt`（`executed_cases > 0`，输出收缩 `STATE_FAULT_SEQ`）；`diff-mutator` 写 `harness/diff_mutator` 仅对可执行生产代码 Diff Hunk 按每决策分支 1~2 个高信号行为变异收敛生成补丁（剥离文件内联测试块与纯导入/属性/类型声明 Hunk；`manifest.json` 中 `expected_assertion` 仅限填写验证器真实输出的字面断言标记，严禁填入变异算子描述，无特定标记须置空，编译型工程可配 `harness/mutant_prebuild` 实现单变异一次编译多探针复用，严禁在探针中硬编码禁用增量编译、手删构建目录或写死静态编译线程数）；`validate.sh osmp synth <change-dir> [--pilot [N]] [--screen] [--full-mutants] [--time-budget SEC]` 强制重验全部 `proven/*.json` 文件哈希与写面闭合（`✗R17`）并跑三大语言无关校准器（`CALIBRATION_FAIL:SLICER_INCOMPLETE` 与架构 `forbidden_edges` 禁边硬阻断 `CALIBRATION_FAIL:FORBIDDEN_EDGE`、双树 `probe_trace` `INVARIANT_DRIFT` & `blind_pbt`、去注释、Python AST 剥离 docstring 与类型注解及 Go 哨兵错误 `errors.New`/`fmt.Errorf` 纯文案与私有对称字符串常量静态等价剥离的 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 全量变异击杀〔六大高效稳定击杀与自适应资源调度体系：① `expected_assertion` 语料绑定与未绑定描述词自动净化（预检与合成期对照验证器及测试源码语料自动剥离未绑定的描述性字符串，确保真实 `AssertionError` 毫秒/亚秒早停击杀不被误判为 `UNRELATED_ERROR`） + ② 跨语言反向依赖闭包剪枝与纯文档验证隔离（架构层面由 AST 围栏守 `strict_edges`/`forbidden_edges`；剪枝层结合多生态工作区包级依赖图防火墙与 Go 反向包闭包、Python AST 导入分析〔将 `.md`/`.tsv`/`.sh`/`.json` 等视作数据文件自然隔离纯文档验证脚本〕及 Shell `unittest` 目标解析，静态跳过物理无关的 `unmatched_scripts`） + ③ Fastest-First 速度优先短路与按需尾部 `fallback_pkg`（`touches` 命中优先，按 Step 3a 基线实测耗时升序优先执行亚秒级命中局部快验实现首击早停与动态脚本超时，将重型外部消费测试包回退 `fallback_pkg`〔不按目录名如 `durabletest` 排除〕延迟至前序脚本均幸存后的按需尾部兜底，无命中脚本时直接置前） + ④ 零漏检分层封顶（在 100% 覆盖全部生产决策分支、100% 可变异 Diff Hunk 与 `critical_ports` 符号/函数体切片的 Tier-1 保底前提下，解除逐行单样本锁死以裁减非分支重复算子冗余；`OSMP_MAX_MUTANTS_PER_BRANCH` 默认 2、阈值 64 / 封顶 400，`--full-mutants` 关闭封顶全量跑） + ⑤ 预检后瞬态负载衰减快恢复并发爬坡与并行槽位预热（每 Worker 独立 CoW 预热增量构建槽〔`OSMP_WORKER_BUILD_DIR`/`CARGO_TARGET_DIR` + 单调 `mtime` + 内外两级 80% CPU 动态配额 `OSMP_BUILD_JOBS`〕 + 并行 `tree-scratch` CoW 槽位预热 + 资源与吞吐感知 AIMD 无封顶自适应并发工作池 `OSMP_SYNTH_WORKERS=auto`〔预检后瞬态 `load_1m` 回落且 `vm_pressure` 正常时首样本快速爬坡逼近宿主机 80% 纯相对资源红线，向下取整 2 的次幂档位动态伸缩，不设绝对内存/磁盘字节上限〕） + ⑥ 大模块顶层 `def`/`class` 局部增量 AST 内存预检与内容寻址增量断点续跑（对大体积 Python 模块〔≥16KB〕按含装饰器的顶层 `def`/`async def`/`class` 定义局部切片增量校验语法与去注释/docstring/类型注解语义变化，跨顶层或异常自动回退全文校验） + 叶子包与文件局部性优先调度 + `--screen` 快筛水印（`screen_only` 禁折）；大变更由 `osmp step` 优先引导 `--pilot` 分层试跑校准并基于实测耗时输出无封顶 `EXEC_HINT`，试跑结果全量复用零浪费〕✗R46），仅未变异对照基线通过且变异后命中行为断言的可运行生产变异计入 `"KILLED"` / `"SURVIVED"` 分母；编译/语法错误（`COMPILE_ERROR`）、补丁失败（`APPLY_FAILED`）、超时（`TIMEOUT`）、空输出（`EMPTY_OUTPUT`）、无关错误（`UNRELATED_ERROR`）与非生产目标（`NON_PRODUCTION_TARGET`）一律不计分；并核验 `ci_manifests` 真实调用接线（支持多行 `run: |` 产品预算构建与测量同 step 顺序校验；失配报 `osmp:核心套件未接CI`）后在候选树以独立预算实跑 `core_suite`（失败产出 `CORE_SUITE_REGRESSION`），产出 `.osmp/counterexamples.json` 并按 `escalation`（`engineering` \| `agent_repair` \| `human`）三级程序化分流——**人类仅审规划期高层设计与最终折叠确认，绝不审阅代码级调用链或执行期反例**：**当有效可运行样本为零（硬阻断 `CALIBRATION_FAIL:COMPILE_ERROR` / `CALIBRATION_FAIL:NO_VALID_MUTANTS`）、生产决策分支未覆盖（`UNCOVERED_BRANCH`）、盲审适用场景缺失/空观测/跨入口不一致（`BLIND_SCENARIO_GAP`）、产品预算违例（`PRODUCT_BUDGET_VIOLATION`）或 `critical_ports` 关键分支/端口存在幸存变异时，一律交子代理修复（`agent_repair` / `S3` 补测），绝不得因总体击杀率达标而跳过放行进入 `S5_READY_TO_FOLD`**；`SURVIVING_MUTANT` 零击杀或击杀率低于 `min_mutation_kill_rate` 时亦自动升级为 `agent_repair` 打回补强验证或修缺陷，仅达标后的非关键幸存变异与未触犯架构禁边的 `UNDECLARED_BLAST`/`ORPHAN_SYMBOL` 归 `engineering` 记入附录审计账免审直通；真实契约/不变量/核心回归（`INVARIANT_DRIFT`/`STATE_FAULT_SEQ`/`CORE_SUITE_REGRESSION`）默认归 `agent_repair` 打回子代理修代码；无阻断项时**零打扰跳过 `S4` 直通 `S5_READY_TO_FOLD`** |
| `S4_COUNTEREXAMPLE_RULING` | `SUBAGENT_COUNTEREXAMPLE_REPAIR`（默认） / `HUMAN_RULING_CHECKPOINT`（仅显式高层争议 `◉`） | **严禁将文件路径、调用链或代码级反例推给人类审阅**：有效样本为零阻断、`UNCOVERED_BRANCH`、`BLIND_SCENARIO_GAP`、`PRODUCT_BUDGET_VIOLATION`、`critical_ports` 关键分支/端口幸存变异（即使总体击杀率达标）与未达 `min_mutation_kill_rate` 的 `SURVIVING_MUTANT` 等默认 `escalation: "agent_repair"` 项由 Ω 经 `osmp reopen <change-dir> --order <WO> [--cascade]` 事务化重开违规叶工单（严禁手删 `.osmp/proven/*.json` 或 `cp -p` 挪动下游文件）派 `implement` 修代码或回 `S3` 经 `osmp check-harness` 预检补测并复跑 `osmp done -> osmp synth` 直至清零（**仅高层设计、架构契约或已签策略/预算变更**如新增 `expected_breaks`、修改 ADR 或调整 `core_suite.product_budgets`/`min_mutation_kill_rate` 时，才回退修订 `plan.json` 重走 Stage-A 高层审阅重签；代码实现缺陷、探针脚本补强或反例自修无需重签）；仅显式 `escalation: "human"` 高层争议项（及底层并存兼容 `/api/rule`、`validate.sh osmp rule <change-dir> --rulings-json '...'`）渲染零编码噪音 Stage-B `LOGICAL_PLAN.html`（概念组件原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表，工程项仅入附录审计账），保留 `reject`（重开打回 `S2_SANDBOX_EXEC`）/ `waive`（强制非空 `reason` ✗R48）/ `fold_as_law`（`type_or_visibility` \| `entry_assertion` \| `topology_rule` + `law_target` ✗R48）协议兼容；清零无 `reject` 进 `S5` |
| `S5_READY_TO_FOLD` | `SUBAGENT_LAW_INTERNALIZE` / `HUMAN_FOLD_CHECKPOINT`（`◉`） | 先派 `implement` 将 `fold_as_law` 守卫/断言内化进 `Tree_cand` 生产入口并完成双树复验；再由人类确认执行 `validate.sh osmp fold <change-dir> [--bootstrap-model]`（拒收携带 `screen_only` 水印的快筛结果并强制重验全部 `proven/*.json` 文件哈希与写面闭合 `✗R17`），基于 `synth` 快照的新增非注释 Diff 行核验代码铁律、强制复跑全部 `wo_*_verify`、复验 `core_suite` CI 直接执行完整性（失配报 `osmp:核心套件未接CI`）、复跑 `core_suite`（失败报 `osmp:核心套件回归未清`）并对同一构建标识（`artifact_sha256`）重测 `product_budgets`（任一失败均保留变更目录、即焚沙箱与既有拓扑不覆盖），通过后自动将通过的仓内验证回执（`execution_receipt`）归一化回写至 `openspec/model/`（`--bootstrap-model` 支持首次受控自举而不污染纯 `topology.json` 极简仓），原子写入 `openspec/topology.json#core_suite`（含 `min_mutation_kill_rate`/`critical_ports`/`applicable_scenarios`/`product_budgets`）供后续变更自动继承，同步结构至常数体积 $O(\|M\|)$ `openspec/topology.json`（及可选 `openspec/entry-seeds.json` / `openspec/specs/`，保护顶层 `openspec/specs/orchestration/spec.md` 不被子变更覆盖），输出 `FOLD_RECEIPT`，并物理焚毁 `tree-base`、`tree-scratch`、`Sandbox_ephemeral` 与 `openspec/changes/<change>/`（零 $O(t)$ 历史验证债） |
| `FUSE_HALTED` | `OMEGA` → `HUMAN_VIA_OMEGA`（`◉` 熔断） | 任意状态连续失败超过 `MAX_RETRY = 2` 次立即熔断停机，禁止无界重试，由 Ω 汇总实证交人类定夺根因或重开 |

## 三 内嵌机（定义位在 apply，⊘ 此处重复）

M' 调度循环 → [apply §九](apply-orchestration.md) ✗R28 ｜ M'' 放行环 → [apply §十一](apply-orchestration.md) ✗R35

## 四 ⚙ 强制调用

□ ⚙exit0 = 卫条件唯一判据 □ 机器可拦项→⚙ ；语义偏差→S5 人审∨M'' 审
□ 工具边界、语义偏移四层检测、审核收敛 ✗R41、四幕审阅台、归档级联、单按钮喂食器路由、✗R44 分叶铁律、LOGICAL_PLAN.html 审阅与各命令全参数 → [references/commands.md](references/commands.md)（**执行命令前必读对应条目**；本节仅为索引）

```bash
scripts/validate.sh osmp step <change-dir>                               # 读 NEXT_TASK_TYPE / EXECUTOR_ROLE 并驱动状态转移、刷新 LOGICAL_PLAN.html
scripts/validate.sh osmp probe <change-dir>                              # v3 S0：仓外 probe_slice & probe_trace 生成 .osmp/probe.json
scripts/validate.sh osmp review <change-dir> [--no-browser] [--once]     # archify 渲染审阅页并起本地审阅服务
scripts/validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>    # 双凭证锁定 semantic_sha256 / ack_digest
scripts/validate.sh osmp feedback <change-dir> --feedback-json '<json>'  # truth_envelope CAS 落盘批注；未决批注阻断 sign
scripts/validate.sh osmp done <change-dir> --order <WO>                  # 子代理交单围栏：写面越界（同轮就绪兄弟单写面放行，并放行 reopen 冻结下游）/ 探针防呆 / mtime 护栏 / 冷编译温测 / ✗R43 / ✗R45
scripts/validate.sh osmp reopen <change-dir> --order <WO> [--cascade]    # v3 事务化 DAG 重开工单：支持动态分单/静态合批收据叶级对齐并按拓扑保留或冻结同批及下游已证文件哈希（免手删 proven 撞 R17 与 cp -p 旧 mtime）
scripts/validate.sh osmp amend-leaves <change-dir> [--plan <file>]       # v3 模块内叶修订免重签：活跃模块 path_prefix 内拆补接线叶刷新锁并失效受影响叶收据（越界重签）
scripts/validate.sh osmp check-harness <change-dir>                      # v3 零熔断预检：一次校验探针 set -e 防呆、blind_pbt 视野隔离、diff_mutator Hunk/分支覆盖、跨语言语法、顶层增量 AST 内存预检与 expected_assertion 语料绑定校验
scripts/validate.sh osmp synth <change-dir> [--pilot [N]] [--screen] [--full-mutants] [--time-budget SEC]  # v3 S3：语言无关校准器 + 跨语言（Go/Python AST/Shell unittest）反向闭包剪枝 + Fastest-First/尾部 fallback + 哨兵文案剥离与 expected_assertion 净化 + 零漏检分层封顶/全量开关 + 负载衰减自适应并发 + 快筛水印禁折
scripts/validate.sh osmp rule <change-dir> (--rulings-json '...' | --rulings-file PATH)  # v3 S4：反例裁决（仅 escalation: human 停机）
scripts/validate.sh osmp fold <change-dir> [--bootstrap-model]           # v3 S5：fold_as_law 核验 + 复跑全部 wo_*_verify + 回执回写/受控首次自举后折叠
scripts/validate.sh osmp compile|view|status <change-dir>                # 编译四件套 / 重绘 LOGICAL_PLAN.html / 只读状态
scripts/validate.sh osmp model <init|status|validate|inspect|drift|render|preview|diff|contribute|research|compile|explore-plan|feedback-resolve|recover|review> [args...] [--root DIR | --repo DIR] [--json] [--help]  # 持久项目模型 15 子命令（简写：scripts/validate.sh model ...）
scripts/validate.sh osmp model init [--from-plan PATH] [--project NAME] [--unknown-scope SCOPE ...] [--contributor NAME]
scripts/validate.sh osmp model status|validate|recover [--root DIR] [--json]
scripts/validate.sh osmp model inspect [OBJECT_ID] [--kind KIND] [--domain DOM] [--text QUERY] [--trace]
scripts/validate.sh osmp model drift [--scan-dir DIR ...] [--fail-on-drift]  # 只读检测代码漂移，不静默覆盖模型
scripts/validate.sh osmp model render [--out PATH] [--mode project|co_creation|change_review] [--change-dir DIR] [--candidate ID] [--focus OBJ_ID]
scripts/validate.sh osmp model preview <change-dir> [--candidate ID] [--out PATH] [--mode change_review|co_creation] [--focus OBJ_ID] [--no-render]
scripts/validate.sh osmp model diff <change-dir> [--candidate ID] [--against CAND_B]
scripts/validate.sh osmp model contribute <change-dir> --kind fact|hypothesis|preference|question|confirmation --quote TEXT --contributor NAME [--content TEXT_OR_JSON] [--target ID ...] [--dep K=V ...] [--mode single_request|rough_idea|full_proposal|exploration_only]
scripts/validate.sh osmp model research <change-dir> <register|budget|counter-evidence|collect|merge|terminate|list> [args...]
scripts/validate.sh osmp model compile <change-dir> [--candidate ID] [--out PATH] [--why TEXT]  # 经 evaluate_change_readiness 编译含 model_binding 的 plan.json
scripts/validate.sh osmp model explore-plan [<change-dir>] [--intent TEXT] [--mode MODE]        # 正向探索双门禁收敛规划
scripts/validate.sh osmp model feedback-resolve <change-dir> --feedback-id ID --status STATUS [--note TEXT] [--contributor NAME] [--linked-ref REF] [--resolved-in-revision REV]  # 原位反馈结案追踪
scripts/validate.sh osmp model review [change-dir] [--mode project|co_creation|change_review] [--candidate ID] [--focus OBJ_ID] [--host HOST] [--port PORT] [--no-browser] [--once]  # 支持 /?mode=&candidate=&focus= 与 /plan 互链
scripts/validate.sh witness <change-dir>                                 # 承诺见证三分类硬门
scripts/validate.sh comments <change-dir> [--root DIR]                   # 约束性注释见证登记门（✗R37）
scripts/validate.sh antipattern coverage|diagnose|report|retire|escalate # R01–R48 注册表与四要素诊断
scripts/validate.sh top|sub|orch|sub/orch|review <dir>                   # 规划结构
scripts/validate.sh r-ids references/anti-patterns/                      # R 定义唯一 + 编号一致
scripts/validate.sh claims <change-dir> <s5|f>                           # 承诺登记表机判
scripts/validate.sh closure <change-dir>                                 # 产品叶闭合
scripts/validate.sh verify <change-dir> <s5|f>                           # 独立验证报告机判
scripts/validate.sh constants <change-dir>                               # 契约常数闭合
scripts/validate.sh checkcov <rules.tsv>                                 # 元门：规则降级变异必红
scripts/validate.sh runtime-evidence <manifest.tsv>                      # 真机证据 SHA-256 绑定
scripts/validate.sh doctor                                               # 环境健康度自检（含 doctor:runtime_copy 部署运行副本漂移检查，OSMP_DEPLOYED_SKILL_DIRS）
scripts/validate.sh selftest                                             # 检查器改规则必跑
scripts/after-write.sh <file> <anchor>                                   # 写后三连
scripts/validate.sh wave <change-dir>                                    # 调度器：每回报/叶 done 后即跑，就绪≥2 并发派发
scripts/validate.sh leaf ready|done|status|guard ...                     # 叶生命周期
```

## 五 R 守卫索引

✗R# 语义名与全案实证（`R01–R48`，含兼容锚 `R01–R43`）→ [references/anti-patterns/README.md](references/anti-patterns/README.md) 守卫索引表（R#→状态机挂点）与各 R 文件；追加性 ⚙r-ids。
v3 新增守卫速览：`✗R44` 分叶过粗与早合批并发塌缩（强制按文件分叶、`leaf.depends_on`、仅按单波并发度合批）｜`✗R45` 候选树驻留一次性测试（`Tree_cand` 零驻留单变更测试，临时验证落仓外 `Sandbox_ephemeral/harness/`；仅对 `core_suite.case_paths` 受控核心用例路径定向放行，非空 `golden/` 未纳管报 `plan:核心套件契约非法`）｜`✗R46` 假探针漏扫与空跑失格（`CALIBRATION_FAIL:SLICER_INCOMPLETE`、`executed_cases > 0`、`symptom_witness` 基线红证、去注释及 Python AST 剥离 docstring 与类型注解伪变异的 SHA256 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 变异击杀，`breaking: false` 稳定公开端口正常调用免报 `UNDECLARED_BLAST`；`ci_manifests` 失配报 `osmp:核心套件未接CI`、折叠复跑失败报 `osmp:核心套件回归未清`、零击杀或低于 `min_mutation_kill_rate` 的 `SURVIVING_MUTANT` 升 `agent_repair`）｜`✗R47` 盲对抗视野泄露与基线树污染（`blind-adversary` 严禁挂载或读取 `Tree_cand`，且保持 `tree-base` 只读）｜`✗R48` 豁免失据与铁律未内化折叠（硬校准不可豁免、`waive` 必有非空 `reason`、`fold_as_law` 必带定律类型与 `law_target` 且内化双树复验后方可执行 `osmp fold`）。

## 六 读取地图+旧锚映射

S5→[review-checklist.md](review-checklist.md)｜S6/M'/M''→[apply-orchestration.md](apply-orchestration.md)｜复盘/回写/R 实证→[references/anti-patterns/README.md](references/anti-patterns/README.md)
旧锚：六阶段↦t1–t7｜六条最易忘↦转移表卫列｜「收尾 F 任务」↦t7

## 七 持久项目模型与协作流程

全新会话无需记忆历史对话或依赖已清理的临时变更目录，直接以仓库 `openspec/model/`（及变更态规范目录 `<change>/model/`，自动兼容迁移旧 `<change>/openspec/model/`）和 `inherited_context` 跨会话认知继承为长期基线按以下规范推进；命令简写 `scripts/validate.sh model` 与 `scripts/validate.sh osmp model` 等价（通用参数 `--root DIR | --repo DIR`、`--json`、`--help`；全参数细则后续衔接 [references/commands.md](references/commands.md)）。禁止按样本项目写死规则或口径。

### 7.1 五大协作流程（新会话照章执行）

1. **首次建模（不强迫同时提变更需求）**：
   - 导入已有计划：`scripts/validate.sh osmp model init --from-plan <path> --root <DIR>`；
   - 无既有计划时以空基线（`empty`）或局部域渐进起步（传入 `--unknown-scope` 显式登记未建模边界，态为 `partial`）；
   - 协作入口支持四种起步形态（`contribute --mode` / `explore-plan --mode`）：单句诉求（`single_request`）、已有思路（`rough_idea`）、完整方案（`full_proposal`）、纯探索问答（`exploration_only`）。
2. **局部更新、正向探索双门禁收敛与共创纪律**：
   - 按稳定对象 ID 执行局部增量与影响闭包计算，仅重算受影响候选与失效依赖的局部确认，保留未受影响确认；确认与反馈按 `(review_candidate_id, target_id)` 复合键隔离；
   - **正向探索双门禁收敛**（由 `evaluate_change_readiness` 统一驱动步进、审阅、`osmp model compile` 与 `S1` 签核期 `model_binding.target_revision` 一致性联检，按影响闭包区分阻塞漂移与背景漂移）：零阻断且有效变更目标成立 → `READY_TO_COMPILE`；纯探索问答零阻断完成 → `EXPLORATION_COMPLETE` 终态；缺目标增量 → `TARGET_DELTA_REQUIRED`；反证仅作用于显式绑定假设或目标交集 → `CHALLENGED_HYPOTHESIS_UNRESOLVED`（废除无作用域广播误伤）；
   - **纯探索边界与候选阻塞隔离**：`exploration_only` 模式永不进入 `READY_TO_COMPILE`（仅有未验证假设或提问时保持 `EXPLORATION_REQUIRED`；具备 `fact` 事实贡献或已合入研究结论时收敛至 `EXPLORATION_COMPLETE` 交付调研报告）；局部阻塞反馈按 `review_candidate_id` 隔离（候选 A 的局部阻塞不阻断候选 B，切回候选 A 仍阻塞；未绑定候选 ID 的全局阻塞对所有候选生效）；
   - 简单明确修改零无关追问，直接落增量并校验；
   - 贡献记录（`contribute --kind`）严格区分五类：`fact`（事实）/ `hypothesis`（推测）/ `preference`（偏好）/ `question`（提问）/ `confirmation`（确认），必保留原话（`--quote`）与贡献人（`--contributor`）；**提问绝不可冒充或当作确认**；
   - 研究六阶段分离：`register`（登记）/ `budget`（预算）/ `counter-evidence`（反证）/ `collect`（回收）/ `merge`（合入）/ `terminate`（终止），可用 `list` 查队列；**迟到研究（`late_arrival`）必入待合入队列（`pending_merge`），严禁漏合**；反证登记与合入共用 `_validate_refutation_scope` 有效作用域校验，拒绝虚假（`missing`）、非假设（`not_hypothesis`）、已替换（`superseded`）或混合无效假设 ID（失败抛 `invalid_refutation_scope` 并保持协作态原子不变）；否定性或全假设推翻的研究结论（无正向 `target_updates` 且无有效增量，如 `supersede_hypothesis`、带反证未驳回或含否定结论标记）不得独立构成可编译目标；
   - 独立任务不因阻塞取舍而冻结，受阻项单独列示等待人工裁定。
3. **来源不明、证据五档真实性分层与代码漂移**：
   - 严格区分空基线（`empty`）、部分已建模未知范围（`partial` + `unknown_scopes`）与完整基线（`complete`），⊘ 虚构未建模域；
   - 证据状态四档（`实测 [verified]`、`推演 [inferred]`、`缺证据 [missing]`、`证据过期 [stale]`）配合细粒度五档真实性分层严格区分：命令在盘声明（`inferred` / `command_declared`）与真实运行凭据（`execution_receipt`）严禁混同——**仅严格整数 `exit_code == 0`（`type(exit_code) is int`，拒收布尔值/字符串）且命令摘要（`command_sha256`）与被测内容摘要（`subject_sha256`）完整匹配的回执方可晋升为 `verified` / `behavior_tested`**（读入、分级、晋升与增量保留共用 `_evaluate_execution_receipt` / `_has_passing_execution_receipt` 同一判据）；五档依次为 `behavior_tested`、`symbol_verified`、`file_exists`、`inferred/command_declared`、`stale_hash/counter_example/missing_target`；缺失或过期条目不得标为实测；
   - `model drift`（支持 `--scan-dir DIR`、`--fail-on-drift`）只读报告模型与代码的漂移差异，由 Agent 研判修订建议；程序绝不静默以代码覆盖模型。
4. **两类审阅（职责边界互不替代）**：
   - **① 共创 / 局部修订审阅**：通过 `model review` 本地服务（支持 `?mode=&candidate=&focus=` 多候选实时切换对比及 `/plan` 计划视图互链）及 `POST /api/model-feedback` 执行（与 `/api/sign`、`/api/rule`、`/api/feedback` 共用一次性内存会话令牌）；服务端按基线修订与对象内容哈希做 `409` `STALE_REVISION` / `STALE_OBJECT_VERSION` 防陈旧校验；支持六类法定原位动作：`annotate`（局部批注）、`request_research`（发起研究）、`propose_alternative`（提出替代）、`confirm_target`（局部确认）、`resolve_tradeoff`（原位拍板取舍）、`select_candidate`（切换选定候选），并经 `osmp model feedback-resolve` 结案追踪；提问绝不可冒充确认。
   - **② 计划正式签核与反例裁决**：沿用既有 `osmp review` / `LOGICAL_PLAN.html` 6-Hash CAS 签核、`osmp sign`、Stage-B `osmp rule`、`osmp fold`——既有签核与审批门禁不可绕过，且熔断 `FUSE_HALTED`（`MAX_RETRY = 2`）始终优先。
5. **三种阅读入口（Archify v3.4+ 全原生多图表同源投影）**：
   - **① 项目认知（`project`）**：视为 $M_0 = \varnothing$ 空基线变更，无会话、无临时变更目录即可离线重建（`model render --mode project`），支持场景 → 机制 → 源码与测试往返追溯（`model inspect --trace`）；
   - **② 方案共创（`co_creation`）**：呈现原话贡献、多候选切换对比、研究反证与原位阻塞取舍；
   - **③ 变更审阅（`change_review`）**：呈现 7 维语义差异（`capabilities` / `structure` / `data` / `mechanisms` / `behavior` / `constraints` / `implementation`）、主线分叉点新旧对照与可展开全量细节差异。
   - 计划视图与模型视图经 `project_plan_via_model` 同源投影，内嵌 Archify 原生 `tree`、`architecture` 合并超集 + `steps`、`sequence` 分叉、`lifecycle` 状态机含恢复策略、`workflow`、`erd`、`metric` 与 `nodeSources` 源码锚点；OSMP 审阅台仅注入极薄非侵入式决策摘要、模式/计划互链与原位动作坞。三种入口均支持聚焦对象联动（`--focus OBJ_ID`）、层级展开与返回原位。

### 7.2 可恢复发布、回执回写与中断恢复

- `osmp fold`（支持 `--bootstrap-model` 首次受控自举而不污染纯 `topology.json` 极简仓）对启用持久模型的项目先核对已签目标与实际实现（发现偏离即阻断发布）；`osmp synth` 与 `osmp fold` 入口均强验全部 `proven/*.json` 写面哈希闭合与已证工单验证脚本聚合摘要（`verify_sha256`，脚本变动或摘要缺失即按 `✗R17` 阻断，须运行 `osmp reopen --order <WO>` 复验刷新），并拒收 `screen_only` 快筛水印；随后经 `model_fold` 同锁暂存四类长期产物（`openspec/model/`、`openspec/specs/`、`openspec/topology.json`、`openspec/entry-seeds.json`）并将通过的仓内验证回执（`execution_receipt`）归一化回写至 `openspec/model/`（`writeback_execution_receipts` / `_receipt_matches_evidence` 按 `evidence_id` → `contract_id` → 命令/摘要 → 无命令持久路径精确匹配，禁止按同路径或契约标识串用不同命令的回执）；完成校验、渲染核验与备份交换并**回读校验通过后**，才清理临时变更目录与 `openspec/.generated/` 派生缓存（`changes/<change>/`、`project/`）。收尾运行 `osmp doctor` 核查 `~/.qoder/skills/openspec-multilevel-planning*` 部署运行副本漂移（`doctor:runtime_copy` / `OSMP_DEPLOYED_SKILL_DIRS`）并同步。
- 任一阶段中断、实现偏离或渲染失败均保留原基线与临时数据（未清理变更目录与沙箱），先执行 `scripts/validate.sh osmp model recover --root <DIR>` 依据事务日志（`openspec/.model-publish-journal.json`、锁 `openspec/.model-publish.lock`、账本 `openspec/.model-publish-ledger.json`）恢复一致状态，再幂等重试 `osmp fold`。

### 7.3 自动化验收与主观体验分离声明

- **自动化留证范围**：自动回归、隔离项目两轮演进回放、无缓存离线重建与浏览器检查（含桌面 / 窄屏无关键标签截断与离线签字按钮键盘焦点可达）由自动化执行并输出可复跑凭据。
- **主观体验边界**：理解效率与主观阅读体验明确标为**待用户实际应用后反馈**，严禁代填「已达标」或替用户确认主观感受。
