# round-2（programmatic-stepper-engine，F 收尾独立终审）

verifier: round-2 F 收尾独立终审子代理（独立只读审查者，非实施者，未参与本变更任何规划与实现且未读取前序审查报告）
scope: openspec/changes/programmatic-stepper-engine F 收尾全量契约与冻结包络 envelope-2.md 不变量 a-d 独立只读终审（覆盖 5 域 8 叶实现、直译症状锚 D1-D5、契约 C27-C36 及其变异体、R01-R41 注册表与完成期报告、本变更自举 plan.json 与 LOGICAL_PLAN.html）
inputs: acceptance/verification/envelope-2.md、plan.json、proposal.md、design.md、tasks.md、ORCHESTRATION.md、acceptance/claims.tsv、acceptance/ledger.tsv、acceptance/anti-patterns.tsv、acceptance/constraint-comments.tsv、acceptance/comment-scope.txt、acceptance/red/osmp-day1.log、acceptance/green/osmp-final.log、acceptance/mutations/C27.diff 至 C36.diff、references/anti-patterns/registry.tsv、scripts/witness.py、scripts/comments.py、scripts/claims.py、scripts/antipattern.py、scripts/verify.py、scripts/plan_ir.py、scripts/plan_compile.py、scripts/logical_view.py、scripts/osmp.py、scripts/validate.sh、scripts/rules.tsv、tests/test_osmp_direct.py、tests/test_docs_wiring.py、SKILL.md、apply-orchestration.md、review-checklist.md、LOGICAL_PLAN.html
not-given: acceptance/verification/round-1.md（严格未读取以防历史锚定）、实施会话上下文与编排者私有推理过程
envelope: acceptance/verification/envelope-2.md sha256=77e554aeece1ae12e85025128ba5ae5d0bb7228589dffb3a83dd3ad8ea255f06
completion: acceptance/anti-patterns.tsv sha256=55731c5dfda420b6952a34a528546276a2b85013290012b6f96c91e9d2ed90e4

## 逐条不变量证据

- a: 核对首日红日志 `acceptance/red/osmp-day1.log` 记录 `Ran 5 tests ... FAILED (failures=5)`（`ModuleNotFoundError: No module named 'osmp'/'antipattern'`）；实跑 `python3 -m unittest tests.test_osmp_direct -v` → exit 0（`Ran 5 tests in 15.882s, OK`，`D1-D5` 全绿）；经 AST 扫描与 `plan_ir._file_uses_mock` 校验 `tests/test_osmp_direct.py` 为 `False`，零 `mock`/`MagicMock`/`patch`/`monkeypatch`。
- b: 实跑 `bash scripts/validate.sh claims openspec/changes/programmatic-stepper-engine f` → exit 0（64 项 PASS，`[C27]`–`[C36]` 10 项契约命令与叶一致、非空转、红日志在档、10 份非测试源码变异补丁全部击杀 `failed=1`）；实跑 `bash scripts/validate.sh review/witness/closure` 全部 exit 0，5 域 8 叶全部经 `leaf done` 落账于 `acceptance/ledger.tsv` 且消费者锚均指向真实非测试入口；实跑 `bash scripts/validate.sh checkcov scripts/rules.tsv` → exit 0（178 条登记规则逐一 `OSMP_DEGRADE` 降级变异全击杀）及 `bash scripts/validate.sh antipattern coverage` → exit 0（`R01-R41` 共 41 项 100% 闭合覆盖，含 16 项 enforced 与 25 项 unjudged 审计协议，违例统一富化为含 R#、Location、Mechanism、Playbook 的四要素处方）。
- c: 对本仓执行 `osmp._check_forbidden_edges` 扫描 `plan.json` 声明的 6 条架构禁止依赖边（`plan_ir` 至 `osmp/plan_compile/logical_view`、`plan_compile` 至 `osmp`、`logical_view` 至 `osmp`、`antipattern_suite` 至 `osmp`）得 0 违例（exit 0）；实跑 `bash scripts/validate.sh comments openspec/changes/programmatic-stepper-engine` 及全触碰源码扫描 → exit 0（命中规范约束词的 `scripts/osmp.py:628` 与 `scripts/osmp.py:634` 均已在 `acceptance/constraint-comments.tsv` 登记 `check:` 见证）；实测 `git diff --name-only HEAD` 与 `git status --porcelain` 全部落于 `allowed_roots`（`openspec, scripts, tests, references, SKILL.md, apply-orchestration.md, review-checklist.md`）之内，越界文件数为 0（exit 0）。
- d: 必答一问实测回答为「不会」——在 `/tmp/programmatic-stepper-engine-grill-r2` 隔离 Git 沙箱经公共入口 `bash scripts/validate.sh osmp` 实测（exit 0）：① 未签字状态运行 `osmp step` 停于 `S5_HUMAN_CHECKPOINT (UNSIGNED)` 绝不吐单，调用 `osmp done` 立即 `FENCE: REJECTED`；② 签字后篡改 `plan.json` 契约条款运行 `osmp step` 立即非零退出打回 `S5_HUMAN_CHECKPOINT (DRIFTED)` 并输出 `R29` 四要素处方，手工私改派生文件 `design.md` 立即非零退出报 `COMPILED_DRIFT` 并输出 `R36` 四要素处方；③ `R01-R41` 41 项全注册且 `acceptance/anti-patterns.tsv` 完成期报告哈希锁定；④ 连续两次运行 `osmp step` 输出逐字节相等，主仓与沙箱 `find . -name state.json` 均为空，本变更自身已落盘自举 `plan.json`（`check-drift` 零漂移）与离线自包含 `LOGICAL_PLAN.html`（`Banner: SIGNED`，已证叶 `8 / 8`，零外部 `http`/`https` 引用）。

## 机判命令与读数

commands:
- `shasum -a 256 openspec/changes/programmatic-stepper-engine/acceptance/verification/envelope-2.md openspec/changes/programmatic-stepper-engine/acceptance/anti-patterns.tsv` → exit 0（envelope-2.md=77e554aeece1...，anti-patterns.tsv=55731c5dfda4...）
- `bash scripts/validate.sh review openspec/changes/programmatic-stepper-engine && bash scripts/validate.sh witness openspec/changes/programmatic-stepper-engine && bash scripts/validate.sh comments openspec/changes/programmatic-stepper-engine && bash scripts/validate.sh closure openspec/changes/programmatic-stepper-engine` → exit 0（顶层与 5 域四件套及逐叶三锚全绿，witness 分类闭合，comments 全部登记，closure 全部账项在场）
- `bash scripts/validate.sh claims openspec/changes/programmatic-stepper-engine f` → exit 0（64 项 PASS，C27-C36 全部非空转、红日志在档、10 项变异全部击杀）
- `bash scripts/validate.sh checkcov scripts/rules.tsv` → exit 0（178 条规则 OSMP_DEGRADE 降级变异全数被负例击杀且无未登记判决出口）
- `python3 -m unittest tests.test_osmp_direct -v` → exit 0（Ran 5 tests in 15.882s，OK，直译症状锚 D1-D5 全部由首日红转绿）
- `bash -c '只读主仓不变量核验 + /tmp/programmatic-stepper-engine-grill-r2 公共入口边界沙箱探针与清理'` → exit 0（leaf status 8/8 全勾、antipattern coverage 41 项闭合、plan_compile check-drift 零漂移、禁止边 0 违例、F1 allowed_roots 零越界、全仓零 state.json、osmp step 逐字节幂等、未签字/篡改契约/私改派生文件全拦截并输出四要素处方、临时目录已彻底删除）
- `bash scripts/validate.sh verify openspec/changes/programmatic-stepper-engine f` → exit 0（round-1 与末轮 round-2 报告结构、包络哈希、完成期报告哈希、逐条凭据与收敛判据全绿）

## 结论

frontier: 空

observations: 无

convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
