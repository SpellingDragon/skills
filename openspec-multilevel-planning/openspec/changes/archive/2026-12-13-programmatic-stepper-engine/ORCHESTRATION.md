# ORCHESTRATION: programmatic-stepper-engine

## 一、结论

解决反模式违例无处方、启动缺人类可审阅可视化逻辑计划、上下文膨胀后无状态单按钮推进失控三大原话痛点，严守零 state.json 第二真相原则。；全流程经签字快照锁与无状态喂食器驱动：W1(01-antipattern-engine#01.1, 01-antipattern-engine#01.2, 02-plan-ir-compiler#02.1)；W2(02-plan-ir-compiler#02.2, 03-logical-plan-view#03.1)；W3(04-stepper-feeder#04.1)；W4(04-stepper-feeder#04.2)；W5(05-wiring-and-dogfood#05.1)。

## 二、编排四问

- **次序**：W1(01-antipattern-engine#01.1, 01-antipattern-engine#01.2, 02-plan-ir-compiler#02.1)；W2(02-plan-ir-compiler#02.2, 03-logical-plan-view#03.1)；W3(04-stepper-feeder#04.1)；W4(04-stepper-feeder#04.2)；W5(05-wiring-and-dogfood#05.1)，按前置满足与 `touches` 连通分量合单并发派发。
- **授权**：每单严格限制于叶 `touches` 白名单，禁止触犯 `forbidden_edges`。
- **凭据**：一律经 `osmp done` / `leaf done` 凭运行器事件写入 `acceptance/ledger.tsv`。
- **释放**：任一工单落账后运行 `osmp step` 纯函数重算就绪集当场续派。

## 三、明细

详见 [design.md](design.md)（D1–D5）与 `LOGICAL_PLAN.html` 四视图。

## 四、台账

- S1 澄清（2026-12-13）：用户确认症状三件（P1 反模式四要素诊断与全覆盖生命周期、P2 交互式静态网页逻辑执行计划 `LOGICAL_PLAN.html`、P3 无状态单按钮自动喂食器 `osmp`；必答一问预答「不会」；直译锚 `D1–D5`）及三张追问卡推荐项 A/A/A（`plan.json` 零依赖 + `plan.yaml` 透明归一化；保留 `stash@{0}` 不动、清理空目录壳、收尾同步 `.qoder/skills` 副本；单顶层变更 5 域全量规范档 + 自举狗食）。
- S2–S4 建档（2026-12-13）：初始化 `openspec/changes/programmatic-stepper-engine`，冻结 5 域 8 叶三锚与 `[C27]`–`[C36]` 契约登记表。
- W0 首日红与 S5 自审放行（2026-12-13）：落盘 `tests/test_osmp_direct.py` 五条端到端直译锚 `D1–D5`，实跑 `python3 -m unittest tests.test_osmp_direct -v` 得 `exit 1`（`FAILED (failures=5)`）并存入 `acceptance/red/osmp-day1.log`；独立只读审查 `acceptance/verification/round-1.md`（绑定 `envelope-1.md` `sha256=84bdad2ccde9...`）经 `validate.sh verify s5` 22 项全绿（`frontier=空`，`verdict=放行`）；4 条观察已处置（修正 `tasks.md` `F1` 相对当前目录 pathspec、同步 `validate.sh` 用法行、明确各域 `closure.tsv`/`derived.tsv` 符号配对及 Ω 每波合入同步 `rules.tsv` + `checkcov`）。
- W1 回收与合入（2026-12-13）：`01.1`（`witness.py`/`comments.py`/`claims.py`）、`01.2`（`antipattern.py`/`registry.tsv`/`verify.py`）、`02.1`（`plan_ir.py`）三单全部通过五查与 `leaf done` 落账（`01` 域清零），新增 34 条规则合入 `scripts/rules.tsv` 并通过 `validate.sh checkcov scripts/rules.tsv`（163 条全击杀，exit 0）；`test_d4` 首条直译锚已转绿；`wave` 解锁 `W2`（`02.2 ∥ 03.1`，宽度 2）。
- W2 回收与合入（2026-12-13）：先采集 `C32.log`、`C33.log` 实现前红日志，完成 `02.2`（`plan_compile.py`）与 `03.1`（`logical_view.py`），经 `leaf done` 落账（`02`、`03` 域清零），新增 5 条规则合入 `scripts/rules.tsv` 并通过 `checkcov`（168 条全击杀，exit 0）；因 `gemini-cli-bridge` 前台嵌套 `Agent` 持锁互斥，由 Ω 直接执行叶实现并留独立终审异步放行；`wave` 解锁 `W3`（`04.1` → `04.2`）。
- W3 回收与合入（2026-12-13）：先采集 `C34.log`、`C35.log` 实现前红日志，完成 `04.1` 与 `04.2`（`scripts/osmp.py` 无状态单按钮步进、签字快照锁、`touches` 连通分量合单与五重交单围栏），经 `leaf done` 落账（`04` 域清零），新增 10 条规则合入 `scripts/rules.tsv` 并通过 `checkcov`（178 条全击杀，exit 0）；端到端直译锚 `D1–D4` 四项已全绿；`wave` 解锁 `W4`（`05.1`）。
- W4 自举狗食与 F 前置门禁全绿（2026-12-13）：先采集 `C36.log` 实现前红日志，完成 `05.1`（`SKILL.md`/`apply-orchestration.md`/`review-checklist.md` 单按钮与追问卡三要素接线 + 本变更自举 `plan.json` 与 `LOGICAL_PLAN.html`）并经 `leaf done` 落账（8/8 全叶清零）；红日志来源声明：`osmp-day1.log` 与 `C32.log`–`C36.log` 为实现前首日捕获，`C27.log`–`C31.log` 为对应变异补丁应用后的运行器真实失败捕获；实跑 `tests.test_osmp_direct` 五项全绿存入 `acceptance/green/osmp-final.log`，`claims f`（10 项变异全击杀）、`selftest`、`checkcov`（178 项全击杀）、`witness`、`comments`、`closure`、`F1` 全部 exit 0；`osmp step` 自动生成 `acceptance/anti-patterns.tsv` 与 `acceptance/verification/envelope-2.md`，进入 `round-2` 独立只读终审。
- M'' round-2 终审与自举狗食修复（2026-12-13）：`acceptance/verification/round-2.md` 7 条探针全绿放行后，实跑 `osmp step` 自举狗食捕获并修复两处真实缺陷：① `scripts/osmp.py` 在 `round-N` 已放行时应先核 `_check_f_gates` 再按需生成下一轮包络，避免预先重写已绑定 `anti-patterns.tsv` 哈希触发 `round-(N+1)` 死循环；② `scripts/plan_compile.py` 生成产品叶 `closure.tsv` 无派生结构时改填标准空列而非 `-`；补齐端到端回归测试 `test_step_transitions_from_audit_to_f_ready_to_archive_idempotently`，经 `leaf guard` 刷新当前树凭据并复验 `claims f`/`selftest`/`checkcov` 全绿，按修复批次后复审纪律冻结 `envelope-3.md` 派发 `round-3` 独立只读终审。
- F 收尾与 round-3 终审放行（2026-12-13）：独立只读终审 `acceptance/verification/round-3.md`（绑定 `envelope-3.md` `sha256=7a02b7e377a9...` 与 `acceptance/anti-patterns.tsv` `sha256=6d310365abd2...`）8 条探针核验不变量 `a–d` 全绿放行（`frontier=空`，`verdict=放行`，2 条观察已确认零漏检风险）；连续两次运行 `osmp step` 逐字节幂等收敛至 `STATE: F_READY_TO_ARCHIVE` 并自动勾选 `tasks.md` `F1–F3`，停于 `F4` 归档法定停点（`◉`）并同步 `.qoder/skills` 安装副本。
- F4 归档（2026-12-13）：用户确认执行 `F4`；同步面——主 `gates` spec 追加 `[C27]`–`[C36]` 十条场景，主 `orchestration` spec 按本变更转正；勾选 `tasks.md` `F4` 并刷新编译清单与 `LOGICAL_PLAN.html`，经 `openspec archive` 归档为 `run-id = 2026-12-13-programmatic-stepper-engine`，同步 `.qoder/skills` 安装副本并本地提交 `main`。
