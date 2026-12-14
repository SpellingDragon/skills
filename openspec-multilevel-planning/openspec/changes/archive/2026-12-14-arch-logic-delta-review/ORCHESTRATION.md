# ORCHESTRATION: arch-logic-delta-review

## 一、结论

彻底消除规划产物将系统架构退化为无增量静态图、将核心逻辑退化为两列自由散文、将人类签字退化为单一哈希盲签、将交单围栏局限在禁止边的四大缺陷，按软件工程与计算机科学标准落地全维架构/状态主权/双核心逻辑增量表示、同构叠加与对齐分叉 Diff 可视化、Parnas 主动设计审阅 --ack 硬门与 AST 精化映射围栏，并彻底废弃 v1 旧字段。；全流程经签字快照锁与无状态喂食器驱动：W1(01-plan-ir#01.1, 02-compile-and-view#02.1, 02-compile-and-view#02.2, 03-sign-and-refinement-fence#03.1)；W2(04-wiring-and-bootstrap#04.1)。

## 二、编排四问

- **次序**：W1(01-plan-ir#01.1, 02-compile-and-view#02.1, 02-compile-and-view#02.2, 03-sign-and-refinement-fence#03.1)；W2(04-wiring-and-bootstrap#04.1)，按前置满足与 `touches` 连通分量合单并发派发。
- **授权**：每单严格限制于叶 `touches` 白名单，禁止触犯 `forbidden_edges`。
- **凭据**：一律经 `osmp done` / `leaf done` 凭运行器事件写入 `acceptance/ledger.tsv`。
- **释放**：任一工单落账后运行 `osmp step` 纯函数重算就绪集当场续派。

## 三、明细

详见 [design.md](design.md)（D1–D5）与 `LOGICAL_PLAN.html` 四视图。

## 四、台账

- 编译初始化：从唯一计划真源 `arch-logic-delta-review` 单向生成物理 OpenSpec 产物。
- W1 合单实施（`WO-01-plan-ir_01_1-02-compile-and-view_02_1-02-compile-and-view_02_2-03-sign-and-refinement-fence_03_1`）：完成 `01.1`/`02.1`/`02.2`/`03.1` 纯 `v2` Plan IR、单向编译、C4 渐进披露四视图与 `--ack` 签字/AST 精化围栏实现，并将本变更 `plan.json` 升级至纯 `v2`（语义哈希 `a9ff2aa0a123180fe99dd51fd130701ed169442d9699943b232ffa3a72be7f23`；因启用主动审阅 `--ack` 双凭证签字锁，待人类重签后执行 `osmp done` 统一落账）。
- W1 波次收尾独立只读审计（`✗R30`，审者 `a2ccc4c13a763abfa`）：独立核验 `W1` 四叶核心实现、正负锚与 `checkcov` 均达标，检出 2 项补差偏差：① `tests/test_logical_view.py:37` 与 `tests/test_osmp_stepper.py:162` 含未登记规范词注释；② `references/anti-patterns/relations.md:84` 边节点 ID `R02` 与声明 `R2` 失配。
- W1-R30-REPAIR 审后补差与 Ω 五查闭环（实施 `a3617242ced18737e`）：白名单内定点消除上述 2 处测试规范词注释并修正 `relations.md:84` 为 `R2 --> R43`；Ω 独立复跑 77 项单测与 `D1–D4` 直译锚（`exit 0`）、`checkcov` 变异覆盖元门（`exit 0`）、`review`/`witness`/`comments`/`r-ids`/`antipattern coverage` 及五重围栏预检全部 `exit 0`；现停于 `◉` 纯 `v2` `LOGICAL_PLAN.html`（23 项审阅焦点）`--ack` 重签法定停点。
- 纯 `v2` 双凭证重签与 W1/W2 工单落账：确认 `LOGICAL_PLAN.html` 23 项审阅焦点后锁定 `.osmp/plan.lock.json`（`semantic_sha256=a9ff2aa0a123...`，`ack_digest=e7abad153085...`），`W1` 四叶与 `W2`（`WO-04-wiring-and-bootstrap_04_1`）先后通过 `osmp done` 五重围栏落账。
- W2 波次收尾独立只读审计（`✗R30`，审者 `ae3f2d2c7da280250`）：独立核验 `[C26]`/`[C36]`、纯 `v2` 自举与五条直译症状锚全绿，检出 1 项 `blocker`（`SKILL.md:64,85` 将 `state_machines` 异常后置三态 JSON 字段名误写为 `post_disk`/`post_memory`/`post_retry`，与 `plan_ir.py` 真实字段 `failure_post` 下的 `disk`/`memory`/`retry` 失配）及 3 项细微不一致（`apply-orchestration.md:21` 夸大 `DRIFTED` 报 `R42`；`SKILL.md:67,90` 与 `review-checklist.md:24` 的 `osmp sign` 漏写 `<change-dir>`；`SKILL.md:68,85` 端口 `symbols` 核验范围漏提在盘 `keep` 端口）→ Ω 裁定补差重开 `04.1` 派发 `W2-R30-REPAIR`。
- W2-R30-REPAIR 审后补差、Ω 五查与 F 前置门禁闭环（实施 `aa8f802c1daae3cd1`）：白名单内按先红后绿修正 `SKILL.md:64,67,68,85,90`、`apply-orchestration.md:21`、`review-checklist.md:24` 并补强 `tests/test_docs_wiring.py:85,108,174,180` 正负锚断言，经 `osmp done` 五重围栏落账（5/5 全叶清零）；Ω 独立复跑全仓 381 项单测、`checkcov`、`selftest`、`review`/`witness`/`comments`/`closure`/`antipattern coverage`/`r-ids` 全部 `exit 0`；红日志来源声明：`acceptance/red/arch-delta-day1.log` 为实现前首日捕获，`acceptance/red/C37.log`–`C41.log` 为隔离沙箱应用 `acceptance/mutations/C37.diff`–`C41.diff` 后的运行器真实失败捕获，直译锚转绿日志存入 `acceptance/green/arch-delta-final.log`，`claims f`（5/5 变异全击杀）`exit 0`；现运行 `osmp step` 冻结 `acceptance/anti-patterns.tsv` 与 `acceptance/verification/envelope-2.md` 进入 `M''` `round-2` 独立只读终审。
- F 收尾与 M'' round-2 独立终审放行（审者 `ab7345dd92d487761`）：逐字落盘 `acceptance/verification/round-2.md`（绑定 `envelope-2.md` `sha256=6c8e25770b3a...` 与 `acceptance/anti-patterns.tsv` `sha256=0b784ffc45c3...`），7 条探针实测核验不变量 `a–d` 与代码审查均通过（`Critical=0`，`Major=0`，`frontier=空`，`verdict=放行`）；Ω 逐条复核并处置 3 项范围外 Minor 观察项：① `references/anti-patterns/README.md:6-31` 头部历史列数/阈值概述不影响 `registry.tsv` 六列真源与末尾 R42/R43 全表，登记后续文档维护；② `scripts/logical_view.py:265` SVG `onclick` 模块 ID 源自本地受控 `plan.json` 标识符无不可信输入面，登记后续改读 `dataset.module`；③ `scripts/osmp.py:586-607` 自定义非根 `PYTHONPATH` 跨包短名导入可由模块 `path_prefix` 对齐导入根，本仓与标准布局零漏检，登记后续扩展；经 `osmp compile` 同步台账并连续两次运行 `osmp step` 逐字节幂等收敛至 `STATE: F_READY_TO_ARCHIVE`（自动勾选 `tasks.md` `F1–F3`），停于 `◉ F4`（`HUMAN_ARCHIVE_CHECKPOINT`）待用户明示归档。
- F4 归档（2026-12-14）：用户明示批准执行 `F4` 并推送；同步面——主 `gates` spec 原字节追加 `[C37]`–`[C41]` 五条场景，主 `orchestration` spec 按本变更转正；刷新四域 `leaf guard` 当前树凭据，编译勾选 `tasks.md` `F1–F4` 并刷新编译清单与 `LOGICAL_PLAN.html`，经 `openspec archive` 归档为 `run-id = 2026-12-14-arch-logic-delta-review`，同步 `.qoder/skills` 安装副本并提交推送 `main`。
