verifier: 独立只读验证者（≠实施者）
scope: 只验 envelope-2 的 c、e、f 三条脚本面不变量，复核 r1 后修订是否到位
inputs: envelope-2.md；scripts 下 claims.py、runner.py、leaf.py、validate.sh、closure.py；tests 下 test_symptom.py、test_wiring.py、test_runner.py；01-gates 的 acceptance/closure.tsv；/tmp 自建夹具 vfy-e1 与 vfy-f1
not-given: 上轮审查报告与根因清单；acceptance/verification 下 envelope-2.md 以外文件；01-gates 的 tasks.md、specs、design.md 正文；verify.py 等未落地模块源码；实施者运行记录
commands:
- bash scripts/validate.sh closure openspec/changes/gate-witness-transplant/changes/01-gates → exit 1（PASS 2：leaf_id 唯一、产品叶覆盖 6；FAIL 21 全为 entry_file 缺失或锚缺失，01.3 无 recovery_anchor 缺失）
- python3 -m unittest tests.test_symptom tests.test_wiring tests.test_runner -v → exit 1（Ran 5，failures=2：S1 ok、S2 FAIL、S3 FAIL、wiring ok、runner ok）
- bash scripts/validate.sh selftest 只跑一次，计数改从同一份日志取 → exit 0（PASS 56、FAIL 0，含 claims负例(缺变异) 与 claims Python正例(含变异击杀)）
- CLAIMS_SRC=/tmp/vfy-e1/repo/src python3 scripts/claims.py /tmp/vfy-e1/repo/openspec/changes/demo f → exit 1（五叶夹具：C1、C2、C4 三种锚同行均判命令与叶一致；C5 命令少 -v 判不一致；C3 叶行无验证命令仍判一致；绿 4、变异击杀 4，dep.py 还原为 FLAG = True）
- CLAIMS_SRC=/tmp/vfy-f1/repo/src python3 scripts/claims.py /tmp/vfy-f1/repo/openspec/changes/demo f → exit 1（夹具故意缺红日志与变异记录故 exit 1；C1 形态断言、C2 带警告用例、C3 均非空转且绿）
- python3 经 heredoc 导入 scripts/runner.py 直驱 events（清单外只读探针） → exit 0（A 夹警告后 ok 得通过；B 夹警告后 FAIL 得失败；C 多行警告含独占 ok 行、真 FAIL 仍得通过）
- stat 列仓库 pyc 修改时间（脚本写错） → exit 0（无读数）
- stat 列仓库 pyc 修改时间并对照首条命令日志 → exit 0（九个 pyc 最新 02:11:10，早于首条命令日志 02:23:26，本次未写仓库，无 .orig/.rej）
audit-envelope: changed=scripts/claims.py 一致性判定、scripts/leaf.py 的 command_of、scripts/runner.py 的 events、scripts/validate.sh 自测、tests/test_wiring.py、tests/test_runner.py;invariants=c closure 六叶与 01.3 恢复锚、e 三锚同行判一致与自测缺变异负例、f 症状 S1 绿 S2 S3 红与夹行警告接事件;exclusions=a b d 三条不变量、acceptance/verification 下 envelope-2.md 以外文件、非 unittest 运行器、subTest 与非 verbose 形态、01-gates 的 tasks/specs/design 正文;probe-budget=命令 8 条未超派发上限 8；按探针计 c 1、e 3、f 3，命令 2 为派发指定且同时服务 e 与 f，计入则 e 与 f 各超包络每条 2 探针上限 1 个，f 的第 3 个为清单外直驱 events 只读探针;stop=三条不变量各有带 exit 凭据，无 blocker，observations 三条列明
c：closure exit 1；“产品叶覆盖 6”，账 01.1 至 01.6 六行无重复无悬空 leaf_id；21 条 FAIL 全属规划期允许的缺失类；01.3 只报 e2e 与 failure 锚缺失，恢复锚 test_run_claim_accepts_real_unittest 未报缺失，且该用例在命令 2 中 ok。
e：夹具 exit 1 仅因 C5 探针；括号式、分号式、乱序三种锚同行均判一致，命令不一致被拦；自测 exit 0、PASS 56、FAIL 0，含 claims 缺变异负例。
f：S1 ok、S2 与 S3 FAIL；真实 unittest 警告夹行由夹具 C1 断言（警告与省略号同行、ok 独占后续行）通过，C2 非空转且绿；直驱 events 的 A、B 结果正确，C 为边界反例。
未核查：a、b、d 三条；acceptance/verification 下 envelope-2.md 以外文件；cargo、vitest、pytest、go 事件流（runner 仅适配 unittest，读码所见未运行）；subTest 与非 verbose 形态；closure.tsv 除 01.3 外各行恢复锚（01.1 报缺失属规划期）；01-gates 的 tasks、spec、design 正文未读，仅经脚本间接消费。
convergence 的 prior-root-causes=closed 仅就包络三条对应的修订面而言，上轮报告未提供，无从逐条对照。
frontier: 空
observations: blocker：无；observation：claims.py 第 105 至 109 行在 verify 为空（叶行无验证命令）时落入 PASS 分支，仍判“命令与叶一致”，夹具 C3 实证，且 S3 症状表明空验证命令的叶行现能过 sub 校验，故该假阳性现可达，建议 verify 为空时改判 FAIL；observation：runner.py events 第 99 行把 pending 之后任意独占 ok、FAIL、ERROR 行当作状态，警告消息体自身含独占 ok 行时真 FAIL 被记为通过（直驱 C 实证），claims 的 rc 条件可兜底，只致 red 与变异击杀误报，现实可达性低；question：一致性判定是子串包含，claims 命令在叶命令前后追加内容仍判一致，包络未定义口径，需确认是否应要求运行器链等价
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
