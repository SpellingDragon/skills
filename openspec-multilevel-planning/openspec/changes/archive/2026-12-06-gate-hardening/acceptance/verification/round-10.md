verifier: 独立只读验证者（≠实施者）
scope: gate-hardening 第三轮微复审：上一轮唯一前沿（W3 补锚脚本经判决出口报告却无人登记规则号）是否闭合，以及 envelope-2 七条不变量 a 至 g；只读，未改任何文件。
inputs: 指派消息；envelope-2.md；/tmp/gh-check.sh 与 /tmp/gh-check3.log；指定抽读六处；补读 05 proposal.md、06 tasks.md、04 specs/gates/spec.md、一级 design.md 第 1 至 79 行、一级 tasks.md、ORCHESTRATION.md 命中行、scripts 目录导入语句。
not-given: 上一轮审者报告原件 round-9.md 与 envelope-1.md 全文；gh-check.sh 的出具方与生效范围说明；主仓七域 tasks.md、closure.tsv、tests/test_hardening.py、scripts/validate.sh 与 anchors.py 正文。
commands:
- sh /tmp/gh-check.sh 重定向到 /tmp/gh-check3.log 后取尾部 → exit 0（[10] 结构门 top、orch、review、sub 01 至 06、claims s5 十行均 exit=0 FAIL=0）
- Read changes/gate-hardening/acceptance/verification/envelope-2.md → exit 0（七条 a 至 g 在第 5 至 11 行）
- Read 05-verdict-registry 的 tasks.md、design.md、proposal.md → exit 0（tasks 第 3 行；design 第 8、14 行；proposal 第 5、16 行）
- Read 06-backfill-anchors 的 design.md、specs/gates/spec.md、tasks.md → exit 0（design 第 9、18、24 行；spec 第 10 行；tasks 第 1 至 8 行）
- Read 一级 design.md 第 1 至 79 行、tasks.md、ORCHESTRATION.md 命中行 → exit 0（D1 第 9 至 16 行、D3 第 40 至 45 行、D4 第 51 至 55 行；ORCHESTRATION 第 12、35 行）
- Read 04-ledger-freshness 的 design.md 第 7 至 8 行与 spec.md 第 5 行 → exit 0
- Grep scripts 目录下各模块的 from 与 import 语句 → exit 0（exempt.py 第 30 行 leaf、第 31 行 verdict；anchors.py 第 23 至 24 行；checkcov.py 第 22 行；constants.py 第 21 行；claims.py 第 25 至 27 行）
- Glob scripts 下 backfill-anchors.py 与 checkcov.py → exit 0（仅返回 checkcov.py，补锚脚本尚未落地）
envelope: acceptance/verification/envelope-2.md
frontier: 空
observations: 一级 design.md 第 51 行 D4 触碰集里 05 的集合未列 scripts/backfill-anchors.py（全文 grep 仅第 33 行接口面与第 51 行 06 集合命中），而 05 proposal.md 第 16 行范围行与 05.3 叶行写面均已列它，级联未到一级清单，不改变 D3 波次与 05 独占树的结论，补一行即可；gh-check3.log [4] 与 [9c] 两处替换字符是脚本 cut -c 按字节截断多字节字符的伪影，04 spec 第 5 行直读完整；05.1 消费者锚 scripts/validate.sh#checkcov.py 与 06 消费者锚 scripts/anchors.py#cmd_domain 的调用点正文未直读。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=open
verdict: 放行
a：一级 design.md D1 表第 9 至 16 行 T1 至 T8 落点依次为 01.1、01.1、02.1、06、03.1、04.1、05、02.1，与 gh-check3.log [1] 读数 T2 归 01.1、T8 归 02.1 一致；六域各挂症状，一级 tasks.md 第 19 至 22 行 F1 至 F4 为收尾门禁行，不属修法。
b：06 specs/gates/spec.md 第 10 行「经判决出口点名报告该叶」与 06 design.md 第 9 行「判决一律经 verdict.py 的 fail 与 ok」一致，design 第 18 行「推不出的叶留空」与 spec 第 8 至 10 行「不编造消费者锚」一致；05 design.md 第 6 行与 05.3 叶行同为「改为必填并移除消息尾回退」；直译锚 tests/test_hardening.py 实物本轮未抽读，回滚变红只有 ORCHESTRATION.md 第 12 行的文字口径。
c：一级 design.md D3 第 40 至 45 行为 W1 三叶并行、W2 02.1、W3 06.1、W4 七域、W5 05.1 至 05.3 串行且解锁条件写明 06 全部入 main，D4 第 55 行与 05 proposal.md 第 5 行同口径；导入声明（D4 第 52 行）已把 exempt 写成导入 leaf 与 verdict，与 exempt.py 第 30 至 31 行实际相符；05.3 写面与 05.1、05.2 共 verdict.py、checkcov.py、rules.tsv，与 06.1 共 backfill-anchors.py，均隔波串行；前沿闭合见 05 tasks.md 第 3 行「给先落地的补锚脚本的每条判决补规则号并入表」、05 design.md 第 8 行、06 design.md 第 9 行「报告行的规则号由登记域 05.3 补上」；backfill-anchors.py 尚未落地，其导入为规划态声明。
d：05 tasks.md 第 1 至 3 行与 06 tasks.md 第 1 至 8 行每条叶行均具正锚、负锚、消费者锚三段；05.3 正锚 test_registry_flow_clean_run_passes 与 test_registry_flow_recovers_after_registration，负锚 test_registry_flow_flags_unregistered_rule 与 test_registry_flow_requires_rule，消费者锚 scripts/checkcov.py#verdict 有 checkcov.py 第 22 行导入 verdict 为据；gh-check3.log [10] sub 01 至 06 均 exit=0 FAIL=0，[3] 读到 04 四条 test_guard 用例在命令里各出现 2 次。
e：05.3 把补锚脚本判决纳入登记而非豁免，05 design.md 第 21 行未登记用例仍期望 exit 1 且点名规则，第 14 行写明 05.3 收尾后必须恢复全绿；06 design.md 第 18 行「不以任何占位顶替，也不以缩小该域验收面换取完成」；过渡期消息尾回退（第 8 行）有明确移除点，未削弱实质要求。
f：06 design.md 第 11 行回退副本存本域 acceptance 目录且「禁用 git checkout 回退」，D4 第 59 行白名单精确到单个域 tasks.md，06 tasks.md 第 2 至 8 行七域叶写面仅主仓该域 tasks.md 与本域 consumers.tsv，与一级 tasks.md F1 基线外零改动相容；gh-check3.log [5] 读到 tasks.before.md、validate.sh sub、法定停点、负锚用例各行，域特定负锚出现次数 7。
g：04 design.md 第 8 行「最后一条凭据行不是通过行时，树未再变就直接判红、不重复复跑；树已变化则照常复跑，通过即续命」，specs/gates/spec.md 第 5 行「不通过则判红，并在该叶的树再次变化前保持红」，二者一致；nogit 失败行按 design 第 8 行末句每次复跑，与 spec 第 4 行把 nogit 并入触发条件相符；gh-check3.log [9c] 命中 spec 第 5 行。
