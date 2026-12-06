verifier: 独立只读验证者（≠实施者）
scope: gate-hardening 第二轮微复审：上一轮三处处置核实、七条不变量、05 置后的独立判断
inputs: envelope-2.md；一级 design.md D1 至 D5 与自审记录；tasks.md；ORCHESTRATION.md；域 01 至 06 的 tasks/design/spec/proposal；scripts 下 leaf.py、validate.sh、verdict.py、checkcov.py、rules.tsv
not-given: 上一轮各轮报告原件；主仓在飞变更的目录与台账；/tmp/gh-check.sh 脚本正文
commands:
- sh /tmp/gh-check.sh → exit 0（十项读数全出，结构门 top/orch/review、六域 sub、claims s5 均 FAIL=0；[9b] 只截了四个模块的导入行，未截 exempt.py）
- grep -n 导入语句 scripts/*.py tests/test_*.py → exit 0（exempt.py:30 导入 leaf；test_verify.py:12、test_runner.py:11、test_anchors.py:12 直接 import 被测模块）
- Read scripts/validate.sh 第 22 至 41 行 → exit 0（cmd_sub 不含 checkcov）
envelope: acceptance/verification/envelope-2.md
frontier: 非空
- c → 05 proposal 第 16 行范围与 05 tasks 三叶写面均不含 scripts/backfill-anchors.py，而 05 proposal 第 5 行、一级 design 第 55 行自述补锚脚本导入判决出口；05 design 第 7 行自 05.1 起 checkcov 扫描表所在目录下所有引用出口的模块；06 spec 场景二只要求脚本“点名报告该叶”，未限定报告经 print 还是经 fail → 最小反例：06.1 在 W3 写的补锚脚本用 fail 报“推不出的叶”，该判决落在 05.1 的扫描范围内，05.1 至 05.3 无叶负责给它登记，05.3 移除消息尾回退后该调用无规则号，checkcov 与 F2 在 05.3 后不恢复全绿，违背 05 design 第 13 行的收尾承诺
observations: 一、D4 第 52 行“constants.py、exempt.py、checkcov.py 只导入 verdict”与 grep 不符，exempt.py 第 30 行还导入 leaf；现行排布下 exempt 无并行写者，不改波次结论，属声明面残留，建议改为“exempt 导入 leaf 与 verdict”。二、七域叶 06.2 至 06.8 写面不含 tests/test_backfill.py，验证命令却运行其中十四个域用例，只有 06.1 写面含该文件而其验证命令未点名它们；缺失时 W4 验证报无用例而红、叶不勾，不会误放行，建议在 06.1 叶文写明由它写入七域用例。三、04 design 第 8 行的“树未再变”以哈希相等为前提，nogit 失败行按第 7 行每次复跑，两行不冲突，建议补一句点明。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=open;observations=disposed
verdict: 部分
a：一级 design 第 9 至 16 行症状表 T1、T2 落 01.1，T3、T8 落 02.1，T5 落 03.1，T6 落 04.1，T7 落 05，T4 落 06；脚本 [1] 读数同此；六域 tasks 合计 1 加 1 加 1 加 1 加 3 加 8 等于 15 叶，无孤儿
b：抽核 04 design 第 5 至 11 行与 04 spec 第 4 至 10 行、05 design 第 6 至 13 行与 05 spec 第 4 至 13 行，nogit、全量复跑、显式规则号与精确相等三处口径逐条对应；05 契约写终态、design 以中间态节承接，无相左
c：W1 三叶写面互不重叠，grep 实证 runner.py 与 leaf.py 只导入标准库，verify.py 第 23 至 24 行只导入 envelope 与 verdict，三测试文件直接导入被测模块，闭包两两不相交；02 design 第 6 行取用 runner.split_chain 故 02 等 03；06.1 等 02 与 04，05 独占树置于 W5，有向图无环；frontier 一条挂在本项
d：抽核 04.1 叶行，正锚两条与负锚两条四个用例名均在验证命令内，脚本 [3] 读数各出现 2 次；消费者锚 scripts/validate.sh#leaf.py 对应 validate.sh 第 40 行与第 481 行的真实调用；test_freshness.py 与 test_backfill.py 尚未存在，属 04.1、06.1 新增，落地后须复核
e：04 的 nogit 每次复跑为收紧，06 design 第 17 行推不出的叶留空不缩面并上报，05 design 第 13 行写明 05.3 后须恢复全绿；一级 design 第 89 行标明“降级精确相等”不在用户原话里并交用户确认，此项仍待用户表态，非削弱
f：06 design 第 10 行回退为复制写前副本并禁 git checkout，ORCHESTRATION 第 11 行七域白名单只含该域 tasks.md、消费者输入表与副本，第 13 行派发前核主仓无并发写者；脚本 [5] 读数七条域特定负锚齐
g：04 design 第 8 行“树未再变就直接判红、不重复复跑；树已变化则照常复跑，通过即续命”与 04 spec 第 5 行“不通过则判红，并在该叶的树再次变化前保持红”一致，脚本 [9c] 两处原文同出；复跑通过即追加带当前哈希的通过行，红随之解除
