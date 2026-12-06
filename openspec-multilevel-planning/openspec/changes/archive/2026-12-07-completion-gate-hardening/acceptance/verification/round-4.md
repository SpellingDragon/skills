# round-4

verifier: 独立只读末轮验证者（≠实施者；未参与本变更 proposal、design、spec、tasks、测试与 round-1、round-2、round-3 的写作，本轮只写本文件）
scope: completion-gate-hardening 的 F 波段末轮独立验证：按 envelope-4 与派发 a 至 f 六条逐条取证，覆盖 design D1 落点与四叶勾选态、claims 十条与 C3/C12/C15/C17 修改面、F1 写面与 D4 导入清单抽查、四域逐叶锚与 sub 门、无削弱三项、F2 自测与全量测试，并收尾核验四域 closure 门
inputs: acceptance/verification/envelope-4.md；round-1.md、round-2.md、round-3.md；一级 proposal.md、design.md、tasks.md、ORCHESTRATION.md、specs/orchestration/spec.md；acceptance/claims.tsv、ledger.tsv、red/completion-day1.log、mutations 下十个补丁；01 至 04 四域 proposal、design、tasks、specs/gates/spec.md、acceptance/closure.tsv 与 derived.tsv；tests 的 test_completion、test_hardening、test_leaf_gate、test_replay、test_runner、test_verify、test_anchors；scripts 的 leaf.py、runner.py、anchors.py、verify.py、envelope.py、claims.py、closure.py、validate.sh、rules.tsv；openspec/specs/gates/spec.md
not-given: 2026-12-06 用户复核报告原件（只有 proposal 的转录）；主仓 08 域 22 条 cargo 命令现场；F3 收口的 closure 账修订记录（实测未见）；envelope-4 的冻结时刻戳（以文件内容与哈希为界）
commands:
- python3 scripts/leaf.py status openspec/changes/completion-gate-hardening → exit 0（四域各「已勾 1/1 未勾 0」；一级清单 01 至 04 行「引用域叶已全勾」）
- python3 读台账（调 leaf.read_ledger）→ exit 0（7 行 = 表头 1 + 凭据 6；exit 列 6 行全 0；末两行 2026-12-07T00:08:21 与 2026-12-07T00:08:26 是 sub 门 guard 复跑续凭据）
- bash scripts/validate.sh claims openspec/changes/completion-gate-hardening f → exit 0（62 PASS、0 FAIL、10 条「变异击杀」、8 条「命令与叶一致」）
- git -C $HOME/codes/skills diff --name-only HEAD -- ':!openspec-multilevel-planning/openspec' ':!openspec-multilevel-planning/scripts' ':!openspec-multilevel-planning/tests' ':!openspec-multilevel-planning/SKILL.md' ':!openspec-multilevel-planning/apply-orchestration.md' → exit 0（输出为空；git status --short 亦只列 openspec-multilevel-planning 下已允许路径）
- grep -nE '^(import|from) ' scripts/leaf.py scripts/anchors.py scripts/runner.py scripts/verify.py scripts/claims.py scripts/exempt.py scripts/backfill-anchors.py → exit 0（leaf.py:37 runner、:38 verdict；verify.py:29 envelope、:30 verdict；anchors.py:28-30、claims.py:26-29、exempt.py:31-32、backfill-anchors.py:28-30、runner.py:24-33 与 D4 其余各项逐条相符）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do python3 scripts/anchors.py domain openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（01.1、02.1、03.1、04.1 各一行「锚齐」）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do bash scripts/validate.sh sub openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（各 12 PASS、0 FAIL）
- python3 -m unittest tests.test_hardening -v → exit 0（Ran 8 tests，OK；h1 至 h8）
- python3 -m unittest tests.test_replay -v → exit 0（Ran 4 tests，OK）
- bash scripts/validate.sh checkcov scripts/rules.tsv → exit 0（124 PASS、0 FAIL）
- bash scripts/validate.sh selftest → exit 0（59 PASS、0 FAIL）
- python3 -m unittest discover -s tests -p 'test_*.py' → exit 0（Ran 254 tests，OK）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/$d; done → 01 exit 1（2 PASS、1 FAIL：e2e 未引用 cmd_done）、02 exit 0（3 PASS、0 FAIL）、03 exit 1（2 PASS、1 FAIL：e2e 未引用 judge_latest）、04 exit 1（2 PASS、2 FAIL：entry_file 指测试、e2e 未引用 TestReplay）
- python3 -m unittest tests.test_completion -v → exit 0（Ran 6 tests，OK；对首日红档六红的转绿对照）
- bash scripts/validate.sh verify openspec/changes/completion-gate-hardening s5 → exit 0（58 PASS、0 FAIL；本报告结构、包络哈希与 a 至 f 六条凭据均合规）
- bash scripts/validate.sh verify openspec/changes/completion-gate-hardening f → exit 1（3 项 FAIL：末轮 frontier 非空、末轮 verdict 非放行、末轮收敛未满足 frontier=open；其余 PASS）

envelope: acceptance/verification/envelope-4.md sha256=611cb313bc25f68c12e69f88607896a3686a29ce5ce3628f89b7994a1114e5e9
frontier: 非空（三条，均为四域 closure 门未收口；F3 的 DoD 未达成）
- 1 f→01-leaf-gate 的 closure 门红：bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/01-leaf-gate 得 exit 1，唯一 FAIL 为 closure:01.1 e2e 未引用 entry_symbol cmd_done。账在 changes/01-leaf-gate/acceptance/closure.tsv:2（entry_file=scripts/leaf.py、entry_symbol=cmd_done、e2e_anchor=test_leaf_done_accepts_marked_non_test_command）；用例体在 tests/test_leaf_gate.py:111-121 经 run("done", …) 调 leaf.main()，全文件 cmd_done 零命中（grep -c 为 0、exit 1）。判据在 scripts/closure.py:818-823。最小修法：e2e 用例体直接调 leaf.cmd_done，或把 entry_symbol 换到用例体确实引用的生产符号。
- 2 f→03-verify-envelope 的 closure 门红：同命令 exit 1，唯一 FAIL 为 closure:03.1 e2e 未引用 entry_symbol judge_latest。账在 changes/03-verify-envelope/acceptance/closure.tsv:2（entry_symbol=judge_latest、e2e_anchor=test_verify_accepts_hashed_envelope）；用例体 tests/test_verify.py:193-200 只调 verify.main()，judge_latest 零命中（grep -c 为 0、exit 1）。判据同上。最小修法：e2e 用例体直接调 verify.judge_latest，或把 entry_symbol 换到用例体确实引用的生产符号。
- 3 f→04-replay-suite 的 closure 门红：同命令 exit 1，两条 FAIL：closure:04.1 entry_file 指测试文件 tests/test_replay.py（判据 scripts/closure.py:770-774）与 closure:04.1 e2e 未引用 entry_symbol TestReplay（判据 :818-823）。账在 changes/04-replay-suite/acceptance/closure.tsv:2；测试文件本身不可作 entry_file，而 tests/test_replay.py:88-109 的用例体实际调用 runner.run_claim（:93、:99、:125）。最小修法：把账改指被回放的生产入口（scripts/runner.py#run_claim，用例体含 run_claim），或对纯测试叶删行并接受「无产品叶」；现状形状在判据下不可能转绿。
- 旁证：02-runner-compat 同命令 exit 0（3 PASS，含「全部账项在场」），说明 closure 口径可满足，三红是账与测试未对齐，不是判据本身不可达。
observations: 本轮十条观察，含既有观察的逐条处置
- round-3 not-given 与 round-1 观察 5（四域 closure 判红属实施后 F3 收口）处置为 frontier 1 至 3：实施后实测 01、03、04 三红、02 绿，F3 未收口；tasks.md:17-18 的 F3、F4 仍未勾。
- round-2 观察 2（C3、C9 在 f 阶段要求行命令与叶命令逐字相等）：闭环。claims f exit 0、8 条「命令与叶一致」；C9、C17 两行 leaf 为「-」，不走相等核对。
- round-2 观察 3（C17 无具名正锚）：闭环。claims.tsv:11 绑 tests.test_runner.TestRunner.test_run_claim_keeps_events_through_pipeline（tests/test_runner.py:345），变异击杀在案。
- round-2 观察 5（anchors 侧豁免无门可拦）：闭环。tests/test_anchors.py:127 的 test_anchors_accepts_classified_non_test_leaf 直接钉住「标非测试不判空转」。
- round-1 观察 3（judge_runner 签名）：落地取的是判定上移——anchors.py:127-128 在 judge_leaf 认分类，judge_runner 仍只收命令；行为与 01 spec:16-18 一致，非缺陷。
- round-2 观察 4（run_all 无独立登记行）：维持。02 spec:12-14 去 [Cn] 标签，run_all 的空事件语义由 C19 的 leaf:空转 负例（tests/test_leaf_gate.py:132）间接钉住；claims f 无悬空 id，不构成缺口。
- D4 抽查第二处偏差：design.md:40 记 leaf.py 只导入标准库与 verdict；实测 leaf.py:37 另导入 runner（kind_of、run_all、split_chain）。方向与 D2（01 依赖 02）和 design.md:35 的串行理由同向，合并序不受影响；属 S5 快照未随实现更新，登记为观察、不降 verdict。
- 台账写面：执行派发指定的 sub 门时，leaf.py guard 因 01.1、02.1 的凭据树早于当前树而复跑，各追加一条通过凭据（00:08:21、00:08:26，exit 0）；这是门的既定行为，非本轮改写，附此备查。
- 探针口径：envelope-4 限 12 条；本轮实测执行 25 条（其中 anchors、sub、closure 各按四域计 4 条，另 claims、status、git、grep、hardening、replay、checkcov、selftest、discover、completion 各 1 条，verify 自检 2 条），另若干只读 grep/sed 取行号不计。超在派发指定面本身，如实记录。
- 继承读数：round-3 的探针超预算与 review 门计数校正维持原记录，不改历史报告。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=open;observations=disposed
verdict: 不放行（a 至 e 五项有带 exit 的凭据；f 的四域 closure 三红未收口、frontier 非空，见 frontier 1 至 3）

- a：design D1 落点、四叶勾选态、台账与首日红档三项在案。proposal.md:5 记 2026-12-06 用户复核，:7-11 逐条转录五句原话，:15-21 给 T1 至 T5 探针与读数；design.md:9-14 的 D1 表落点：T1 与 T1′→01.1、T2 与 T3→02.1、T4→03.1、T5→04.1，T1′ 由 proposal.md:26 的分类裁决派生、追得到出处。四域 tasks.md:1 的叶行均为 [x]（01 至 04 各一叶），leaf status exit 0 读四域「已勾 1/1 未勾 0」、一级清单 01 至 04 行「引用域叶已全勾」。台账 7 行 = 表头 1 加凭据 6，exit 列六行全 0（4 条实施时凭据加 2 条 guard 复跑，见 observations）。首日红档 completion-day1.log 共 84 行，FAIL 头在第 9、18、27、35、43、51 行，末两行为 Ran 6 tests 与 FAILED (failures=6)；转绿对照：tests.test_completion 现 exit 0、6 条 OK。

- a 的读数旁证：proposal.md:8 的「归档里 22 条 cargo 命令」在本仓归档内仍为 0 条，02 proposal.md:12 把现场指向主仓 08 域，未给；不影响「有原话、有读数、有落点」三项，与 round-1 至 round-3 的记法一致。

- b：claims 十条登记与四个修改面齐。claims.tsv:2-11 共十行（C19、C20、C21、C22、C23、C3、C9、C12、C15、C17），state 全 green，leaf、test、command、red_log、mutation 齐；claims f exit 0，62 PASS、0 FAIL，十条「变异击杀」各 failed=1，变异补丁目标全在 scripts（mutations 下十个补丁的 +++ 行），不触 tests。修改场景与测试：C3 新语义在 03 spec:3-5（第 5 行「校验报告所记的 sha256 内容绑定」），测试 tests/test_verify.py:193 与 :202；C12 在 02 spec:3-6，测试 tests/test_runner.py:70 与 :88（负向断言伪造运行器不执行、passed/failed=(1,0)）；C15 在 01 spec:16-18，测试 tests/test_leaf_gate.py:132；C17 在 02 spec:16-19，测试 tests/test_runner.py:345。新契约 C19、C21、C22、C23 各有场景与正负锚：01 spec:3-14、02 spec:8-10、03 spec:7-9、04 spec:3-5。

- c：F1 零越界成立，D4 抽查一处相符一处偏差。F1：git diff 以五条排除路径过滤后输出为空（exit 0），git status --short 亦只列 openspec-multilevel-planning 下的 openspec、scripts、tests 与 apply-orchestration.md。D4（design.md:40）抽查两处：verify.py 导入 envelope 与 verdict（verify.py:29-30）与清单逐字相符；leaf.py 清单记「标准库与 verdict」，实测 leaf.py:37 另导入 runner、:38 verdict，差 runner 一项。依赖与波次无环：design.md:20-23 的域依赖为 02 无、01 等 02、03 等 01、04 等三者，tasks.md:1 立「波次=汇报分组，解锁=依赖入 main」，mermaid 的 W0 至 W4 单向；偏差项与 design.md:35 的串行理由同向，不构成未申报依赖（见 observations）。

- d：四域逐叶锚与 sub 门全绿，两门同认与分类冲突齐备。anchors.py domain 四域各 exit 0（01.1、02.1、03.1、04.1 各一行「锚齐」）；validate.sh sub 四域各 exit 0、各 12 PASS 0 FAIL（含逐叶 anchors 判与「已勾叶无台账凭据」判）。两门同认：leaf.py:94-96 的 is_non_test 与 :257 的分类路径、anchors.py:127-128 的跳过空转判；tests/test_anchors.py:127 直接钉住「标非测试不判空转」。分类冲突必拒：leaf.py:167-168 判 leaf:分类冲突，rules.tsv:119 登记，负例 tests/test_leaf_gate.py:143-153。

- e：无削弱三项成立。伪造运行器：test_hardening 的 h5（tests/test_hardening.py:94-109）断言 PATH 前置下 problem 为空、passed/failed=(1,0)、假运行器标记文件不存在；tests/test_replay.py:111-129 的负向对照同断言。完成门四类拒绝：leaf.py:146-173 的判定次序与 rules.tsv:116-119 四条规则（判定不可核、空转、用例未声明、分类冲突）一一对应，负例分别在 tests/test_leaf_gate.py:156、:132、同文件 undeclared 用例、:143。checkcov scripts/rules.tsv exit 0、124 PASS 0 FAIL；test_hardening exit 0、8 条 OK；test_replay exit 0、4 条 OK。

- f：前三轮 frontier 已闭、F2 全绿；四域 closure 三红未收口。round-3 的放行记录在案（round-3.md:26 与 :8-15），前三轮 frontier 无遗留；F2 读数：selftest exit 0、59 PASS 0 FAIL，discover exit 0、Ran 254 tests OK。closure 读数：01 exit 1、02 exit 0、03 exit 1、04 exit 1；三红的完整判据、账行与最小修法见 frontier 1 至 3，旁证 02 绿说明口径可满足。因此 f 不成立：F3 的 DoD（tasks.md:17 要求 closure 通过）未达成，verdict 降为不放行；verify f 因 frontier 非空与 verdict 非放行按设计判红，读数见 commands 末行。
