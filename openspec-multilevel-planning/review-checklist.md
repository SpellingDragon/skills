# S5 自审 ≔ ⚙review 先行 ; 人审表（符号见 [SKILL.md §〇](SKILL.md)）

⚙：`scripts/validate.sh review <top-dir>`、`scripts/validate.sh witness <top-dir>`、`scripts/validate.sh comments <top-dir>` exit 0（`v3` `schema_version: 3` 与 `v2` `plan.json` 变更先过 `validate.sh osmp compile <top-dir>` 静态拦截 `v1` 废弃字段 `dataflow`/`allow_edges`、无承载叶的非 `keep` 架构/状态主权/双核心逻辑增量〔`✗R43`〕、v3 目录前缀 `touches` / 无 `atomic_reason` 单叶塞入多文件 / 粗粒度整域 `domain.depends_on` 栅栏〔`✗R44`〕、孤儿叶/测试消费者锚/症状锚含 mock/依赖成环，并按 C4 渐进披露与现代 H5 规范〔遵循 `GoogleChrome/modern-web-guidance`〕渲染**零截断**离线自包含 Stage-A/Stage-B `LOGICAL_PLAN.html`——严禁任何端口签名、状态、触碰文件列表或源码 Diff 省略截断，100% 写入 DOM，包含五类零 CDN 原生 `SVG` 图表〔ADR 方案对比流图、同构叠加分层拓扑+圆柱真源派生架构与状态主权 Diff `SVG`、核心逻辑对齐参与者泳道时序分叉图与有向转移弧+三色胶囊状态机异常三态 Diff `SVG`、跨波次排期工单依赖 DAG `SVG`，各决策图右上角配按单元聚合的原位点批审阅开关〕并通过**多模态三通道**提升时维信息熵：①时间/动画帧通道〔View Transitions API `$S_t \leftrightarrow \Delta \leftrightarrow S_{t+1}$` 拓扑平滑形变 + Web Animations API 时序/状态机/反例分叉时间轴脉冲步进播放器〕②空间拓扑通道〔`scroll-axis-lock: none` 二维无锁平移画布 + `Macro/Meso/Micro` 三级语义缩放 + 原生 `[popover]` 锚点探照灯暴露边界主权与 `probe.json` 隐式暗耦合边〕③全量代码 Diff 与 `Cmd+F` 穿透检索通道〔原生 `<details name>` 互斥手风琴 + `hidden="until-found"` / `beforematch` 自动展开 + 全量真实 `git diff` 检视，压降首屏散文阅读负担〕；结构面零人工，⊘ 以目测替代；⚙ 已拦项不入下表，表=纯语义人审）；∀产品域另跑 `scripts/validate.sh closure <domain-dir>` exit 0。
□ 修复纪律 ≔ 发现→即修（文档级<5min）→ ⚙复跑 → 交付列「已修（A 结构∨B 粒度）+残余不修项附理由」→ 补项标源（【P1 回写】）→ R 回写先 ⚙r-ids（接续 max，⊘ 重排）
□ 断言面扫描 ≔ 收集约束注释+结构清单，逐项过反事实/溯源/对齐；⊘ 穷举错误类别。

## 一 覆盖性 c1–c18（防执行期返工，P1/P2 与 v3 实证所生）

□c1 目标-任务 ≔ ∀目标关键词（proposal What/上级验收项/用户口头要求）→ ∃承载叶 ∨ 显式裁剪记录；无承载→补叶∨改措辞 ⊘ 留白；「X 重写」须有「X 接入生产代码」叶 ≢ 「X 写完+对拍」（平行实现假绿）✗R10
□c2 消费者枚举 ≔ ∀产出物×{推理，训练，评测，部署/服务}；训练消费→追问反向；数据类→必含 train/test 隔离断言场景（训测同集=假分风险）✗R11
□c3 档位覆盖 ≔ ∀配置声明档位 → 实跑叶；存在+diff 白名单 ≢ 实跑；正式档 = 真跑一段+吞吐/显存入 run+README 命令指引 ✗R12
□c4 性能主张 ≔ ∀「加速/更快/低延迟」主张 → 吞吐对比叶 ∧ 数据落 run；无基准→删措辞∨补任务；双树不可编译→同树对照（R25）✗R13
□c5 真实路径 ≔ 凡 mock/monkeypatch/离线兜底覆盖面 → ∃【真实路径验证】叶 ∧ 标「mock 不算完成」✗R14
□c6 业界对标 ≔ 关键选型（架构/训练法/长文/多模态）→ WebSearch 当期实查（非仅参考仓）；每项列「先进工作→要点→采纳/不采纳」（正反例皆收，入 design）；相悖→理由（成本/范围/目标）∨改选型
□c7 能力重叠 ≔ 新增 capability 前 → grep 主 specs 同义词族（名+同义）；命中同域 → 三选一显式裁决{扩展 MODIFIED delta, 不重合理由入 design, 放弃} ⊘ 未检索即立 ADDED；既有真实形态以 spec+代码双核为准 ⊘ 凭记忆断言
□c8 零容忍门归属 ≔ ∀域派发令 ∋ 自清白名单条款+门命令+自面清零判据；共享/全局面 finding→Ω；Ω 终跑门 = 唯一终态判据（agent 各自绿 ≢ 整体绿）；迁 prose 入注释槽前先读门词法规则
□c9 多阶段账目 ≔ 前段产物 = 后段假设输入 ≢ 结论真源；历史文件不可变 ∧ 推翻记后段汇总（双证据均留）；各阶段 F 分号（F1–F4/F5–F8）互不覆盖；后段逐条列「已废判据」⊘ 沿用被推翻判据
□c10 verify 可判定 ✗R29 ≔ α⁺（测试名 ≡ `-run`/`-t`/`-k` 正则逐字符，改名=零匹配空转而 exit 0；非空转⊢用例数>0）∧ α⁻（具名错误路径，入任务行验证面=勾选硬门）∧ αᶜ（生产入口调用⊢；组件绿 ≢ 消费者成立 ∧ 测试手工补接线 ≢ 生产消费者）∧ 三锚随任务行冻结；机器可拦项→⚙；语义偏差交评审
□c11 条件强度 ≔ ∀强度主张（有界/保证/恒/永不/封顶…）→ ①canonical 家唯一（他处只引用不复述）∧ ②条件句（成立条件＋失败形态具名）∧ ③见证锚成对：正常路径绿锚＋故障路径可破可观测锚（两者共同钉死语义；单绿锚=语义只钉一半）∧ ④发现清单已审（强度词扫描 warn-only，词表可绕过⇒主约束是①②非词表）⊘ 以 ⚙绿 宣称语义正确；条件充分性（故障注入是否覆盖真实失效模式）不可机器判定→本表与 M'' 唯一判据
□c12 生产闭环 ≔ ∀产品叶（Go/Python/Rust 生产源码；纯 CI/文档/纯测试叶不强制）→ `acceptance/closure.tsv` 一条{leaf_id，非测试生产 entry_file，去注释后真实声明的 entry_symbol，E2E/失败 Test，post_disk/post_memory/post_retry，recovery（Test 或生产符号），derived} ∧ E2E 函数体引用入口 ∧ **小写内部 func/method 去掉声明后仍有生产代码引用**（⊘ 仅测试直调；导出公共入口可无仓内生产调用）∧ 先做最小端到端垂直切片（真实 OpenTier/Commit/Invoke 等）红转绿，再扩失败矩阵；机判：`validate.sh closure <domain|top>`，绿只证明引用/证据项在场
□c13 生命周期 ≔ ∀产品叶过三问{谁在生产调用？失败后磁盘/内存/重试分别是什么？重开与后续写是否一致？} ∧ post_* 写失败后磁盘、内存/资源、重试/重开不变量 ∧ recovery 与后续写一致；条件充分性归 S5/M''/独立审计，机器只判非空
□c14 派生结构 ≔ `closure.derived`（可空）每项在 `acceptance/derived.tsv` 登记{structure, authority, invalidated_by, rebuilt_by, evidence_file} ∧ authority 唯一 ∧ invalidate/rebuild 入口在 evidence_file 真实声明 ∧ authority 是唯一真源，派生只可重建 ⊘ 第二真相
□c15 断言面闭合 ✗R36–R38 ≔ ∀design/spec 的 MUST/MUST NOT → ∃可复跑断言（改承诺即红）∨ 显式不可测裁决 ∧ `claims.tsv` 具备 `witness` 三分类（`test/detector/unjudged`，机判：`validate.sh witness <dir>`）∧ `acceptance/comment-scope.txt` 覆盖范围内的源码约束性注释均在 `constraint-comments.tsv` 登记 `check:` 或 `unjudged:` 见证（机判：`validate.sh comments <dir>`）∧ 关键术语有可判定定义（含反例）∧ 实现注释与 spec 无矛盾；清单未覆盖的 MUST = 缺锚（机判：`validate.sh claims <dir> s5|f`；人审只剩术语定义与不可测裁决）
□c16 独立验证与多模态主动审阅 ✗R39/R41/R42/R43 ≔ 规划启动前 `S5` / v3 `S1_DIFF_PLAN_AND_SIGN` 人类已在零截断多模态 `LOGICAL_PLAN.html`（遵循 `GoogleChrome/modern-web-guidance`：零省略截断，经时间/动画帧 View Transitions `$S_t \leftrightarrow \Delta \leftrightarrow S_{t+1}$` 与 Web Animations 时间轴步进、空间拓扑 `scroll-axis-lock: none` + `Macro/Meso/Micro` + `[popover]` 探照灯含 `probe.json` 暗耦合边、全量代码 Diff `<details name>` + `hidden="until-found"`/`beforematch` `Cmd+F` 穿透检索三通道审阅）按 C4 渐进披露五类零 CDN 原生 `SVG` 图表（ADR 方案对比流图、同构叠加分层拓扑+圆柱真源派生架构与状态主权 Diff、核心逻辑对齐参与者泳道时序分叉图与有向转移弧+三色胶囊状态机异常三态 Diff、跨波次排期工单依赖 DAG）在各图右上角完成原位点批审阅单元全选后，经 `validate.sh osmp review <change-dir>` 本地 `127.0.0.1` 一次性会话令牌微服务端网页一键直签（`/api/sign`），或 `file://` 离线打开全选解锁绑定真实绝对路径的 `osmp sign <change-dir> --sha256 <hex> --ack <hex>` 双模回退命令与 `--ack` 双凭证锁定 `semantic_sha256` 与 `ack_digest`（防橡皮图章盲签 `✗R42`）；控制台以 `archify` 为一等硬依赖（`tt-a1i/archify v3.4+` / `OSMP_ARCHIFY_BIN`），基于 `CanonicalReviewProjection` 渲染 `Explainer` 结论先行 + 1-Hop 变更超集 + `Architecture Delta` 一页式证据控制台与内容寻址 `localStorage`，全程以 `6-Hash` `truth_envelope` CAS 拦截过期提交（`409 VIEW_STALE` / `[osmp:视图真源过期]`）；双向批注经 `POST /api/feedback` 或 `validate.sh osmp feedback <change-dir> --feedback-json '<json>'` 写入无状态 `.osmp/feedback.json`（存在未决批注拒签 `[osmp:存在未决批注]` 并驱动 `OMEGA_PLAN_REPAIR` / `FEEDBACK_PENDING`），同时核验非 `keep` 架构/逻辑增量的叶级精化映射闭合（`✗R43`） ∧ v2 触发点（**规划收口提前派发**/波次收尾/修复批次后/归档前；语义由子代理替代人）必有 round-N 报告 ∧ verifier 独立≠实施者、无历史输入 ∧ 派发令含契约源+机判命令+隔离复现+只读+审核包络 ∧ blocker 逐条挂不变量与生产入口最小反例、同根因变体合并 ∧ 包络外项入 observations ∧ 末轮 frontier 空+收敛依据+逐项证据+完成期反模式命中报告 `acceptance/anti-patterns.tsv`（覆盖 `R01–R48`，含兼容锚 `R01–R43`）SHA-256 绑定 ∧ ⚙claims 与子代理报告齐备才进 F（机判：`validate.sh verify <dir> f`；仅汇报不入档=未派发）
□c17 真机证据新鲜度 ✗R40 ≔ 设备验收前 manifest 含 source/artifact/installed 的 SHA-256 ∧ `validate.sh runtime-evidence <manifest.tsv>` exit 0 ∧ artifact=installed ∧ artifact mtime≥全部 source；持久化状态另用新路径/新身份隔离旧索引；缺一项即证据作废
□c18 v3 双树临时对抗与结构折叠闭环 ✗R45–R48 ≔ `schema_version: 3` 变更逐态过审：①`S0_NEED_PROBE`：`probe` 子代理在仓外 `Sandbox_ephemeral/harness/`（`<git-common-dir>/osmp-ephemeral/<change>/` 或 `OSMP_EPHEMERAL_ROOT`）合成 `probe_slice`/`probe_trace`（可选消费 `openspec/entry-seeds.json`），经 `validate.sh osmp probe` 产 `.osmp/probe.json` ②`S1_DIFF_PLAN_AND_SIGN`：`plan.json` 显式声明 `expected_breaks` 与 `harness/symptom_witness`，签字挂载只读 `tree-base` worktree 并证明 `symptom_witness` 在 `tree-base` 上呈红⊢ ③`S2_SANDBOX_EXEC`：`implement` 仅向 `Tree_cand` 写生产代码（零驻留单变更测试文件 `✗R45`），临时验证写 `harness/wo_<id>_verify` 经 `osmp done` 落 `.osmp/proven/<WO>.json` ④`S3_BLIND_ADVERSARY_SYNTH`：四席隔离（`probe`/`implement`/`blind-adversary`/`diff-mutator`）中 `blind-adversary` 严禁挂载或读 `Tree_cand` 源码（`✗R47`），仅凭 `tree-base` + 端口/状态机契约 + 基线不变量写 `harness/blind_pbt`（`executed_cases > 0`，收缩 `STATE_FAULT_SEQ`）；`diff-mutator` 产覆盖全代码 Diff Hunk 的 `harness/diff_mutator`；`validate.sh osmp synth` 三校准器全过（`CALIBRATION_FAIL:SLICER_INCOMPLETE`、双树 `probe_trace` `INVARIANT_DRIFT` & `blind_pbt`、去注释 SHA256 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 击杀 `✗R46`）产 `.osmp/counterexamples.json`（`UNDECLARED_BLAST`/`ORPHAN_SYMBOL`/`INVARIANT_DRIFT`/`STATE_FAULT_SEQ`/`SURVIVING_MUTANT`）⑤`S4_COUNTEREXAMPLE_RULING`：Stage-B `LOGICAL_PLAN.html` `/api/rule` 或 `osmp rule --rulings-json`，硬校准不可豁免，软反例逐条 `reject`（打回 `S2`，透传原位批注 `notes[]` 供返工单消费）/`waive`（强制非空 `reason` `✗R48`）/`fold_as_law`（`type_or_visibility` | `entry_assertion` | `topology_rule` + `law_target` `✗R48`）⑥`S5_READY_TO_FOLD`：`fold_as_law` 内化进 `Tree_cand` 生产入口并双树复验后执行 `osmp fold`，沉淀常数体积 $O(|M|)$ `openspec/topology.json`（及可选 `entry-seeds.json`/`specs/`）、输出 `FOLD_RECEIPT` 并物理焚毁 `tree-base`/`tree-scratch`/`Sandbox_ephemeral`/`openspec/changes/<change>/`（零 $O(t)$ 历史债）；连续失败超 `MAX_RETRY = 2` 触发 `FUSE_HALTED` 熔断停机
□c19 四幕高层设计与核心算法审阅台 ✗R42/R43 ≔ 规划源头支持在 `plan.json` 声明 `design_brief`（物理分离人类高层审阅层与机器围栏契约层，历史旧计划自动去噪兼容投影），经 `plan_ir` 三重静态硬门过审：`plan:高层简报失格`（字数预算与必填段校验）、`plan:核心算法披露缺失`（每项核心算法完整披露「输入前提 → 核心判据/状态分支 → 边界与正确性不变量」3~6 步三要素机理与已声明承载叶）、`plan:高层混入编码噪音`（拦截文件路径、函数参数签名、`key=value` 与 `domain#leaf` 叶号混入高层描述；放行无路径分隔符的 `Node.js` / `Next.js` 等生态技术专名）；人审核查纯正单次 Archify 原生四幕 `LOGICAL_PLAN.html`（主视口控制在 2~3.5 屏、1440×900 下 ≤ 3200px，零回漏大写状态枚举、`磁盘/内存/重试` 三态矩阵与内部规则码）按顶栏及 `J`/`K`/`Space` 焦点流同序固定为四幕：①变更背景与目标（`#answer` / `act-1-background`）→ ②高层架构全景（`act-2-architecture`，原生 `.guided` 左右并排：左侧原生步骤说明段落 `<p>` 可见 + 右侧画布默认 100% 全节点清晰全亮无常驻 `.focusing` 置灰）→ ③核心算法与关键机制（`act-3-algorithms`，原生 `.guided` 左右并排：左侧原生步骤说明段落 `<p>` 可见且多个算法面板按连续静态编号排列无伪 Tab 跳变 + 右侧画布默认 100% 全节点清晰全亮无常驻 `.focusing` 置灰）→ ④关键方案取舍与外部影响（`act-4-tradeoffs` / `#panel-tradeoffs-impact` 单张满宽原生 `comparison` 方案取舍表，零伪造 ADR 岔路图）；编码后反例按 `escalation`（`engineering` | `agent_repair` | `human`）三级程序化分流——**人类仅审规划期高层设计与最终折叠确认，绝不审阅代码级调用链或执行期反例**：未触犯架构禁边的 `UNDECLARED_BLAST`、`SURVIVING_MUTANT`、`ORPHAN_SYMBOL` 全归 `engineering` 内部自闭环归入页尾折叠附录免审直通（触犯禁边记硬阻断打回子代理修代码），`INVARIANT_DRIFT`/`STATE_FAULT_SEQ` 默认归 `agent_repair` 由子代理返工修代码清零，无阻断项时零打扰直通 `S5_READY_TO_FOLD`；仅显式 `human` 高层争议项在 Stage-B 主视口零文件路径/零调用栈/零机器状态码（严禁 `osmp-ce-cluster` 手搓 DOM 拼接重叠），投影为概念组件原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表（自动预填放行理由与规则目标锚点，免手敲代码符号）；端口函数签名、公开符号、保留模块明细、异常三态 `DISK`/`MEM`/`RETRY`、`#work-orders-dag` 波次泳道与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的唯一折叠附录 `<details id="osmp-contract-appendix">`，并统一 `[C 批注]` 入口（隐藏冗余追问按钮、恢复图节点原生点击检视、支持批注草稿单条编辑 `data-edit-note` 与删除 `data-del-note` 并按 `state.notes.length` 回退签字态）
□c20 常驻核心端到端套件与 CI 守护 ✗R45/R46 ≔ 规划审阅与收尾核对：①若仓库含 `golden/` 等核心场景目录或触及核心用户端到端路径，核对是否已在 `plan.json` / `openspec/topology.json` 声明有效 `core_suite`（常驻核心端到端套件）并接入真实 CI 工作流，拦截孤儿静态夹具 `plan:核心套件契约非法` 与断线 CI `osmp:核心套件未接CI`，且候选树测试改动严格收敛于 `core_suite.case_paths` 受控路径内 ②核对 Stage-A `LOGICAL_PLAN.html` 首幕是否以零路径编码噪音披露核心端到端守护态势、完整 `core_suite` 契约零截断收进默认折叠附录 `#osmp-contract-appendix` ③核对 `osmp synth` / `osmp fold` 核心端到端套件实跑与 `min_mutation_kill_rate` 门限生效，确保 `CORE_SUITE_REGRESSION`、低击杀率 `SURVIVING_MUTANT` 与 `osmp:核心套件回归未清` 在折叠前全部由代理闭环归零
□c21 承诺来源、关键入口、失败后置条件与产品预算边界（C4 / ADR-3） ≔ ①**承诺来源与预算契约**：核对 `core_suite.product_budgets[]` 每项显式绑定产品承诺来源（`source`）、指标（`metric`）、单位（`unit`，缺单位拒收）、比较符（`operator` ∈ `<`, `<=`, `>`, `>=`，尤其严格 `<` 上限时低于上限通过、恰好等于或超过上限均阻断；未声明预算的项目不凭空推断具体上限）、有限数值阈值（`threshold`）、直接测量命令（`measurement_command`）、构建产物路径（`artifact_path`）与 CI 清单（`ci_manifest`），以及签后放宽预算或策略导致 `semantic_hash` 变化须重新签字 ②**关键入口、适用场景与失败后置条件**：核对 `critical_ports`（关键端口幸存变异独立阻断）、`applicable_scenarios`（多入口持久状态的跨入口等价、故障重试、重开、后续写与会话隔离真实观测，拒绝正例重复冒充）及状态机 `failure_post`（`disk` / `memory` / `retry` 失败后保留变更与诊断、不覆盖既有 `openspec/topology.json`、重试丢弃失效缓存） ③**CI 直接执行证据与跨变更继承**：核对 CI 清单以非注释、无条件（无 `if`、无 `continue-on-error`、无 `|| true`、无 `echo` 假跑、无跳过构建或复用过期旧构建）步骤直接执行 `runner_command` 与 `measurement_command`；核对 `osmp synth` 与 `osmp fold` 对同一构建标识（`artifact_sha256`）复测预算，且折叠焚毁变更目录后下一变更自动从 `openspec/topology.json#core_suite` 继承已签预算、最低有效击杀率（默认 `0.8`）、关键端口与适用场景约束

## 二 现实对齐 r1–r4（优先级 > 全部工程锚）

□r1 直译锚 ✗R33 ≔ 验收矩阵第 1 行 = 用户原话直译（用户视角端到端：「此场景用户应收到几条/看到什么」）≢ 工程重述 ∧ 第一天红⊢（规划期已存在且红，⊘ 修复后补写）∧ 回滚即红⊢（完整回滚必红，修复后必绿，双证据入 F3）∧ 工程化目标只追加 ⊘ 替换症状测试 ∧ 工程全绿∧直译红→以直译为准
□r2 降格+规模 ✗R34 ≔ 立案输入=交接方案/既有规划（含用户给的）→ 降格候选修法 ∧ ∀叶溯源→一条症状原话（追不到→移出 ∨ 标「方案外扩」待用户确认）∧ 叶>20 → 先最小可证伪路径（症状直通缺陷机制的短测试红→修→绿⊢）再扩规模
□r3 放行环编排 ✗R35/R41 ≔ 独立只读审者（≠实施者∧无历史拷问上下文）+冻结审核包络+ blocker/observation 分流+等价类探针预算+末轮「包络全覆盖⊢∧frontier 空⊢∧根因关闭⊢∧观察处置⊢」已写入编排
□r4 取舍哲学 ≔ 哲学/纯度判据推导先行 ⊘ 直觉选「局部省事」再辩护 ∧ 「简单」≔ 全局复杂度（冗余/第二真相/特殊形态总账）≢ 某条读路径少几步 ∧ 不变量（必须）与实现选项分清，选项摆取舍 ⊘ 绝对化 ∧ 类比既有形态前核关键差异（唯一来源 vs 冗余）；违→顺本意重设计 ⊘ 打补丁，回写 design 标勘误

## 三 一致性

□ 依赖三方印证 ≔ ①域 proposal 头「父变更（依赖 X）」②一级编排图边+清单行括注 ③叶正文实际引用他域产物，三处互证；①缺∧③有 → 隐藏依赖，就地加叶级前置 ✗R2；引用属接口常数 → 标「开发可并行，集成需其合并」；同波孙任务级产物引用 → 按隐藏依赖处理
□ 并发准入 ≔ 依赖传递闭包不相交实测⊢（R21 探测命令：go list -deps/cargo tree/npm ls/pipdeptree）⊘ 包名/import 直觉；叶级按触碰集 T 判定（R28）；异构仓各语言闭包分别验收

## 四 A 类：结构缺陷（必改；格式面 ⚙review 已拦，此处仅语义）

□ 后置 change 启动门条件正确（前置归档 ∨ 关键域入 main；⚙orch 仅拦关键词缺位）✗R1
□ 编排图边 ≡ 真实依赖（波次=汇报分组，解锁=依赖入 main）✗R3
□ 契约三层守护 ≔ spec 条款+合并规则硬拦+收尾 F1 diff 断言

## 五 B 类：粒度与健壮性

□ 偏大叶 ≔ 「实现+对拍+组装」∨「循环+机制」二合一/三合一 → 拆 ✗R4
□ 验证可判定 ≔ exit 0 型 ∨ run-id+指标存在型；训练类 ⊘ 以 stdout 文本为凭；非空转⊢（跑过用例数>0）
□ 时间断言 ≔ CI 时长断言 → 退出码为判定，时长=参考 ✗R5
□ 基准纪律 ≔ 凡基准必预热⊢（编译/首访开销排除）∧ 冷启动 ⊘ 入决策表；双树不可编译→同树对照（R25）
□ CI 新鲜克隆等价 ≔ 门禁依赖 ⊆ git 面（本机在盘∧仓库无有 = 潜伏红灯）
□ 全局态断言 ≔ 对已导入模块/环境/进程级缓存做「不存在/为空」断言 → 改快照差集（执行期全量套件才引爆，R16）
□ 门控三态 ≔ 无门→Skip ∨ 有门缺凭据→Fatal ∨ 门开→非空转⊢（真发起调用∧零产出被拒收）；预算常量集中定义+入账（R24）

## 六 编排效率

□ 四问可执行 ≔ 次序（就绪队列下沉到叶：前置/状态/T/派发单号可填 ∧ 闭包不相交有实测⊢）∧ 授权（白名单精确到文件∧只含本单所需∧共享面归属明确∧偏离分级预授权/上报）∧ 凭据（五查落点按单+每条复跑命令+必亲验数字清单）∧ 释放（每锁必携等待表 ∧ 释放→当场补派 ready 单）
□ 派发粒度与合批铁律 ✗R28 ✗R44 ≔ ①**按文件分叶（File-level leaf granularity）**：v3 `plan_ir` 硬门控强制**一具体生产文件一叶**（禁止目录前缀 `touches`，无 `atomic_reason` 禁止单叶塞入多文件）②**按叶编排（Leaf-level dependency DAG）**：禁止粗粒度整域 `domain.depends_on` 制造全叶串行栅栏，一切前置依赖精确下沉至 `leaf.depends_on` ③**合批唯一考量点 = 单波并发度（最小单批有效变更量）**：彻底废除按域、按目录簇、按 spec 场景的过早合批；除物理同文件写面互斥外，只要单叶体量达标（`weight >= min_batch_weight`）或单波独立叶可撑起充分并发（`>= 3`），严格 **1 叶 = 1 并发工单零合批**；仅在碎叶变更内容过少（`weight < min_batch_weight`）或单波总叶数 `< 3` 且均为微小改动时，才按均衡装箱合并碎叶，保住单波最大并发度同时避免单次派发内容过少；跨域合批 → 两域白名单∧T 均不相交⊢
□ 三档编排表述各守边界 ⊘ 互抄（specs/orchestration≡契约｜design≡静态决策｜ORCHESTRATION≡驱动+台账）
□ 关键路径红标 ≡ 粗估最长链 ∧ 探针（最大未知数）在首波首叶+失败有回退 ⊘ 阻主线 ∧ 参照系/慢资源缓存与开发解耦∧前置 ∧ 图无环 ∧ A→B∧A→C→B ⇒ A→B 可虚线

## 七 验收闭环

□ 三锚齐（c10）✗R29 ∧ ∀ spec 场景 → 可映射测试∨命令 ∧ 变更级 DoD = 可勾选清单∧每条有判定方式 ∧ 负结果条款（消融零增益/发散也如实入库，run 不删∧notes 有结论行）∧ v2 路径：R35 已执行（末轮空⊢，放行证据取提交树）∧ 归档前置序：契约断言→门禁→DoD→archive（DoD 未过 ⊘ 归档）∧ v3 路径：`S4` 编码后反例按 `escalation`（`human` | `engineering`）程序化分流（工程覆盖/孤儿符号等工程项内部自闭环归入页尾折叠附录，`human=0` 时零打扰直通 `S5_READY_TO_FOLD`；真越界人类决策项经 Stage-B 原生 `.guided` 影响引导图与纯中文一键三选一拍板表清零裁决，硬校准不可豁免，`waive`/`fold_as_law` 合规 `✗R48`）→ `S5` `fold_as_law` 内化进 `Tree_cand` 生产入口并双树复验 → `validate.sh osmp fold` 对同一构建标识（`artifact_sha256`）复测产品预算并核 CI 直接执行证据、写常数体积 $O(|M|)$ `openspec/topology.json`（持久化 `core_suite` 的已签预算、最低有效击杀率默认 `0.8`、关键端口与适用场景供下一变更继承，及可选 `entry-seeds.json`/`specs/`）、输出 `FOLD_RECEIPT` 并物理焚毁 `tree-base`/`tree-scratch`/`Sandbox_ephemeral`/`openspec/changes/<change>/`（零 $O(t)$ 历史验证债；覆盖 `R01–R48`，含 `R01–R43` 兼容锚点）
□ 归档与版本库卫生 ≔ 编译态 `LOGICAL_PLAN.html` 与 `.osmp/archify/*.html` 由 `.gitignore` 忽略、严禁随归档提交入 Git（零编译态 HTML 入库）∧ 顶层 `openspec/specs/orchestration/spec.md` 保持与单次变更名解耦的通用长期契约

## 旧锚映射

5.1→c1｜5.2→c2｜5.3→c3｜5.4→c4｜5.5→c5｜5.6→c6｜5.9→c7｜5.7→c8｜5.8→c9｜5.10→c10｜5.11→r1｜5.12→r2｜5.13→r3｜5.14→r4｜§二→三｜§三→四｜§四→五｜§五→六｜§六→七｜§七→头部修复纪律
