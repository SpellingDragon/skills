# round-3

verifier: 独立只读终微复审者（≠实施者；未参与本变更 proposal、design、spec、tasks、测试与 round-1、round-2 的写作，本轮只写本文件）
scope: completion-gate-hardening 的 S5 round-3 末微复审：按 envelope-3 的六条不变量做残余核验与结构门抽查，重点核 round-2 最后一条 frontier（04 design 的归档抽取来源）与两条措辞观察（proposal 未列 [C3]、03 的 [C3] 场景丢「缺一判红」）是否闭环
inputs: acceptance/verification/envelope-3.md、round-2.md 与 round-1.md；一级 proposal.md、design.md、tasks.md；changes/completion-gate-hardening/specs/orchestration/spec.md；01 至 04 四域 proposal.md、design.md、tasks.md、specs/gates/spec.md、acceptance/closure.tsv 与 derived.tsv；openspec/specs/gates/spec.md 与 openspec/specs/orchestration/spec.md；acceptance/claims.tsv 与 acceptance/red/completion-day1.log；tests/test_completion.py；scripts 的 anchors.py、leaf.py、runner.py、verify.py、envelope.py、rules.tsv
not-given: 2026-12-06 用户复核报告原件（只有 proposal 的转录）；主仓 08 域 22 条 cargo 命令现场；实施后才存在的 tests/test_leaf_gate.py 与 tests/test_replay.py；四域 closure 的 e2e 锚按派发第 3 条本轮不跑（指向实施后测试，判红属预期）
commands:
- bash scripts/validate.sh top openspec/changes/completion-gate-hardening → exit 0（8 项 PASS，fail 0；proposal、design、tasks、orchestration-spec 与 D2 至 D5 齐）
- bash scripts/validate.sh orch openspec/changes/completion-gate-hardening → exit 0（9 项 PASS，fail 0；含 mermaid 图、金字塔四层序、一级纯编排、anchors 无叶行）
- bash scripts/validate.sh review openspec/changes/completion-gate-hardening → exit 0（70 项 PASS，fail 0；构成为 top 8 + orch 9 + 四域 sub 各 12 + review:scenario 5）
- bash scripts/validate.sh claims openspec/changes/completion-gate-hardening s5 → exit 0（14 项 PASS，fail 0；claims.tsv:7 至 11 的 C3、C9、C12、C15、C17 五行均 pending→叶在场）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do python3 scripts/anchors.py domain openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（01.1、02.1、03.1、04.1 各一条 anchors:锚齐）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do bash scripts/validate.sh sub openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（各 12 项 PASS，含 anchors:0X.1 锚齐）
- PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_completion → exit 1（Ran 6 tests，FAILED (failures=6)；L1、L2、P1、R1、R2、V1 六条 FAIL，与红档 completion-day1.log 第 9、18、27、35、43、51 行同名同数）
- bash scripts/validate.sh verify openspec/changes/completion-gate-hardening s5 → exit 0（45 项 PASS，fail 0；本报告结构合规）
envelope: acceptance/verification/envelope-3.md sha256=7f7c78e90f9fb4c9d3315f4e6ece2357d3312b051ed17f6735e4570497cf1adf
frontier: 空
observations: 本轮六条观察，含 round-2 一条 frontier 与两条措辞观察的逐条处置
- round-2 frontier 1（04 抽取源）处置为闭环：04 design:6 已改为从归档变更的域任务清单抽取并断言至少抽到一条 -m unittest 命令，读数见 f 段与 d 段。
- round-2 观察 1（C3 未列为修改项）处置：proposal.md:31 已把 [C3] 与 [C12]、[C15]、[C17] 并列写入修改清单。
- round-2 观察 2（03 的 [C3] 场景丢「缺一判红」）处置：03 spec:5 已恢复该强度，与主规格 gates spec:9 同款。
- 读数校正：review 门本轮实跑 70 项 PASS，round-1 第 10 行与 round-2 第 10 行对同一命令记 22 项 PASS；两处 exit 0 一致，本轮按实跑构成（top 8 + orch 9 + 四域 sub 48 + review:scenario 5）记 70，不改历史报告。
- round-2 新观察 2（C3、C9 在 f 阶段需要行命令与叶命令逐字相等）状态未变，属 F3 前的裁量项；envelope-3 的 f 已收窄为三条，故本轮不重开、不入 frontier。
- 探针口径：envelope-3 限 8 条，派发指定的结构面本身 13 条；本轮门禁执行 16 条（top、orch、review 首轮以 PIPESTATUS 取码，zsh 下得空值，重跑一次取 $? 后才计），加 verify s5 自检 1 条共 17 条，另 4 条行号 grep，超在派发指定面，如实记录。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行

- a：五条症状各有原话、探针读数与落点叶，三项未变。proposal.md:5 记 2026-12-06 复核，第 7 至 11 行逐条转录五句原话，第 15 至 21 行给 T1 至 T5 的探针与读数；design.md:9 至 14 的 D1 表逐条落点：T1 与 T1′→01.1、T2 与 T3→02.1、T4→03.1、T5→04.1，T1′ 由 proposal.md:26 的分类裁决派生、追得到出处；落点叶与 claims.tsv:2 至 6 的 C19 至 C23 绑定一致。读数：重跑 tests.test_completion exit 1、六条 FAIL；红档 completion-day1.log 共 84 行，FAIL 头在第 9、18、27、35、43、51 行，第 82 行 Ran 6 tests、第 84 行 FAILED (failures=6)，与重跑同名同数。计数旁证缺口照旧：proposal.md:8 的「归档里 22 条 cargo 命令」在本仓归档内为 0 条，02 proposal.md:12 把现场指向主仓 08 域，未给；不影响「有原话、有读数、有落点」三项。

- b：契约修改面四项新旧语义显式、claims 闭合。C3：旧为 openspec/specs/gates/spec.md:7-9（第 9 行「则 verify 校验五键齐全且每条不变量有凭据，缺一判红」），新为 changes/03-verify-envelope/specs/gates/spec.md:3-5（第 5 行保留「缺一判红」并加「校验报告所记的 sha256 内容绑定」），proposal.md:31 已列 [C3] 为修改，claims.tsv:7 绑 03-verify-envelope#03.1。C12：旧 gates spec:57-60（第 60 行「该命令判为不支持」），新 02 spec:3-6（不执行、不采信、事件取原始 PATH，第 6 行「PATH 赋值只作子进程环境」），claims.tsv:9 绑 02.1。C15：旧 gates spec:43-45（仅 anchors 判红），新 01 spec:16-18（第 17 行 leaf done/guard 与 anchors 同判红，标非测试者除外），claims.tsv:10 绑 01.1。C17：旧 gates spec:52-55（第 55 行两款拒绝照旧），新 02 spec:16-19（第 19 行点名「前置 PATH 整条拒绝」一款随本变更修改、「运行器不在原始 PATH」照旧），标题与旧第 52 行逐字相同，claims.tsv:11 绑 02.1。机判：claims s5 exit 0，14 项 PASS，五行均 pending→叶在场。

- c：依赖与波次无环，D4 导入清单与 grep 一致。design.md:20-23 四域接口面与依赖未变（02 无依赖、01 等 02、03 等 01、04 等三者）；tasks.md:1 立「波次=汇报分组，解锁=依赖入 main」，tasks.md:3-9 的 mermaid 链 W0→W1→W2→W3→W4 单向无环，design.md:35 给串行理由，故 W1 的「01.1 与 02.1 并列」不构成环。D4 清单（design.md:40）与逐文件 grep 对上：leaf.py:21-25 标准库加第 29 行 verdict；anchors.py:21-23 标准库加第 27 至 29 行 leaf、runner、verdict；runner.py:20-29 与 35-37 仅标准库；verify.py:21-24 标准库加 26-27 行 envelope、verdict；claims.py:24 标准库加 26-29 行 exempt、leaf、runner、verdict；exempt.py:23-27 加 31-32 行 leaf、verdict；backfill-anchors.py:21-24 加 28-30 行 anchors、leaf、verdict；测试侧 tests/test_completion.py:5-11 标准库、17-19 行 leaf 与 runner 与 verify、第 21 行取自 tests.test_verify 的 REPORT、Run、fixture。门读数：orch exit 0（9 项 PASS，含一级纯编排），top 的 D2 至 D5 全 PASS。

- d：叶行三锚可成立，两门同认与分类冲突齐备，04 的抽取有转绿路径。四域 anchors domain 各 exit 0（01.1、02.1、03.1、04.1 各一条锚齐），四域 sub 各 exit 0（12 项 PASS，含逐叶 anchors:0X.1 锚齐）。两门同认写死在文本：01 spec:16-18（第 17 行「leaf done/guard 与 anchors 均判红」）、01 design:5（新增 is_non_test 取两种标记）、01 design:9（anchors.judge_runner 认分类）。分类冲突必拒：01 spec:12-14、01 design:8（leaf:分类冲突）。04 转绿路径（round-2 frontier 的落点）：04 design:6 抽取源已改为 openspec/changes/archive/2026-12-06-gate-witness-transplant/changes/*/tasks.md 并断言至少抽到一条 -m unittest 命令；实测该 glob 唯一命中 changes/01-gates/tasks.md，内含 -m unittest 6 处，归档顶层 tasks.md 0 处，与 tests/test_completion.py:100 的扫描、第 110 行的 assertTrue 同源；重跑读数进一步证实抽取与接受均已通：P1 现红在第 122 行（工具链前缀形状），第 110 行（抽取为空）与第 116 行（归档命令被 run_claim 拒）均已过。现状签名 anchors.py:109 judge_runner 仍只收 command、leaf.py:61 command_of 未辨分类，属 01.1 实施面，不影响设计门。

- e：无削弱，伪造运行器不被采信，完成门四类拒绝与分类冲突齐备。伪造运行器：02 spec:3-6、02 design:5（前置假运行器不被转发器执行或采信）、design:13（负向用例断言事件仍来自真实运行器）、design:15（旧用例「拒绝改为不采信」且「断言不得减弱：伪造事件必须仍被拦」）；实现层 runner.py:288-293 渲染「运行器身份只看调用时的进程 PATH」，第 304 行以 shutil.which(..., path=原始 PATH) 解析绝对路径，第 304 至 306 行「运行器不在原始 PATH」仍拒。读数佐证当前是拒而未放宽：P1 第 122 行与 R1 的 problem 均为「命令前置 PATH，运行器身份不可信」，即 C12 的放宽尚未落地，红档性质与契约一致。完成门四类拒绝：本变更 specs/orchestration/spec.md:9「合成命令、空转命令与未声明用例一律拒绝」、01 spec:3-6、01 design:6 落四条规则号，分类冲突见 01 spec:12-14 与 01 design:8；击杀负例与 checkcov 责任在 01 design:16。登记面现状：scripts/rules.tsv:110 现只有 leaf:验证未过，四条新规则号待 01.1 入表，属实施面而非本轮缺口。

- f：round-2 的最后一条 frontier 与两条措辞观察全部闭环。其一，04 design:6 已把归档抽取源改为域任务清单（openspec/changes/archive/2026-12-06-gate-witness-transplant/changes/*/tasks.md）并断言至少抽到一条 -m unittest 命令，注明「一级 tasks.md 无 unittest 命令，不得作为唯一来源」，与 tests/test_completion.py:100 的 glob 与第 110 行的断言同款；级联检查：全变更除 round-1、round-2 历史报告外，仅 04 design:6 与 04 design:14 提到该归档抽取，无第二处仍指归档顶层 tasks.md；04 tasks.md:1 的验证命令与 04 acceptance/closure.tsv:2 的 recovery_anchor 同指 test_replay_accepts_archived_unittest_commands，正锚有转绿路径。其二，proposal.md:31 已把 [C3] 写入修改清单。其三，changes/03-verify-envelope/specs/gates/spec.md:5 已恢复「缺一判红」。三项各有行号与实跑读数，故 f 成立；六条不变量齐、frontier 空，本轮放行。
