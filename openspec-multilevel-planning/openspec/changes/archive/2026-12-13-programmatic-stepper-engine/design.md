# Design: programmatic-stepper-engine

## D1 症状与修法

| 症状编号 | 用户原话 | 修法路径 | 承载叶 |
|---|---|---|---|
| P1 | 反模式无工具验证，违例时不知违反哪条 R#、具体如何违例及建议处置手段，且缺 R01-R41 全覆盖与完成期退役/升层闭环。 | 单一真源契约与门禁约束 | `01-antipattern-engine#01.1`, `01-antipattern-engine#01.2`, `02-plan-ir-compiler#02.1`, `04-stepper-feeder#04.2` |
| P2 | 启动变更缺少人类可理解、可讨论确认的离线可视化逻辑执行计划，易发生预期偏移。 | 单一真源契约与门禁约束 | `02-plan-ir-compiler#02.1`, `02-plan-ir-compiler#02.2`, `03-logical-plan-view#03.1`, `05-wiring-and-dogfood#05.1` |
| P3 | 推进过程仅靠长文档引导，上下文压缩后易失控跳步，缺少零会话记忆的单按钮自动喂食器与交单围栏。 | 单一真源契约与门禁约束 | `02-plan-ir-compiler#02.2`, `04-stepper-feeder#04.1`, `04-stepper-feeder#04.2`, `05-wiring-and-dogfood#05.1` |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-antipattern-engine | 见证三分类、约束注释门、R01-R41 全覆盖注册表、四要素处方诊断与完成期生命周期 | 无 | 04-stepper-feeder | witness.check_change / comments.check_change / antipattern.diagnose_lines / antipattern.report | 禁止破坏存量 11 列 claims.tsv 或无报告存量 verify f 夹具，禁止反向导入 osmp |
| 02-plan-ir-compiler | plan.json/plan.yaml 解析归一化、规划期反模式静态校验、语义哈希与物理层单向编译器 | 无 | 03-logical-plan-view、04-stepper-feeder | plan_ir.load_plan / plan_ir.validate_plan / plan_ir.semantic_hash / plan_compile.compile_change / plan_compile.check_drift | 禁止引入非标准库硬依赖，禁止持久化第二份可变计划真相，禁止反向导入 osmp |
| 03-logical-plan-view | 零外部依赖渲染 LOGICAL_PLAN.html 四大视图、触碰集合单工单 DAG、叶下钻抽屉与签字锁横幅 | 02-plan-ir-compiler#02.1 | 04-stepper-feeder | logical_view.render_html / logical_view.compute_work_orders / logical_view.ready_work_orders | 禁止引用外部网络 CDN 脚本或样式，禁止反向导入 osmp |
| 04-stepper-feeder | 无状态单按钮喂食器 osmp step/sign/done、触碰集合单、五重交单围栏与 M''/F 自动核验 | 01-antipattern-engine、02-plan-ir-compiler、03-logical-plan-view | 05-wiring-and-dogfood | osmp.main / osmp.cmd_step / osmp.cmd_sign / osmp.cmd_done | 禁止创建 state.json 等持久状态指针文件，禁止未签字或首日未红即吐单，禁止绕过运行器事件造凭据 |
| 05-wiring-and-dogfood | SKILL.md 单按钮入口接线、追问卡三要素规范、C26 wave 兼容与本变更自举狗食 | 04-stepper-feeder | 无 | SKILL.md / apply-orchestration.md / review-checklist.md / LOGICAL_PLAN.html | 禁止删除 C26 validate.sh wave 兼容行，禁止篡改底层检查器判定语义 |

## D3 波次表

| 波次 | 工作项 | 并发与合单依据 | 解锁前置 |
|---|---|---|---|
| W1 | 01-antipattern-engine#01.1 ∥ 01-antipattern-engine#01.2 ∥ 02-plan-ir-compiler#02.1 | 拓扑波次自动推导与触碰集合单 | S5 签字与首日红在档 |
| W2 | 02-plan-ir-compiler#02.2 ∥ 03-logical-plan-view#03.1 | 拓扑波次自动推导与触碰集合单 | W1 前置叶完成落账 |
| W3 | 04-stepper-feeder#04.1 | 拓扑波次自动推导与触碰集合单 | W2 前置叶完成落账 |
| W4 | 04-stepper-feeder#04.2 | 拓扑波次自动推导与触碰集合单 | W3 前置叶完成落账 |
| W5 | 05-wiring-and-dogfood#05.1 | 拓扑波次自动推导与触碰集合单 | W4 前置叶完成落账 |

## D4 合并规则

### 叶级精确写面

- `01-antipattern-engine#01.1`：`scripts/witness.py`, `scripts/comments.py`, `scripts/claims.py`, `tests/test_witness.py`, `tests/test_constraint_comments.py`
- `01-antipattern-engine#01.2`：`scripts/antipattern.py`, `references/anti-patterns/registry.tsv`, `scripts/verify.py`, `tests/test_antipattern.py`
- `02-plan-ir-compiler#02.1`：`scripts/plan_ir.py`, `tests/test_plan_ir.py`
- `02-plan-ir-compiler#02.2`：`scripts/plan_compile.py`, `tests/test_plan_compile.py`
- `03-logical-plan-view#03.1`：`scripts/logical_view.py`, `tests/test_logical_view.py`
- `04-stepper-feeder#04.1`：`scripts/osmp.py`, `tests/test_osmp_stepper.py`
- `04-stepper-feeder#04.2`：`scripts/osmp.py`, `tests/test_osmp_fence.py`
- `05-wiring-and-dogfood#05.1`：`SKILL.md`, `apply-orchestration.md`, `review-checklist.md`, `tests/test_docs_wiring.py`

### 架构禁止依赖边

- 禁止依赖边 `plan_ir -> osmp`：底层 Plan IR 禁止反向依赖顶层步进门面
- 禁止依赖边 `plan_ir -> plan_compile`：底层 Plan IR 禁止反向依赖物理层编译器
- 禁止依赖边 `plan_ir -> logical_view`：底层 Plan IR 禁止反向依赖 HTML 视图层
- 禁止依赖边 `plan_compile -> osmp`：编译器禁止反向导入顶层喂食器
- 禁止依赖边 `logical_view -> osmp`：视图层禁止反向导入顶层喂食器
- 禁止依赖边 `antipattern_suite -> osmp`：反模式诊断底座禁止反向导入顶层喂食器

## D5 三级验收

- 一级直译症状锚：`python3 -m unittest tests.test_osmp_direct -v`（首日红日志 `acceptance/red/osmp-day1.log`）
- 域级规格验收：各域 `specs/*/spec.md` 场景与 `acceptance/claims.tsv` 双向闭合
- 叶级三锚验收：每叶绑定正锚、负锚与非测试消费者锚并经 `leaf done` 落账

## 约束

- [C27] (MUST, witness=test) 承诺见证三分类强制闭合：当 运行 witness.py 与 claims.py 校验承诺登记表，则 强制区分 test/detector/unjudged，拦截无运行器 test、含运行器或 shell -c 的 detector 及缺理由 unjudged
- [C28] (MUST, witness=test) 约束性注释必须登记见证：当 扫描范围内源码引号外注释命中规范性约束词，则 未在 constraint-comments.tsv 登记 check: 或 unjudged: 者具名判红并定位文件与行号
- [C29] (MUST, witness=test) R01-R41 全覆盖与四要素反模式处方诊断：当 校验反模式注册表或格式化任意门禁 FAIL 判决行，则 R01-R41 100% 绑定真实规则号或 unjudged 审计协议，且违例输出含 R#、file:line 实证、危害机理与标准处置步骤
- [C30] (MUST, witness=test) 完成期命中账哈希硬门与退役升层门控：当 启用变更进入 verify f 或执行 antipattern retire/escalate，则 verify f 强制校验 completion 报告存在且 SHA-256 相符，retire 与 escalate 满足静默期、负例回放与累计命中门控
- [C31] (MUST, witness=test) 计划真源归一化与规划期反模式静态拦截：当 加载 plan.json 或等价 plan.yaml 并执行规划期校验，则 归一化语义哈希相等，静态拦截无症状溯源叶、指向测试的消费者锚、含 mock 的症状锚与依赖环
- [C32] (MUST, witness=test) 向下单向确定性编译兼容物理门禁且防手改漂移：当 从合法 Plan IR 编译物理层 OpenSpec 产物并执行漂移检查，则 生成产物 100% 通过 validate.sh review 与 witness.py，保留台账已证勾选态并拦截任何人工私改派生文件
- [C33] (MUST, witness=test) 离线四视图、合单 DAG 与签字锁横幅可视化：当 从 Plan IR 渲染 LOGICAL_PLAN.html，则 零外部 CDN 依赖渲染症状契约 Diff、架构禁边 SVG、数据流对比、合单工单 DAG 下钻抽屉与 UNSIGNED/SIGNED/DRIFTED 横幅
- [C34] (MUST, witness=test) 无状态步进、签字篡改打回、触碰集合单与幂等包络投喂：当 零会话上下文运行 osmp step/sign，则 不创建 state.json，篡改契约打回检查点，touches 相交自动合单并发吐单，全叶绿后冻结 M'' 包络且重复调用逐字节幂等
- [C35] (MUST, witness=test) 交单五重反模式围栏拦截与四要素处方输出：当 子代理运行 osmp done 交单，则 依次核验写面白名单、架构禁止依赖边、锁定症状锚 AST、约束注释登记与运行器真实事件，任一违例拒收并输出四要素处方
- [C36] (MUST, witness=test) 单按钮喂食器协议、追问卡三要素规范与本变更自举闭合：当 检查 SKILL.md、apply-orchestration.md、review-checklist.md 与本变更自举产物，则 完整接入 osmp step/sign/done 与追问卡三要素规范，保留 C26 wave 兼容，且本变更自身生成 plan.json 与 LOGICAL_PLAN.html
