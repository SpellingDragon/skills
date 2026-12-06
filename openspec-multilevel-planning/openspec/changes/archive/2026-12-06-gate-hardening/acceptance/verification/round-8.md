verifier: 独立只读验证者（≠实施者）
scope: gate-hardening 前几轮八项处置是否落盘，及处置后包络六条不变量是否仍成立
inputs: envelope-1.md；04 spec、design、tasks；03 design、spec；06 proposal、design、tasks；一级 design D1 至 D5 与自审记录；ORCHESTRATION；02、05 tasks；scripts 与 tests 的 import 行
not-given: 前几轮报告原件（已移入 format-deviations）；主仓七个域的 tasks.md 现文；尚未存在的 test_freshness.py 与 backfill-anchors.py
commands:
- sh /tmp/gh-check.sh → exit 0（十项读数齐全，结构门 top/orch/review/sub01 至 sub06/claims s5 均 FAIL=0）
- 读 04 specs/gates/spec.md、design.md、tasks.md → exit 0（场景一含“树再次变化前保持红”与全量复跑；design 第 8 行“最后一条不是通过行时直接判红，不再复跑”）
- 读 06 design.md、proposal.md、tasks.md → exit 0（第 10、11、17、23 行齐；06.2 至 06.8 各有 test_域_red_without_confirmed_consumer）
- 读一级 design.md 与 ORCHESTRATION.md → exit 0（T2 落点 01.1、T8 落点 02.1；D4 第 50、52、55 行；白名单含 tasks.before.md 副本）
- grep scripts 与 tests 的 import 行 → exit 0（runner.py、leaf.py 只导入标准库；verify.py 只导入 envelope、verdict；anchors.py 第 24 行导入 verdict；test_verify.py 第 12 行 import verify）
envelope: acceptance/verification/envelope-1.md
frontier: 非空
b→04 spec 场景一写“不通过则判红，并在该叶的树再次变化前保持红”，04 design 第 8 行写“最后一条凭据行不是通过行时直接判红，不再复跑”，且无任何恢复路径→最小反例：叶在树 H1 复跑失败写入失败行，修到 H2 后命令已通过，再跑 guard 按 spec 应复跑续命，按 design 永久红，只能手改台账，与本域“手改台账不能续命”相抵
c→D4 第 55 行立“传递闭包相交即须串行”，只用到 02 等 03 与 06.1 等 04；anchors.py 第 24 行导入 verdict 而 05.1 在 W2 与 02.1 并行写 verdict.py；06.2 至 06.8 用例子进程调 anchors.py（导入 leaf、verdict），05.2 与 05.3 在 W3 与之并行写 leaf.py、anchors.py、verdict.py→最小反例：05.2 编辑 anchors.py 半写态时 06.2 的 test_bishop_rows_complete 导入失败，红与补锚无关
c→D4 第 50 行称“01.1 与 04.1 的测试都经子进程调被测脚本，不导入 runner 或 leaf”，实为 test_verify.py 第 12 行直接 import verify、04 design 第 15 行“直接调用 leaf.main()”；W1 不相交的结论经 grep 成立，论据不实→最小反例：实现者照 D4 改 test_freshness 为子进程调用，则用例体无入口名 main，违 04 测试写法约束
observations: 八项处置七项落盘无缺；包络 c 写“W1 四叶”而 D3 现为三叶，系 06.1 移入 W2 所致，实质仍成立；04 叶行未提保持红与失败行留痕，属摘要省略
convergence: envelope-covered=yes;prior-root-causes=open;frontier=open;observations=open
verdict: 部分
a：design.md D1 表第 10 行 T2 落点 01.1、第 16 行 T8 落点 02.1，脚本 [1] 读数同；八条症状各有落点，十五叶无追不到症状者
b：03 design 第 6 行与 spec 场景口径一致；04 spec 场景一与 design 第 8 行在“树再变后是否复跑”上不一，见 frontier
c：W1 三叶闭包经 grep 两两不相交（runner.py、leaf.py 只导入标准库，verify.py 只导入 envelope、verdict）；W2 的 02.1 与 05.1、W3 的 05.2 与 05.3 对 06.2 至 06.8 未按 D4 第 55 行同一标准处理
d：04.1 叶行四锚名全在命令，正锚两条写硬；06.2 至 06.8 各有具名负锚且在命令，定义见 06 design 第 23 行；03.1、06.2 未重抽
e：04 design 第 11 行明写不设防范围并以 --rerun 为识破手段，未缩面；06 design 第 17 行不以占位顶替、不缩验收面
f：ORCHESTRATION 第 11 行白名单含回退副本；06 design 第 10 行禁 git checkout、第 11 行主仓侧 sub 命令；06 proposal 第 8 行禁触主仓其余文件
