verifier: 独立只读验证者（≠实施者）
scope: 仅包络 r3 的不变量 b（叶行验证命令逐字点名全部正锚与负锚、负锚覆盖契约场景每个拒绝分支、消费者锚写法、叶形行定义与 LEAF 正则同口径）与 h（closure 账行 01.3 的 e2e 锚与失败锚）；g 不在本次范围
inputs: envelope-3.md；changes/01-gates 下 tasks.md、design.md、specs/gates/spec.md、acceptance/closure.tsv；scripts/leaf.py 第 21 行；/tmp/r3-probe-anchors.py（脚本只读 tasks.md）
not-given: 前两轮根因清单与凭据；一级 tasks.md 原文；tests/test_runner.py 与 scripts/runner.py（规划阶段未落地）
commands:
- python3 /tmp/r3-probe-anchors.py → exit 0（六叶 01.1 至 01.6 未点名皆“无”；消费者锚依次 scripts/validate.sh#verify.py、scripts/validate.sh#checkcov.py、scripts/claims.py#run_claim、scripts/claims.py#exempt.check、scripts/validate.sh#constants.py、scripts/validate.sh#anchors.py）
- grep -n 'LEAF = ' scripts/leaf.py → exit 0（第 21 行 LEAF = re.compile(r"^- \[([ x])\] (\d+(?:\.\d+)+[A-Za-z]?)(.*)$")）
- grep '^01.3' openspec/changes/gate-witness-transplant/changes/01-gates/acceptance/closure.tsv → exit 0（01.3；scripts/runner.py；run_claim；test_run_claim_accepts_real_unittest；test_run_claim_rejects_forged_counts；recovery 锚 test_run_claim_accepts_real_unittest）
audit-envelope: changed=tasks.md 01.1、01.3、01.6 锚与命令，design.md 叶形行定义与分支负锚对应，closure.tsv 01.3 行，scripts/claims.py，scripts/runner.py，tests/test_wiring.py，tests/test_runner.py;invariants=b、g、h（本次只验 b、h）;exclusions=a、c、d、e、f，五个未落地模块内部实现，归档变更，unsupported-engines;probe-budget=每不变量至多 3 探针、命令至多 8 条，实用 3 条;stop=三不变量各有带 exit 凭据，blocker 逐条挂不变量与最小反例，observations 逐条列明
frontier: 空
observations: 01.2 的 spec 场景 C4 拒绝分支（规则被降级）由正锚 test_checkcov_kills_degraded_rule 承载，负锚 test_checkcov_flags_unregistered_rule 对应的拒绝条件（未登记规则判红）只见于 tasks 与 design，spec 无此场景，b 的负锚覆盖在 01.2 是否成立取决于正负锚角色口径，question；design 叶形行定义未载“至少两段”“至多一个字母后缀”及多字母后缀时截取编号的细行，与 LEAF 正则无矛盾；spec 逐叶锚场景“则 sub 与 orch 判红”与 tasks 01.6“取代 sub 与 orch 的全文件字样判定”判红主体不一，不属 b、h 核项
convergence: envelope-covered=yes;prior-root-causes=open;frontier=empty;observations=open
verdict: 部分
b 证据：探针示六叶验证命令点名全部正锚与负锚、消费者锚皆为路径#记号写法；人工对映 spec 拒绝条件到叶负锚：场景 1 两支对 01.3 两负锚，场景 2 两支对 01.1 两负锚（缺键一支以缺 invariants 一键代表），场景 4 三支对 01.4 三负锚，场景 5 两支对 01.5 两负锚，场景 6 三支对 01.6 四负锚，皆覆盖。
b 疑点：场景 3（C4）的拒绝分支由正锚承载，按 design 他叶“正锚即接受性用例”的口径 01.2 缺接受性正锚；若以覆盖不论角色则 b 成立，须契约方裁定。
b 叶形行：design 01.6（点分数字、可带字母后缀、F 行与两位域号行非叶形行）所纳所拒与 LEAF 正则一致；一级 tasks 中该两类行的实际写法未读原文，未核。
h 证据：closure 01.3 行 e2e 锚与失败锚字面符合 tasks 正锚负锚及 design 01.3；未核范围：用例体是否真接受真实 unittest、是否字面引用 run_claim（文件未落地），消费者锚路径存在性与记号出现，前两轮根因闭合（清单未获，故记 open）。
