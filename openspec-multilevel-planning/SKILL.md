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
- **子代理分派（必派 ⊘ 主代理代劳；v3 四席隔离代理位 + v2 兼容位）**：①**探针子代理（`probe`，v3 `SUBAGENT_PROBE_SYNTH`）**：在仓外 `Sandbox_ephemeral/harness/` 合成 `probe_slice` 与 `probe_trace`，消费可选常数体积 `openspec/entry-seeds.json`，交 `validate.sh osmp probe` 产 `.osmp/probe.json` ②**实施子代理（`implement`）**：承接 `SUBAGENT_IMPLEMENTATION`（按文件分叶、仅按单波并发度合批 `✗R44` 吐出的无交集 `WORK_ORDER`；v3 严格只向 `Tree_cand` 写生产代码、零驻留单变更测试文件 `✗R45`，临时验证写至仓外 `harness/wo_<id>_verify`，经 `osmp done` 结单入 `.osmp/proven/<WO>.json`）、`SUBAGENT_LAW_INTERNALIZE`（`S5` 将 `fold_as_law` 守卫/断言内化至 `Tree_cand` 生产入口并过双树复验）及 v2 `SUBAGENT_DAY1_RED`/审后修复单 ③**盲审对抗子代理（`blind-adversary`，v3 `SUBAGENT_BLIND_ADVERSARY`）**：必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收 `plan.json` 端口/状态机契约 + 基线不变量（**绝不挂载或读取 `Tree_cand` 源码，且静态拦截 `..` / `.parents` 相对路径越界 `✗R47`**），写 `harness/blind_pbt`（`executed_cases > 0`，产出收缩 `STATE_FAULT_SEQ`） ④**变异体子代理（`diff-mutator`，v3 `SUBAGENT_BLIND_ADVERSARY`）**：写 `harness/diff_mutator` 生成覆盖每个代码 Diff Hunk 的 AST 变异补丁，由 `osmp synth` 在 `tree-scratch` 上执行去注释及 Python AST 剥离 docstring 与类型注解伪变异校准与击杀（`✗R46`） ⑤**独立只读审计子代理（`readonly-auditor`，v2 兼容，每轮新开 `≠实施者 ∧ ≠Ω`）**：承接 v2 `S5 round-1` 规划语义审查、波次收尾偏差评估（`✗R30`）、代码层 `CodeReview` 与 `SUBAGENT_READONLY_AUDIT`（`M''` 冻结包络独立终审）；`S1–S3` 广域调研可另派只读探查子代理。
- **例外准入（仅三类且必留痕）**：①同单重派 ≥3 次未清且不可再拆时 Ω 亲做并记台账（仍须过 `osmp done` 与盲审对抗/独立只读终审，⊘ Ω 自审）②共享面常数冻结（R22）或经实证确真的越域微小裁决修复（`✗R8`）③用户显式指令单代理直跑。

## 一 结构 □

```
openspec/
├── topology.json                            # v3 常数体积 O(|M|) 拓扑真相（fold 折叠沉淀）
├── entry-seeds.json                         # 可选常数体积入口种子（probe 消费，fold 同步）
├── specs/                                   # 长期规格真源（可选随 fold / F4 转正）
└── changes/<top>/                           # 一级活跃变更（v3 fold 后物理焚毁，零 O(t) 历史验证债）
    ├── plan.json / LOGICAL_PLAN.html        # 唯一结构化计划真源 v3(schema_version: 3) / 兼容 v2(plan.yaml) + 按需编译、.gitignore 忽略不入库的 Projection 派生物（含 .osmp/archify/*.html，严禁随归档提交入 Git）零截断离线多模态 H5 Stage-A/B 审阅签字与反例裁决页
    ├── .osmp/                               # 无状态凭证目录（零 state.json）：probe.json / plan.lock.json(semantic_sha256+ack_digest) / compiled-manifest.json / proven/<WO>.json / counterexamples.json / feedback.json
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
| `S1_DIFF_PLAN_AND_SIGN` | `OMEGA_PLAN_REPAIR` / `HUMAN_SIGN_CHECKPOINT` | Ω 写 `plan.json`（`schema_version: 3`，含 `expected_breaks`，严守按文件分叶与 `leaf.depends_on` ✗R44）及 `harness/symptom_witness`；渲染零截断多模态 Stage-A `LOGICAL_PLAN.html`；人类经 `validate.sh osmp review <change-dir>`（本地 `127.0.0.1` 一次性会话令牌 `/api/sign`）或 `file://` 绝对路径回退 `validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>` 签字（✗R42），挂载只读 `tree-base` worktree 并证明 `symptom_witness` 在 `tree-base` 上呈红⊢ 进 `S2` |
| `S2_SANDBOX_EXEC` | `SUBAGENT_IMPLEMENTATION` / `implement` | 按单波并发度约束并发分派 `implement`（✗R44）；严格**只向 `Tree_cand` 写生产代码**（零驻留单变更测试文件 ✗R45），临时验证脚本写仓外 `harness/wo_<id>_verify`；每单过 `validate.sh osmp done <change-dir> --order <WO>` 对 `harness/wo_<id>_verify` 强制执行单脚本局部快验耗时硬预算门禁（默认 `15s`，可通过 `OSMP_WO_VERIFY_MAX_SEC` 配置，超时即以 `[osmp:探针脚本失格]` 阻断交单，禁止在单工单验证中串联全仓慢测）并结单写入 `.osmp/proven/<WO>.json`（记录 `verify_elapsed_sec`），全叶落账进 `S3` |
| `S3_BLIND_ADVERSARY_SYNTH` | `SUBAGENT_BLIND_ADVERSARY` / `blind-adversary` + `diff-mutator` | 替代散文重审计：四席隔离中 `blind-adversary` 必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收 `plan.json` 端口/状态机契约 + 基线不变量（**绝不挂载或读取 `Tree_cand` 源码，且静态拦截 `..` / `.parents` 相对路径越界 ✗R47**），写 `harness/blind_pbt`（`executed_cases > 0`，输出收缩 `STATE_FAULT_SEQ`）；`diff-mutator` 写 `harness/diff_mutator` 生成覆盖全部代码 Diff Hunk 的 AST 补丁；`validate.sh osmp synth <change-dir>` 跑三大语言无关校准器（`CALIBRATION_FAIL:SLICER_INCOMPLETE` 与架构 `forbidden_edges` 禁边硬阻断 `CALIBRATION_FAIL:FORBIDDEN_EDGE`、双树 `probe_trace` `INVARIANT_DRIFT` & `blind_pbt`、去注释及 Python AST 剥离 docstring 与类型注解伪变异的 SHA256 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 变异击杀〔采用 `touches` 命中优先 + 耗时升序短路路由 + 调用图反向影响闭包剪枝 + 多 `tree-scratch` 并发工作池 `OSMP_SYNTH_WORKERS`〕✗R46），产出 `.osmp/counterexamples.json` 并按 `escalation`（`engineering` \| `agent_repair` \| `human`）三级程序化分流——**人类仅审规划期高层设计与最终折叠确认，绝不审阅代码级调用链或执行期反例**：未触犯架构禁边的 `UNDECLARED_BLAST`、`SURVIVING_MUTANT`、`ORPHAN_SYMBOL` 全归 `engineering` 记入附录审计账免审直通；真实契约/不变量回归（`INVARIANT_DRIFT`/`STATE_FAULT_SEQ`）默认归 `agent_repair` 打回子代理修代码；无阻断项时**零打扰跳过 `S4` 直通 `S5_READY_TO_FOLD`** |
| `S4_COUNTEREXAMPLE_RULING` | `SUBAGENT_COUNTEREXAMPLE_REPAIR`（默认） / `HUMAN_RULING_CHECKPOINT`（仅显式高层争议 `◉`） | **严禁将文件路径、调用链或代码级反例推给人类审阅**：默认 `escalation: "agent_repair"` 由 Ω 直接重开违规叶工单派 `implement` 修代码并复跑 `osmp done -> osmp synth` 直至清零（确需变更原签字高层设计边界如新增 `expected_breaks` 或修改 ADR 时，回退修订 `plan.json` 重走 Stage-A 高层审阅）；仅显式 `escalation: "human"` 高层争议项（及底层并存兼容 `/api/rule`、`validate.sh osmp rule <change-dir> --rulings-json '...'`）渲染零编码噪音 Stage-B `LOGICAL_PLAN.html`（概念组件原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表，工程项仅入附录审计账），保留 `reject`（重开打回 `S2_SANDBOX_EXEC`）/ `waive`（强制非空 `reason` ✗R48）/ `fold_as_law`（`type_or_visibility` \| `entry_assertion` \| `topology_rule` + `law_target` ✗R48）协议兼容；清零无 `reject` 进 `S5` |
| `S5_READY_TO_FOLD` | `SUBAGENT_LAW_INTERNALIZE` / `HUMAN_FOLD_CHECKPOINT`（`◉`） | 先派 `implement` 将 `fold_as_law` 守卫/断言内化进 `Tree_cand` 生产入口并完成双树复验；再由人类确认执行 `validate.sh osmp fold <change-dir>`，基于 `synth` 快照的新增非注释 Diff 行核验代码铁律并强制复跑全部 `wo_*_verify`，将结构沉淀至常数体积 $O(\|M\|)$ `openspec/topology.json`（及可选 `openspec/entry-seeds.json` / `openspec/specs/`，保护顶层 `openspec/specs/orchestration/spec.md` 不被子变更覆盖），输出 `FOLD_RECEIPT`，并物理焚毁 `tree-base`、`tree-scratch`、`Sandbox_ephemeral` 与 `openspec/changes/<change>/`（零 $O(t)$ 历史验证债） |
| `FUSE_HALTED` | `OMEGA` → `HUMAN_VIA_OMEGA`（`◉` 熔断） | 任意状态连续失败超过 `MAX_RETRY = 2` 次立即熔断停机，禁止无界重试，由 Ω 汇总实证交人类定夺根因或重开 |

## 三 内嵌机（定义位在 apply，⊘ 此处重复）

M' 调度循环 → [apply §九](apply-orchestration.md) ✗R28 ｜ M'' 放行环 → [apply §十一](apply-orchestration.md) ✗R35

## 四 ⚙ 强制调用

□ ⚙exit0 = 卫条件唯一判据 □ 机器可拦项→⚙ ；语义偏差→S5 人审∨M'' 审

□ 工具边界 ≔ ⚙ 只判结构/字面在场（`sub` 传**域目录**，顶层走 `review`；逐叶锚由 ⚙anchors 判形（命令非空、三锚同行、正负锚名进命令、消费者锚 路径#记号 可解析——路径先按仓根解析，仓根没有时依 `CLOSURE_EXTRA_ROOTS` 各扩展根依次解析），锚的语义质量仍归 S5 c10；`closure` 只判声明、引用与证据项在场，post_* 三态条件充分性归 S5 c13/M''/独立审计）——⊘ 以 ⚙绿 宣称语义正确
□ 语义偏移（保证强度漂移，如「有界」滑成无条件保证）≡ 条件语义问题，检测分四层：①锚作法院（正常绿锚＋故障可破锚成对钉死语义，措辞越界即与锚矛盾）②承诺登记表＋引用闭合（每条性质 id/claim/condition/anchors，canonical 家唯一，他处只引用）③强度词扫描器＝发现清单（warn-only，词表可绕过 ⊘ 当门）④条件充分性归 S5 c11 与 M'' 人审，永不宣布风险消除
□ 审核收敛 ✗R41 ≔ 每轮派发前冻结审核包络{待验声明，T，不变量，排除，探针预算，收敛判据}；blocker 入 frontier，包络外观察入 observations，同根因变体合并；放行须包络全覆盖+frontier 空+根因关闭+观察处置（[apply §十一](apply-orchestration.md)）
□ 四幕高层设计与核心算法审阅台 ≔ S2–S3 规划推荐并在 `plan.json` 声明 `design_brief`（物理分离人类高层审阅层与机器围栏契约层，历史旧计划自动去噪兼容投影），由 `plan_ir` 强制执行三重静态硬门：`plan:高层简报失格`（必填段与字数预算校验）、`plan:核心算法披露缺失`（每项核心算法完整披露「输入前提 → 核心判据/状态分支 → 边界与正确性不变量」3~6 步三要素机理与已声明承载叶映射）、`plan:高层混入编码噪音`（拦截文件路径、函数参数签名、`key=value` 与 `domain#leaf` 叶号混入高层描述，支持无路径分隔符的 `Node.js` 等生态技术专名豁免）；S5 `LOGICAL_PLAN.html` 主视口控制在 2~3.5 屏（1440×900 下 ≤ 3200px）并按顶栏及 `J`/`K`/`Space` 焦点流同序固定为四幕：①变更背景与目标（`#answer` / `act-1-background`）→ ②高层架构全景（`act-2-architecture`，左人话因果导览 + 右常驻紧凑概念图 `.guided` 左右同屏并排）→ ③核心算法与关键机制（`act-3-algorithms`，左 3~6 步三要素机理卡 + 右常驻流程图 `.guided` 左右同屏并排）→ ④关键方案取舍与外部影响（`act-4-tradeoffs` / `#panel-tradeoffs-impact` 单张原生满宽 `comparison` 方案取舍表）；主视口完全委托单次 Archify 原生 `.guided` 全亮画布与第四幕原生满宽 `comparison` 方案取舍表（零二次抠图、零常驻 `.focusing` 置灰、零底层枚举三态回漏）；`LOGICAL_PLAN.html` 与 `.osmp/archify/*.html` 属于按需编译、`.gitignore` 忽略不入库的 `Projection` 派生物（严禁随归档提交入 Git）；端口函数签名、公开符号、保留模块明细、异常三态 `DISK`/`MEM`/`RETRY`、`#work-orders-dag` 波次泳道与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的唯一折叠附录 `<details id="osmp-contract-appendix">`，同时统一 `[C 批注]` 入口（隐藏冗余追问按钮、恢复图节点原生点击检视、支持批注草稿单条编辑 `data-edit-note` 与删除 `data-del-note` 并按 `state.notes.length` 回退签字态）
□ 常见结构 FAIL（已拦项自查）：验证并入 `- [ ]` 行内（缩进续行=红）｜ORCHESTRATION 用「一、结论/二、编排四问/三、明细/四、台账」字面｜域 proposal 四要素含「接口面」｜逐叶锚缺项（命令为空、三锚不同行、命令漏点名锚、消费者锚不可解析）｜一级 tasks 混入叶形行｜已勾叶无台账凭据（台账存在时）
□ 归档级联（实测）：`openspec archive` CLI 只合**一级** delta，二级域 delta 须人工转正主 spec（原字节搬运，禁 `## ADDED` 直写；直写 `#### Scenario:` 规格的变更在转正主 `openspec/specs/`、刷新 `leaf guard` 与编译勾选 `F4` 后，以 `openspec archive <name> --yes --skip-specs --no-validate` 归档）；转正后主 spec **首次进入** spec-hygiene/doc-links/doc-budget 扫描集 ⇒ 归档提交前预跑 `check-openspec.sh`＋`check_spec_hygiene.py`＋`check_doc_budget.py`（规格转正的结构增长走 raises 具名登记）；hygiene 是变异门 control，红则 mutations 作废并连坐 required/preflight。归档目录冻结：`claims`/`verify` 按活跃路径三层深度与变更名解析，全通凭据与 F 勾选须在 `archive` **之前**落盘冻结，否则凭据只能记在 PR/commit（只附勘误不改写）

□ 单按钮喂食器（`v3` 双树临时对抗与结构折叠 + 向后兼容 `v2` + 零 `state.json` 第二真相 + 任务类型路由）：以 `plan.json`（`v3` `schema_version: 3` 含 `expected_breaks` 与按文件分叶契约，向后兼容 `v2` 与 `plan.yaml`，已废弃 `v1` `dataflow`/`allow_edges`）为唯一结构化计划真源——建模 `adrs`、组件端口签名（`ports`/`symbols`）、带 `op` 的契约依赖边与 `strict_edges`、`state_ownership`（`Authority`/`Projection` 状态主权）及双核心逻辑 `core_logic`（对齐控制流分叉 `sequences` 与扩展状态机 `state_machines` 异常后置 `failure_post`（`disk`/`memory`/`retry`）三态），一切非 `keep` 增量绑定承载 `leaves`（`✗R43`）；向上渲染自包含离线交互式网页 `LOGICAL_PLAN.html`（C4 渐进披露四视图与五类零 CDN 原生 `SVG` 图表：置顶 Why & ADR 方案对比流图、同构叠加分层拓扑+圆柱真源派生架构与状态主权染色 Diff `SVG`、核心逻辑对齐参与者泳道时序分叉图与有向转移弧+三色胶囊状态机三态 Diff `SVG`、末位跨波次工单依赖 DAG `SVG`，并在各决策图右上角提供按单元聚合的原位点批审阅开关与 Stage-A 签字 / Stage-B 反例裁决双态视图），向下单向编译物理四件套。任何时刻运行 `scripts/validate.sh osmp step <change-dir>` 纯函数推导当前唯一动作（v3 覆盖 `S0_NEED_PROBE -> S1_DIFF_PLAN_AND_SIGN -> S2_SANDBOX_EXEC -> S3_BLIND_ADVERSARY_SYNTH -> [human > 0: S4_COUNTEREXAMPLE_RULING | human == 0: 零打扰直通] -> S5_READY_TO_FOLD` 及超 `MAX_RETRY = 2` 熔断 `FUSE_HALTED`），并在头部固定返回 **`NEXT_TASK_TYPE`**、**`EXECUTOR_ROLE`**（`OMEGA` / `SUBAGENT` / `HUMAN_VIA_OMEGA`）、可选 **`RECOMMENDED_SUBAGENT`** 与 **`OMEGA_GUIDANCE`**，且在签字检查点终端输出绑定真实绝对路径的 `osmp review` 启动命令与掩码静态签字命令而绝不直吐 `--ack` 明文（防橡皮图章盲签 `✗R42`）；人类可运行 `scripts/validate.sh osmp review <change-dir>` 启动本地 `127.0.0.1` 一次性会话令牌微服务端（内存态注入令牌绝不写入磁盘静态 HTML）在网页完成全部图表单元原位点批后直调 `POST /api/sign` 一键直签（Stage-B 调 `POST /api/rule` 裁决反例），或以 `file://` 离线打开全选解锁绑定真实绝对路径的 `scripts/validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>` 双模回退命令双凭证锁定 `semantic_sha256`、`ack_digest` 与首日红锚 AST（v3 同时挂只读 `tree-base` 证 `harness/symptom_witness` 为红）；子代理完成工单运行 `scripts/validate.sh osmp done <change-dir> --order <WO>`（及 v3 `osmp synth` / v2 终态 `F` 收尾门）以 AST 实测架构精化围栏（`op=remove` 删除边清零、`strict_edges` 未声明跨模块暗边拦截、`add`/`modify` 及在盘 `keep` 端口 `symbols` 真实声明，`✗R43`）与零驻留单变更测试围栏（`✗R45`），输出 `R01–R48`（兼容 `v2` `R01–R43`）四要素诊断处方及交回 Ω 的下一步类型。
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
| `SUBAGENT_IMPLEMENTATION` | `SUBAGENT` (`implement`) | v3 `S2_SANDBOX_EXEC` / v2 `S6`：Ω 按九要素派发令并发分派 `implement`（每张 `WORK_ORDER` 一名，`⊘` 主代理亲自写叶代码；v3 只写生产代码至 `Tree_cand`、零驻留单变更测试 `✗R45`，临时验证写 `harness/wo_<id>_verify` 且严禁串联全仓慢测）；子代理经 `osmp done` 过单脚本局部快验耗时硬预算门禁（默认 `15s` / `OSMP_WO_VERIFY_MAX_SEC`，超时以 `[osmp:探针脚本失格]` 阻断）交单落 `.osmp/proven/<WO>.json`（含 `verify_elapsed_sec`）并回报五段战报 |
| `SUBAGENT_FENCE_REPAIR` / `OMEGA_RESYNC_STEP` | `SUBAGENT` / `OMEGA` | `osmp done` 拒收时：围栏违例由当前 `implement` 子代理在白名单内按 `R01–R48` 处方自修重交；未签字或非就绪单交回 Ω 重跑 `osmp step` |
| `OMEGA_FIVE_CHECKS_AND_STEP` | `OMEGA` | `osmp done` 放行后：子代理立即交回五段战报停手（`⊘` 自领下一单）；Ω 完成五查与轮间集成后重跑 `osmp step` |
| `SUBAGENT_BLIND_ADVERSARY` | `SUBAGENT` (`blind-adversary`, `diff-mutator`) | v3 `S3_BLIND_ADVERSARY_SYNTH`：Ω 隔离分派 `blind-adversary`（必须以只读 `tree-base`（`BLIND_WORKTREE_ROOT`）作为唯一工作根，另收 `plan.json` 端口/状态机契约 + 基线不变量，严禁挂载或读 `Tree_cand` 且静态拦截 `..` / `.parents` 相对路径越界 `✗R47`，产 `harness/blind_pbt` 且 `executed_cases > 0`）与 `diff-mutator`（产覆盖全部代码 Diff Hunk 的 `harness/diff_mutator`），再跑 `validate.sh osmp synth <change-dir>` 过三校准器（`CALIBRATION_FAIL:SLICER_INCOMPLETE`、`INVARIANT_DRIFT`、去注释及 Python AST 剥离 docstring 与类型注解伪变异的 `CALIBRATION_FAIL:MUTATOR_FAKE` + `tree-scratch` 击杀〔`touches` 命中优先 + 耗时升序短路路由，`OSMP_SYNTH_WORKERS` 多 `tree-scratch` 并发工作池，反例编号确定性并自动清理临时 worker worktree〕，`breaking: false` 稳定公开端口正常调用免报 `UNDECLARED_BLAST` `✗R46`）产 `.osmp/counterexamples.json` 并按 `escalation`（`human` | `engineering`）分流（工程项记入附录审计账，`human == 0` 零打扰跳过 `S4` 直通 `S5_READY_TO_FOLD`） |
| `HUMAN_RULING_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v3 `S4_COUNTEREXAMPLE_RULING`，仅 `escalation: "human"` 真契约越界或未声明外部行为漂移时停机）：呈交主视口零编码噪音（零文件路径/调用栈/机器状态码、零手搓折叠簇 DOM 拼接）的 Stage-B `LOGICAL_PLAN.html`——概念组件原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表（自动预填默认豁免理由与铁律目标锚点），经 `/api/rule` 或 `validate.sh osmp rule <change-dir> --rulings-json '...'` 逐条裁决并兼容 `reject`（打回 `S2`）/ `waive`（非空 `reason` `✗R48`）/ `fold_as_law`（`type_or_visibility` \| `entry_assertion` \| `topology_rule` + `law_target` `✗R48`） |
| `SUBAGENT_LAW_INTERNALIZE` | `SUBAGENT` (`implement`) | v3 `S5_READY_TO_FOLD`：Ω 派 `implement` 将已裁定的 `fold_as_law` 守卫/断言内化进 `Tree_cand` 生产入口并完成双树复验 |
| `HUMAN_FOLD_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v3 `S5_READY_TO_FOLD`）：人类确认执行 `validate.sh osmp fold <change-dir>`，基于 `synth` 快照的新增非注释 Diff 行核验代码铁律并强制复跑全部 `wo_*_verify`，折叠写入常数体积 $O(\|M\|)$ `openspec/topology.json`（及可选 `entry-seeds.json`/`specs/`，保护顶层 `openspec/specs/orchestration/spec.md` 不被子变更覆盖），输出 `FOLD_RECEIPT` 并物理焚毁 `tree-base`、`tree-scratch`、`Sandbox_ephemeral` 与 `openspec/changes/<change>/` |
| `SUBAGENT_READONLY_AUDIT` | `SUBAGENT` (`readonly-auditor`) | v2 兼容：Ω 分派全新独立只读审计子代理（`≠实施者 ∧ ≠Ω`，无历史上下文 `✗R35/R39`）按冻结包络隔离实测（若上轮 `frontier` 未修须先派 `implement` 修复），Ω 原文落盘报告后重跑 `osmp step` |
| `OMEGA_GATE_TRIAGE` / `FUSE_HALTED` | `OMEGA` / `HUMAN_VIA_OMEGA` | `OMEGA_GATE_TRIAGE` 按归因三分处置 `F` 门禁失败；任意阶段连续失败超 `MAX_RETRY = 2` 触发 `FUSE_HALTED` 熔断停机，由 Ω 汇总实证上报人类定夺 |
| `HUMAN_ARCHIVE_CHECKPOINT` | `HUMAN_VIA_OMEGA` | `◉` 法定停点（v2 `F4`）：Ω 完成运行层亲验后呈交 DoD 与终审凭据待人类明示，获准后转正主 spec 并执行 `F4 openspec archive` |

```
scripts/validate.sh osmp step <change-dir>           # 无状态单按钮步进喂食器：驱动 v3 六态(S0–S5+FUSE_HALTED)与 v2 兼容态 / 刷新零截断多模态 LOGICAL_PLAN.html / 按文件分叶与单波并发度约束并发吐单(✗R44)
scripts/validate.sh osmp probe <change-dir>          # v3 S0：执行仓外 Sandbox_ephemeral/harness/probe_slice & probe_trace（可选消费 openspec/entry-seeds.json）生成 .osmp/probe.json
scripts/validate.sh osmp review <change-dir> [--no-browser] [--once] # 以 archify 一等硬依赖（tt-a1i/archify v3.4+ 或 OSMP_ARCHIFY_BIN）基于 CanonicalReviewProjection 渲染 Explainer 结论先行 + 1-Hop 变更超集 + Architecture Delta 一页式证据控制台与内容寻址 localStorage；启动本地 127.0.0.1 一次性会话令牌审阅微服务端（内存注入令牌不落盘），全程校验 6-Hash truth_envelope CAS（真源变化返 409 VIEW_STALE / [osmp:视图真源过期]）：Stage-A 五类 SVG 图上原位点批后 POST /api/sign 一键直签（✗R42）；POST /api/feedback 写入无状态 .osmp/feedback.json 驱动 OMEGA_PLAN_REPAIR；Stage-B POST /api/rule 裁决反例（✗R48）
scripts/validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex> # file:// 离线双模回退：在 LOGICAL_PLAN.html 完成全部图表单元原位点批解锁绑定真实绝对路径命令与 --ack 后双凭证锁定 semantic_sha256、ack_digest 与首日症状锚 AST（v3 挂只读 tree-base 证 symptom_witness 红，✗R42）
scripts/validate.sh osmp feedback <change-dir> --feedback-json '<json>' # 校验 6-Hash truth_envelope CAS（过期拒 VIEW_STALE）并原子落盘或清除无状态 .osmp/feedback.json；未决批注阻断 osmp sign（[osmp:存在未决批注]）并由 osmp step 路由 OMEGA_PLAN_REPAIR（FEEDBACK_PENDING）
scripts/validate.sh osmp done <change-dir> --order <WO>   # 子代理交单围栏：写面越界（同轮就绪兄弟单写面放行） / 禁止依赖边与 AST 架构精化（删除边清零·strict_edges 暗边·端口 symbols ✗R43） / v3 零驻留单变更测试文件(✗R45)·单脚本局部快验耗时硬预算门禁（默认 15s / OSMP_WO_VERIFY_MAX_SEC，超时阻断 [osmp:探针脚本失格]，禁串全仓慢测）与 .osmp/proven/<WO>.json 落账（记录 verify_elapsed_sec） / 症状锚防篡改 / 约束注释见证 / 运行器真实事件
scripts/validate.sh osmp synth <change-dir>          # v3 S3：运行三大语言无关校准器（CALIBRATION_FAIL:SLICER_INCOMPLETE / 双树 probe_trace INVARIANT_DRIFT & blind_pbt / 去注释及 Python AST 剥离 docstring 与类型注解伪变异的 SHA256 CALIBRATION_FAIL:MUTATOR_FAKE 与 tree-scratch 变异击杀〔touches 命中优先 + 耗时升序短路路由、OSMP_SYNTH_WORKERS 多 tree-scratch 并发工作池、反例编号确定性并自动清理临时 worker worktree〕；breaking: false 稳定公开端口正常调用免报 UNDECLARED_BLAST ✗R46）输出 .osmp/counterexamples.json 并按 escalation（human|engineering）程序化分流（SURVIVING_MUTANT/ORPHAN_SYMBOL 等工程项入附录审计账，human == 0 零打扰跳过 S4 直通 S5_READY_TO_FOLD）
scripts/validate.sh osmp rule <change-dir> --rulings-json '...' # v3 S4（仅 escalation: "human" 停机，Stage-B 投影原生 .guided 影响引导图 + 满宽 comparison 纯中文一键三选一拍板表并自动预填默认豁免理由与铁律目标锚点）：提交反例裁决（硬校准不可豁免；保留 reject[透传原位批注 notes[]]/waive[非空 reason]/fold_as_law[type_or_visibility|entry_assertion|topology_rule + law_target] 底层协议兼容 ✗R48）
scripts/validate.sh osmp fold <change-dir>           # v3 S5：基于 synth 快照的新增非注释 Diff 行核验 fold_as_law 代码铁律并强制复跑全部 wo_*_verify（含双树复验），折叠常数体积 O(|M|) openspec/topology.json（及可选 entry-seeds.json/specs/，保护顶层 openspec/specs/orchestration/spec.md 不被子变更覆盖），打印 FOLD_RECEIPT 并物理焚毁 tree-base、tree-scratch、Sandbox_ephemeral 与 openspec/changes/<change>/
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

## 五 R 守卫索引

✗R# 语义名与全案实证（`R01–R48`，含兼容锚 `R01–R43`）→ [references/anti-patterns/README.md](references/anti-patterns/README.md) 守卫索引表（R#→状态机挂点）与各 R 文件；追加性 ⚙r-ids。
v3 新增守卫速览：`✗R44` 分叶过粗与早合批并发塌缩（强制按文件分叶、`leaf.depends_on`、仅按单波并发度合批）｜`✗R45` 候选树驻留一次性测试（`Tree_cand` 零驻留单变更测试，临时验证落仓外 `Sandbox_ephemeral/harness/`）｜`✗R46` 假探针漏扫与空跑失格（`CALIBRATION_FAIL:SLICER_INCOMPLETE`、`executed_cases > 0`、`symptom_witness` 基线红证、去注释及 Python AST 剥离 docstring 与类型注解伪变异的 SHA256 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 变异击杀，`breaking: false` 稳定公开端口正常调用免报 `UNDECLARED_BLAST`）｜`✗R47` 盲对抗视野泄露与基线树污染（`blind-adversary` 严禁挂载或读取 `Tree_cand`，且保持 `tree-base` 只读）｜`✗R48` 豁免失据与铁律未内化折叠（硬校准不可豁免、`waive` 必有非空 `reason`、`fold_as_law` 必带定律类型与 `law_target` 且内化双树复验后方可执行 `osmp fold`）。

## 六 读取地图+旧锚映射

S5→[review-checklist.md](review-checklist.md)｜S6/M'/M''→[apply-orchestration.md](apply-orchestration.md)｜复盘/回写/R 实证→[references/anti-patterns/README.md](references/anti-patterns/README.md)
旧锚：六阶段↦t1–t7｜六条最易忘↦转移表卫列｜「收尾 F 任务」↦t7
