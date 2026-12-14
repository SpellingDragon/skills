# ORCHESTRATION: diagram-review-and-direct-sign

## 一、结论

彻底消除 LOGICAL_PLAN.html 中提示命令硬编码相对路径导致任意目录不可直跑、缺少网页一键生效通道，以及人类审阅批准项退化为 20+ 条机器序列化 key=val 文字墙且核心逻辑/状态主权/ADR/工单依赖有表无图的痛点，按 A2 + B2 落地全原生零 CDN 五类 SVG 图表化表达、按决策单元聚合的图上原位点批，以及 127.0.0.1 本地一键直签微服务端与任意目录直跑绝对路径命令双模降级，同时保持 R42 主动审阅确认保证零退化。；全流程经签字快照锁与无状态喂食器驱动：W1(01-review-units-ir#01.1)；W2(02-svg-diagram-view#02.1, 03-direct-sign-server#03.1)；W3(04-docs-and-bootstrap#04.1)。

## 二、编排四问

- **次序**：W1(01-review-units-ir#01.1)；W2(02-svg-diagram-view#02.1, 03-direct-sign-server#03.1)；W3(04-docs-and-bootstrap#04.1)，按前置满足与 `touches` 连通分量合单并发派发。
- **授权**：每单严格限制于叶 `touches` 白名单，禁止触犯 `forbidden_edges`。
- **凭据**：一律经 `osmp done` / `leaf done` 凭运行器事件写入 `acceptance/ledger.tsv`。
- **释放**：任一工单落账后运行 `osmp step` 纯函数重算就绪集当场续派。

## 三、明细

详见 [design.md](design.md)（D1–D5）与 `LOGICAL_PLAN.html` 四视图。

## 四、台账

- 编译初始化：从唯一计划真源 `diagram-review-and-direct-sign` 单向生成物理 OpenSpec 产物。
- W1 回收与 Ω 五查集成（实施 `a53bfe87edec93d6d`，工单 `WO-01-review-units-ir_01_1`）：先红后绿采集 `acceptance/red/C42.log`，完成 `scripts/plan_ir.py` 与 `tests/test_plan_ir.py` 人话审阅焦点与 `derive_review_units` 四类图表决策单元聚合导出（双射划分、`review_ack_digest` 保持 `ecb0d4c5394e...` 零漂移且 100% 覆盖非 `keep` 增量），经 `osmp done` 五重围栏落账（`01-review-units-ir` 域清零，进度 1/4）；Ω 独立复核写面白名单并复跑 62 项关联单测（含首日红锚 `test_d1` 转绿）、`leaf guard`、`comments`、`closure`、`checkcov` 全部 `exit 0`。
- W1 波次收尾独立只读审计（`✗R30`，审者 `a380ad8f00e8b8585`）：五面核查（白名单与禁边 AST、正式入口渲染与 57 项细粒度变异 `ack_digest` 敏感度、正负三锚与 `test_d1` 非空转真断言、台账勾选一致性、目标-任务覆盖对照）全部通过，零偏差，偏差分级结论为「达标勾选」，放行进入 `W2`（并发派发 `WO-02-svg-diagram-view_02_1` ∥ `WO-03-direct-sign-server_03_1`；跨波情报提示：`plan.json:554,678` 历史症状叙述含字面 `owner=`，`02.1` 渲染 HTML 时须消除机器键值串直出以通过 `test_d4` 禁词断言）。
- W2 回收与 Ω 五查集成（实施 `a2606d1ae6f54b10d` `WO-02-svg-diagram-view_02_1` ∥ `a19699d5fbdddb080` `WO-03-direct-sign-server_03_1`）：先红后绿采集 `acceptance/red/C43.log` 与 `acceptance/red/C44.log`，完成 `scripts/logical_view.py` 五类零 CDN 原生 SVG 图表、右上角原位批准开关、浮动进度导航与双模前端签字交互，以及 `scripts/osmp.py` `127.0.0.1` 一次性会话令牌 `osmp review` 微服务端、绝对路径步进指引与 `osmp:审阅会话令牌非法`（`R42`）三表闭合登记，两单均经 `osmp done` 五重围栏落账（`02-svg-diagram-view` 与 `03-direct-sign-server` 域清零，进度 3/4）；Ω 独立核对写面白名单零越界，复跑 69 项关联单测（含 `test_d1`/`test_d2`/`test_d3` 跨域端到端直译锚转绿）、`leaf status`、`sub`、`closure`、`comments`、`antipattern coverage`、`checkcov` 全部 `exit 0`。
- W2 波次收尾独立只读审计（`✗R30`，审者 `aa16a91901e0850aa`）：五面核查（白名单与 8 条禁边及公开符号 AST 精化、无关含空格目录 `osmp step` 掩码与 `127.0.0.1` `osmp review --once` 一键直签端到端链路及五类原生 SVG 原位点批渲染、正负锚复跑与 `OSMP_DEGRADE` 双规则变异击杀、台账勾选与 `C43.log`/`C44.log` 先红后绿双证据、契约与直译锚 `test_d1`–`test_d3` 覆盖对照）全部通过，零偏差，偏差分级结论为「达标勾选」，放行进入 `W3`（派发 `WO-04-docs-and-bootstrap_04_1`；跨波情报提示：保留 `scripts/validate.sh` 既有 `C41` 用法子串兼容并补入 `osmp review`、`SKILL.md` 补齐 `osmp review`/`SVG`/`原位` 且四文件不破坏 `C26`/`C36`/`C41` 必检词条、`tests/test_docs_wiring.py` 避免新增含规范词的 `#` 单行注释以防触发 `✗R37`，改动 `validate.sh` 后必跑 `selftest`）。
- W3 回收与 Ω 五查全量集成（工单 `WO-04-docs-and-bootstrap_04_1`）：先红后绿采集 `acceptance/red/C45.log` 与 `acceptance/mutations/C45.diff`，完成 `SKILL.md`、`apply-orchestration.md`、`review-checklist.md`、`scripts/validate.sh` 文档与引导接线及 `tests/test_docs_wiring.py` 正负锚扩充，经 `osmp done` 五重围栏落账（`04-docs-and-bootstrap` 域清零，全部 4/4 叶清零）；Ω 独立核对白名单零越界，复跑四条端到端直译症状锚 `tests.test_diagram_review_direct` 全绿、全仓 391 项单测 `OK`（`Ran 391 tests in 88.274s`）、`selftest`、`review`、`witness`、`comments`、`closure`、`antipattern coverage`、`checkcov` 全部 `exit 0`，并补齐 `acceptance/mutations/C42.diff`–`C44.diff` 准备 `W3` `R30` 与 `M''` 收尾独立只读审计。
- W3 波次收尾独立只读审计（`✗R30`，审者 `aa8815151ecf05def`）：五面核查（白名单与 `allowed_roots` 零越界及首日红锚 AST/8 条禁边零违例、四件套 `osmp review`/双模绝对路径/五类 SVG 原位点批一致性与 `C26`/`C36`/`C41` 兼容及本变更五图 `LOGICAL_PLAN.html` 逐字节幂等零禁词、正负锚与四条直译症状锚无 mock 实跑及 `selftest`/`checkcov`/`antipattern coverage`/`claims f` 全四项变异击杀还原无残留、台账勾选与红日志双证据一致性、契约 `[C45]` 全覆盖对照）全部通过，零阻塞偏差，偏差分级结论为「达标勾选」，放行进入 `M''` 收尾独立终审（`round-2`）。
- M'' 终态独立只读终审与 F1–F3 收尾收敛（`✗R35/R39/R41`，审者 `adc76e635b4fc5f0e`，报告 `acceptance/verification/round-2.md`）：绑定冻结包络 `envelope-2.md`（`sha256=4fdd9b5ec11ae7c7d8062c518918efa3e9b504311e7c4fa9bdb79b06ef7a5996`）与完成期反模式报告 `anti-patterns.tsv`（`sha256=14fb5b0468a91cc5a40a4efbf6854a970f9aa3c717ad9f5d9032691d12b879b6`），7 组只读探针逐项实测不变量 `a`–`d`（首日直译锚 4/4 先红后绿零 mock 且 AST 锁匹配、`[C42]`–`[C45]` 全绿与四项变异击杀及全仓 391 项单测/59 项 `selftest`/187 条 `checkcov`/43 项 `antipattern coverage` 通过、8 条禁边与端口符号 AST 精化零违例及注释见证全登记、含空格无关工作目录直跑五类原生 SVG 原位点批与 `127.0.0.1` `osmp review --once` 一键直签回答必答一问为「不会」），`frontier: 空`、`verdict: 放行`，`validate.sh verify ... f` 38 项 PASS；Ω 完成运行层端到端亲验后经 `osmp step` 自动收敛勾选 `F1`–`F3`，停于 `◉ F4`（`STATE: F_READY_TO_ARCHIVE`）待用户明示确认归档。
- F4 归档（2026-12-14）：用户明示批准执行 `F4`；同步面——主 `gates` spec 原字节追加 `[C42]`–`[C45]` 四条场景，主 `orchestration` spec 按本变更转正；刷新四域 `leaf guard` 当前树凭据，编译勾选 `tasks.md` `F1–F4` 并刷新编译清单与 `LOGICAL_PLAN.html`，复验归档前全套收尾门禁绿灯后经 `openspec archive diagram-review-and-direct-sign --yes --skip-specs --no-validate` 归档为 `run-id = 2026-12-14-diagram-review-and-direct-sign`。
