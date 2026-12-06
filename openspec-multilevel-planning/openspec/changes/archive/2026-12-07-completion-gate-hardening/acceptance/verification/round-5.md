# round-5

verifier: 独立只读末微复审者（≠实施者；未参与本变更的 proposal、design、spec、tasks、测试、脚本与 round-1 至 round-4 的写作，本轮只写本文件）
scope: completion-gate-hardening 的 F 波段末微复审，按 envelope-5 六条不变量逐条取证：f 收窄为 round-4 的 01、03、04 三条 closure frontier 闭环与四域 closure 全绿，并逐条核对三处 closure 账修正的字面引用与 design D4 的 leaf.py 到 runner 补记；a 至 e 抽查为首日症状五句原话与探针读数、四叶勾选态、claims 十条与变异击杀、F1 写面与 D4 导入清单、四域逐叶锚与 sub 门、两门同认与分类冲突必拒、无削弱三项与 checkcov，以及 F2 自测与全量 discover
inputs: acceptance/verification/envelope-5.md；round-4.md（frontier 原文）、round-1.md 至 round-3.md；一级 proposal.md、design.md、tasks.md、ORCHESTRATION.md、specs/orchestration/spec.md；acceptance/claims.tsv、ledger.tsv；01 至 04 四域 proposal、design、tasks、specs/gates/spec.md、acceptance/closure.tsv 与 derived.tsv；tests 的 test_completion、test_hardening、test_leaf_gate、test_replay、test_runner、test_verify、test_anchors、test_symptom、test_registry_flow；scripts 的 leaf.py、closure.py、runner.py、anchors.py、verify.py、envelope.py、claims.py、validate.sh、rules.tsv；openspec/specs/gates/spec.md
not-given: 主仓 08 域 22 条 cargo 命令现场；F4 归档的 run-id 核对结果（ORCHESTRATION.md:30 记须用户明示）；round-4 与本轮之间的中间工作树快照（以文件 mtime 与 git 树对象 7de9d16 为界）；envelope-5 的冻结派发时刻（以文件内容哈希为界）
commands:
- bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/01-leaf-gate → exit 0（3 PASS、0 FAIL：叶号唯一、产品叶覆盖 1、全部账项在场）
- bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/02-runner-compat → exit 0（3 PASS、0 FAIL：叶号唯一、无产品 Go 叶、全部账项在场）
- bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/03-verify-envelope → exit 0（3 PASS、0 FAIL：叶号唯一、产品叶覆盖 1、全部账项在场）
- bash scripts/validate.sh closure openspec/changes/completion-gate-hardening/changes/04-replay-suite → exit 0（3 PASS、0 FAIL：叶号唯一、无产品 Go 叶、全部账项在场）
- bash scripts/validate.sh claims openspec/changes/completion-gate-hardening f → exit 0（62 PASS、0 FAIL、10 条「变异击杀」、8 条「命令与叶一致」）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do bash scripts/validate.sh sub openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（各 12 PASS、0 FAIL）
- for d in 01-leaf-gate 02-runner-compat 03-verify-envelope 04-replay-suite; do python3 scripts/anchors.py domain openspec/changes/completion-gate-hardening/changes/$d; done → exit 0 ×4（01.1、02.1、03.1、04.1 各一行「锚齐」）
- bash scripts/validate.sh checkcov scripts/rules.tsv → exit 0（124 PASS、0 FAIL）
- python3 -m unittest tests.test_hardening -v → exit 0（Ran 8 tests、OK）
- python3 -m unittest tests.test_replay -v → exit 0（Ran 4 tests、OK）
- bash scripts/validate.sh selftest → exit 0（59 PASS、0 FAIL）
- python3 -m unittest discover -s tests -p 'test_*.py' → exit 0（Ran 254 tests、OK）
- python3 scripts/leaf.py status openspec/changes/completion-gate-hardening → exit 0（四域各「已勾 1/1 未勾 0」；一级清单 01 至 04 行「引用域叶已全勾」）
- test -z "$(git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md')" → exit 0（输出为空；基线 HEAD 8bd49ac）
- python3 -c "import sys; sys.path.insert(0,'scripts'); import leaf; print(leaf.tree_hash('.'))" → exit 0（7de9d16ff140ede1bb716821b71dd0027a758c51，与台账第 4 至 7 行同值）
- bash scripts/validate.sh verify openspec/changes/completion-gate-hardening s5 → exit 0（70 PASS、0 FAIL；含 round-5 结构、包络哈希与 a 至 f 凭据）
- bash scripts/validate.sh verify openspec/changes/completion-gate-hardening f → exit 0（73 PASS、0 FAIL；末轮 frontier 空、verdict 放行、收敛四值满足）

envelope: acceptance/verification/envelope-5.md sha256=75cab2d197344e857127c8db4bfd48143e4f4fb64675302a40c3d6db086e0c89
frontier: 空
（round-4 的三条 closure frontier 逐条闭环，证据见文末 f 段；本轮未见新的 blocker。）
observations: 本轮六条观察：账目单改的实证、entry_symbol 口径的语义旁证、04 域分类口径、台账与清单状态、探针超预算、包络冻结时点
- ① 账目单改实证：closure.tsv 三处与 design.md 的 mtime 均为 2026-12-07T00:13:00（envelope-5 为 00:13:06），tests 与 scripts 无本轮内容变更——当前树对象 7de9d16ff140ede1bb716821b71dd0027a758c51 与台账第 4 至 7 行（23:48 起）相同，四域 sub 触发的 guard 复跑未追写任何新凭据。leaf.py、verify.py 的 mtime（00:13:46、00:13:48）晚于账目，但树对象不变，属保内容写入，未扩写面。
- ② entry_symbol 语义旁证：03.1 取 main（verify.py:280 的 CLI 入口）而非 judge_latest，01.1 取 command_of（leaf.py:84 的分类解析）而非 cmd_done。两者都是用例体真实直调的生产符号，落在 round-4 frontier 给的第二条最小修法与本轮冻结包络内；closure.py:823 只判字面引用，语义覆盖由 failure/recovery 锚（03 的 test_verify_rejects_envelope_hash_mismatch、01 的 test_leaf_done_rejects_non_test_command_without_marker）与叶行五条用例承担。判据本身本轮未改（closure.py mtime 2026-12-06T21:59:36）。
- ③ 04 域分类：product_go_leaf 认 04 为「无产品 Go 叶」（任务行只涉 tests 与 validate.sh），故 closure 输出「无产品 Go 叶」；但 04.1 的 closure 行仍按行级判据全过，指向生产入口 scripts/runner.py#run_claim。「Go」是判据的既有措辞，与 Python 仓无关。
- ④ 台账与清单状态：tasks.md:15-18 的 F1 至 F4 仍未勾。F3 的三项读数已可取得（claims f exit 0、四域 closure exit 0、verify f 本报告落盘后复跑 exit 0）；勾选与 F4 归档属 Ω 写面（ORCHESTRATION.md:30 记 F4 须用户明示）。ORCHESTRATION.md 末条（:30）为 F 波段开工，本轮账目修正未追加登记，登记亦属 Ω。
- ⑤ 探针口径：envelope-5 限 8 条；本轮实测 23 条（closure、anchors、sub 各按四域计 4 条，claims、checkcov、selftest、discover、test_hardening、test_replay、leaf status、F1 命令、树哈希各 1 条，verify s5 与 f 各 1 条），另若干只读 grep、stat、git 与文件读取取行号不计。超在派发逐项点名的面本身，如实记录。
- ⑥ 包络冻结时点：envelope-5.md 的 mtime（00:13:06）晚于 round-4.md（00:12:21）；以文件内容哈希为绑定基准，本轮实算 75cab2d197344e857127c8db4bfd48143e4f4fb64675302a40c3d6db086e0c89 与指针逐字一致。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
（六条不变量均有带 exit 的凭据，frontier 空；a 至 f 的逐条证据见下。）

- a：五条症状各有原话、探针读数与落点叶，四叶已勾。proposal.md:7-11 逐条转录五句用户原话；:17-21 五条探针读数（T1 exit 0、已勾、台账留通过凭据，T2 problem=命令前置 PATH、运行器身份不可信，T3 declared=False，T4 包络无内容绑定，T5 119 条降级全红不证明合法命令可过）。design.md:9-14 的 D1 表落点：T1 与 T1′→01.1、T2 与 T3→02.1、T4→03.1、T5→04.1。四域 tasks.md:1 的叶行均 [x]；python3 scripts/leaf.py status 复跑四域各「已勾 1/1 未勾 0」、一级清单 01 至 04 行「引用域叶已全勾」。

- b：claims 十条登记与修改面齐、变异击杀在案。claims.tsv:2-11 共十行（C19、C20、C21、C22、C23、C3、C9、C12、C15、C17），state 全 green，leaf、test、command、red_log、mutation 齐；claims f exit 0，62 PASS、0 FAIL，十条「变异击杀」各 failed=1，8 条「命令与叶一致」。修改场景与测试：C3 在 03 spec:3-5（:5 记 sha256 内容绑定）、测试 tests/test_verify.py:193 与 :202；C12 在 02 spec:3-6、测试 tests/test_runner.py:70 与 :88；C15 在 01 spec:16-18、测试 tests/test_leaf_gate.py:132；C17 在 02 spec:16-19、测试 tests/test_runner.py:345。新契约 C19、C21、C22、C23 各有场景与正负锚：01 spec:3-14、02 spec:8-10、03 spec:7-9、04 spec:3-5。

- c：F1 零越界成立，D4 导入清单本轮补记后与 grep 一致。F1：基线 HEAD 8bd49ac，任务行命令原样复跑 exit 0、输出为空，写面限于 openspec、scripts、tests 与 SKILL.md、apply-orchestration.md。D4（design.md:40）现记「leaf.py 导入标准库、verdict 与 runner（完成后落实）」，与 grep 逐条相符：leaf.py:29-33 标准库、:37 runner（kind_of、run_all、split_chain）、:38 verdict；其余六项同验——anchors.py:28-30、runner.py:24-33 只导入标准库、verify.py:29-30、claims.py:26-29、exempt.py:31-32、backfill-anchors.py:28-30。写面外的 Ω 夹具修正在 ORCHESTRATION.md:27-28 具名登记（断言未动：test_registry_flow 与 validate.sh 的 selftest_leaf 改标分类、test_hardening 与 test_symptom 补 sha256 绑定）。

- d：四域逐叶锚、sub 门与 closure 门全绿，两门同认与分类冲突必拒齐备。python3 scripts/anchors.py domain 四域各 exit 0（01.1、02.1、03.1、04.1 各一行「锚齐」）；bash scripts/validate.sh sub 四域各 exit 0、各 12 PASS 0 FAIL（含 anchors 判与「已勾叶无台账凭据」判）；closure 四域各 exit 0（见 commands 前四行）。两门同认：anchors.py:28 从 leaf 导入 is_non_test，tests/test_anchors.py:127-128 的 test_anchors_accepts_classified_non_test_leaf 直接钉住「标非测试不判空转」。分类冲突必拒：leaf.py:167-168 判 leaf:分类冲突，rules.tsv:119 登记，负例 tests/test_leaf_gate.py:143-153。

- e：无削弱三项成立。伪造运行器：tests/test_hardening.py:94-111 的 h5 断言 PATH 前置下 problem 为空、passed/failed=(1,0)、假运行器标记文件不存在，伪造 FAIL 不采信；tests/test_replay.py:111-129 的负向对照同断言。完成门四类拒绝：leaf.py:146-172 的判定次序与 rules.tsv:116-119 四条规则（判定不可核、空转、用例未声明、分类冲突）一一对应，负例分别在 tests/test_leaf_gate.py:156、:132、undeclared 用例、:143。checkcov scripts/rules.tsv exit 0、124 PASS 0 FAIL；test_hardening exit 0、Ran 8 tests OK；test_replay exit 0、Ran 4 tests OK。

- f：round-4 三条 closure frontier 全部闭环，四域 closure 全绿。01-leaf-gate exit 0（账在 closure.tsv:2：entry_file scripts/leaf.py、entry_symbol command_of、e2e_anchor test_leaf_command_of_tells_the_two_marks_apart；command_of 声明于 leaf.py:84，用例体 tests/test_leaf_gate.py:90-97 于 :93、:94、:97 直调 leaf.command_of——round-4 的「e2e 未引用 cmd_done」已消）。03-verify-envelope exit 0（closure.tsv:2：entry_symbol main；main 声明于 verify.py:280，用例体 tests/test_verify.py:193-200 于 :198 调 verify.main()——round-4 的「e2e 未引用 judge_latest」已消）。04-replay-suite exit 0（closure.tsv:2：entry_file scripts/runner.py、entry_symbol run_claim；run_claim 声明于 runner.py:683，用例体 tests/test_replay.py:88-109 于 :93、:99 调 runner.run_claim——round-4 的「entry_file 指测试」「e2e 未引用 TestReplay」两红已消）。判据三条在本轮未改（closure.py:774 入口指测试、:784 入口符号未声明、:823 e2e 未引用；文件 mtime 2026-12-06T21:59:36）。design D4 已补 leaf.py 到 runner（design.md:40），与 leaf.py:37 相符。02-runner-compat 维持 exit 0（3 PASS），f 成立。
