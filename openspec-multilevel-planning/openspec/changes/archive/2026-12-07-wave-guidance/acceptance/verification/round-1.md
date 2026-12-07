# round-1（wave-guidance，S5 独立语义审查）

verifier: S5 独立语义审查者（独立只读子代理，≠实施者，未参与本变更任何写作）
scope: wave-guidance 四件套与三域四件套、tests/test_wave_direct.py、acceptance/claims.tsv、acceptance/red/wave-day1.log、scripts/validate.sh 的 wave 分派；只读，唯一写面为本报告。未查：wave.py 与 leaf.py 的实现（wave.py 尚不存在）、运行时行为与 selftest 全量回归（其预期红已如实记录）。
inputs: proposal.md、design.md、tasks.md、specs/orchestration/spec.md；changes/01-wave-core、02-hooks、03-docs 各自 proposal/design/specs/tasks；acceptance/verification/envelope-1.md；tests/test_wave_direct.py；acceptance/claims.tsv；ORCHESTRATION.md。
not-given: 未提供上轮报告、未提供 Ω 的假设与实现代码，按包络只读当前产物。
envelope: acceptance/verification/envelope-1.md sha256=e531790ec99466b634b950812c6bdc32c9ffb2b3785ff6cdc87620d1fee2983a

## 逐条不变量证据

- a: proposal.md:15–17 三症状行（N1 无就绪集/宽度可查→01.1、N2 回报时刻无自动提示→02.1、N3 文档未接线→03.1）与 design.md:7–9 的 D1 三行同名同落点，逐条对齐无缺口；探针现状复核：SKILL.md:77–89 的 ⚙ 代码栏无 wave 行、apply-orchestration.md 全文无 wave（grep 零命中 exit 1），bash scripts/validate.sh wave 当前 exit 2（scripts/wave.py 未实现，分派已在 :654–656 接线），首日红档 wave-day1.log:1–4 四锚全红且 :48–49 记 done 输出仅 PASS 行。
- b: 严格语法四处一致。01-wave-core/design.md:6 定义叶行前置 ⇥ 01.1∧02.1、可选域前缀、叶号以 ∧ 连接、其他形态即叶前置不可解析；:7 定义 D2 依赖列为 无 / NN-域 / NN-域#叶号、以「、」分隔；01-wave-core/specs/gates/spec.md:4 与 :8–9 引用同一严格语法并点名两类不可解析；01-wave-core/tasks.md:1 叶行按严格语法计算并把两类负例写入 rules.tsv；tests/test_wave_direct.py:29–30 夹具用 ⇥ 1.1 与 ⇥ 1.1∧1.2，:89 与 :95 给出 D2 与叶行两类负例。对照 [C24]–[C26]：01 spec:3/7/11 三场景挂 [C24]，02 spec:3/7 两场景挂 [C25]，03 spec:3 场景挂 [C26]；design.md:45–47 三条约束逐条同文；claims.tsv:2–4 的 leaf 分别为 01-wave-core#01.1、02-hooks#02.1、03-docs#03.1（claims s5：pending→叶引用在场 exit 0）。
- c: 依赖按声明与导入面核对。02-hooks/proposal.md:5 与 02-hooks/design.md:5 声明依赖 01 的 wave.summary，design.md:34 记导入关系（wave 导入 leaf 与 verdict；leaf 导入 wave 与 runner/verdict）；03-docs/proposal.md:5 声明依赖 01 与 02，但 03-docs/design.md:7–8 的接线测试只读 SKILL.md 与 apply-orchestration.md 文本，不导入 01/02，故 03 的串行成立理由是文档描述最终行为而非导入闭包。写面按 design.md:33 互不相交：01=scripts/wave.py+tests/test_wave.py+scripts/rules.tsv，02=scripts/leaf.py+tests/test_wave_hooks.py，03=SKILL.md+apply-orchestration.md+tests/test_docs_wiring.py，Ω=scripts/validate.sh+tests/test_wave_direct.py；git status 仅两处预存 M 与两处 ??，未见本轮新增写面。validate.sh 的 wave 分派已接线（:654–656 调 wave.py），consumer 记号在场。
- d: 三域 sub 与 anchors 逐域成立：sub 01-wave-core=0、sub 02-hooks=0、sub 03-docs=0；anchors 01-wave-core=0、anchors 02-hooks=0、anchors 03-docs=0。01.1/02.1/03.1 均报锚齐，消费者锚 scripts/validate.sh#wave.py 解析成功（validate.sh:656 含字面 wave.py），修复后三锚可成立的前置仅为 wave.py 落地且接线不被移走。
- e: 无语法换推进的捷径。02-hooks/design.md:7 明写提示只在 done 成功路径追加、done 失败路径不追加；01-wave-core/design.md:6–7 明写两类不可解析即 wave:叶前置不可解析与 wave:域依赖不可解析，:10 记入 rules.tsv 并各配击杀负例；02-hooks/design.md:5 对解析不可用只发 WARN wave:原因（warn 级，不改变退出码与凭据），不存在静默当无前置的路径。W1–W4 与口径对应：W1（test_wave_direct.py:70–84）对应就绪集/宽度/DISPATCH 的 DAG 演进；W2（:86–99）对应两类具名不可解析且 exit≠0；W3（:101–110）对应 done 成功 HINT 与 status 的 WAVE 摘要；W4（:112–121）对应全完「无就绪叶」且零 DISPATCH。缺口：done 失败路径不追加提示、解析失败仅 WARN 两条口径无具名锚（见观察 2），不构成对 warn 级与判名报错口径的削弱。

## 结构性读数（非不变量探针）

- 首日红档在档且四条红：acceptance/red/wave-day1.log:1–4 为 W1 ERROR、W2 ERROR、W3 FAIL、W4 ERROR；复核 python3 -m unittest tests.test_wave_direct -v 得 exit 1（Ran 4，FAILED failures=1 errors=3），四锚仍红，与存档一致。
- selftest 预期红：bash scripts/validate.sh selftest 得 exit 1（59 PASS；唯一 FAIL 为 selftest:unittest发现式钩子，其内含上述四锚 1F/3E，Ran 259 tests）。按派发说明，S5 阶段属预期，不据此挂 blocker。
- wave 命令实现前态：bash scripts/validate.sh wave openspec/changes/wave-guidance 得 exit 2（python3 打不开 scripts/wave.py），与 01.1 未实施一致。

## 机判命令与读数

commands:
- grep -n 'N1\|N2\|N3' openspec/changes/wave-guidance/proposal.md openspec/changes/wave-guidance/design.md → exit 0（proposal:15–17 与 design:7–9 六行，落点均 01.1/02.1/03.1）
- grep -n '⇥\|严格语法\|域依赖' openspec/changes/wave-guidance/changes/01-wave-core/design.md openspec/changes/wave-guidance/changes/01-wave-core/specs/gates/spec.md openspec/changes/wave-guidance/changes/01-wave-core/tasks.md tests/test_wave_direct.py → exit 0（design:6–8/10、spec:4/8–9、tasks:1、fixture:29–30/93/95，语法同名同形）
- grep -rn '\[C2[456]\]' openspec/changes/wave-guidance → exit 0（01 spec:C24×3、02 spec:C25×2、03 spec:C26×1、design:45–47、proposal:33 仅列 C24/C25）
- git status --short; grep -n '导入关系\|wave.summary\|依赖：' openspec/changes/wave-guidance/design.md openspec/changes/wave-guidance/changes/01-wave-core/proposal.md openspec/changes/wave-guidance/changes/02-hooks/proposal.md openspec/changes/wave-guidance/changes/02-hooks/design.md openspec/changes/wave-guidance/changes/03-docs/proposal.md → exit 0（status 仅预存两 M 与两 ??；design:15/34、01 proposal:5/7、02 proposal:5、02 design:5、03 proposal:5）
- grep -n 'wave' scripts/validate.sh → exit 0（:654–656 分派，:656 调 wave.py）
- bad=0; for d in 01-wave-core 02-hooks 03-docs; do bash scripts/validate.sh sub openspec/changes/wave-guidance/changes/$d >/dev/null 2>&1; s=$?; python3 scripts/anchors.py domain openspec/changes/wave-guidance/changes/$d >/dev/null 2>&1; a=$?; echo "sub $d=$s anchors $d=$a"; [ $s -eq 0 ] && [ $a -eq 0 ] || bad=1; done; [ $bad -eq 0 ] → exit 0（sub/anchors 三域六读数全 0）
- bash scripts/validate.sh top openspec/changes/wave-guidance >/dev/null; t=$?; bash scripts/validate.sh orch openspec/changes/wave-guidance >/dev/null; o=$?; bash scripts/validate.sh review openspec/changes/wave-guidance >/dev/null; r=$?; bash scripts/validate.sh claims openspec/changes/wave-guidance s5 >/dev/null; c=$?; echo "top=$t orch=$o review=$r claims=$c"; [ $t -eq 0 ] && [ $o -eq 0 ] && [ $r -eq 0 ] && [ $c -eq 0 ] → exit 0（top=0 orch=0 review=0 claims=0）
- bash scripts/validate.sh verify openspec/changes/wave-guidance s5 → exit 0（本报告结构、包络指针与内容哈希、a–e 五条凭据、observations 与 convergence 均 PASS）

## 结论

frontier: 空
observations: 七条观察，均不改变五条不变量的待验结论，逐条给出处置。
- 观察 1（b，解析域未写死）：01-wave-core/design.md:6 示例 ⇥ 01.1∧02.1 与本变更叶号（01.1、02.1 分属不同域）同形，夹具却用同域 1.1；可选域前缀暗示裸叶号默认同域，但无测试区分，且 ⇥ 域#叶 与 D2 域#叶 两种合法正例均未覆盖。处置：01.1 在口径补一句解析域，并补两类正例测试；不影响 S5 的四处一致性结论。
- 观察 2（b/e，具名锚缺口）：02-hooks/design.md:7 的 done 失败路径不追加提示、:5 的解析失败仅 WARN 且不改退出码，两条口径无具名测试；02 tasks:1 的负锚只覆盖全完不出提示，02 spec 无 status 场景（设计有 status WAVE、task 有 status 正锚）。处置：02.1 补具名负例（failure 路径无 HINT、不可解析 WARN 且 exit 0）与 status 场景，由 Ω 入台账。
- 观察 3（c，模块导入互引）：design.md:34 同时写 wave 导入 leaf、leaf 导入 wave；若两处都在模块顶层，leaf done 入口会触发循环导入。处置：02.1 在 cmd_done/cmd_status 内延迟导入 wave，并在 design 注一句。
- 观察 4（c，03 串行理由）：03 的接线测试读文档文本，不导入 01/02；design.md:29「按导入闭包串行」对 03 不成立，实际理由是文档须描述最终行为。处置：保留串行，措辞按实际理由落 03.1 或 design 勘误。
- 观察 5（c，写面句自纠）：design.md:33「scripts/validate.sh? 不——validate.sh 归 Ω」为自纠形态；写面实际不相交，但句子应清理。另 validate.sh:694 用法行未列 wave。处置：Ω 落 validate.sh 时补用法行，D4 措辞就近勘误。
- 观察 6（结构性，红档绑定）：首日红档无日期与提交绑定，ORCHESTRATION.md:20–21 只有 S1/S2，无 W0 红档采证条目；claims.py 的 f 阶段要求红日志来源由台账标注。处置：Ω 在 W0/W1 入 main 时补台账条目（时间、命令、exit、四锚读数）。
- 观察 7（b，proposal 措辞）：proposal.md:33 能力面只列 [C24] 与 [C25]，[C26] 仅见 design/specs/claims；proposal.md:28「叶行 ⇥ 01.1∧02.1 的严格子集」与 design 的「严格语法」不同调。机判 claims 双向闭合已绿，属措辞。处置：01.1 前勘误或由 Ω 记录不改。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
