verifier: 独立只读验证者（≠实施者）
scope: 只验一条：f verify 的凭据提取、轮次选取、包络判定三段读码，并以 missing 与 fixed 两夹具核对读数
inputs: verify.py 第 26 至 36、68 至 76、88 至 95、110 至 130 行；envelope.py 全文 53 行；夹具 /tmp/gwt-f-probe/missing 与 fixed；tests.test_verify
not-given: verify.py 其余行（切块、末轮取位、observations 与包络指针判红的调用点）；夹具原文；openspec 目录
commands:
- python3 -m unittest tests.test_verify -v 管道 tail -n 5 → exit 0（管道末位 tail 之码，非单测之码；Ran 6 tests，OK）
- python3 scripts/verify.py /tmp/gwt-f-probe/missing s5 → exit 1（FAIL verify:r1 不变量无凭据 b；包络五键齐全；余项 PASS）
- python3 scripts/verify.py /tmp/gwt-f-probe/fixed s5 及三条 grep → exit 0（PASS 计 21；无 FAIL 行；PASS verify:r1 不变量均有凭据 2 条）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 末轮取最大编号的取位调用点不在点名区间，仅确认 rounds_of 按编号升序返回且 glob 加 round-(\d+)\.md 只计 round-N.md；两夹具皆单轮，读数无法区分取最大与取最小；夹具原文未以 Read 查看（六次调用已满），包络列 a、b 两条系由读数推得；字段顺序无关、缺 observations 判红、包络指针判红的实现不在点名区间，仅有单测 6 条通过与输出 PASS 行；envelope.py 顶层凭据行只排除五键而 evidence() 另排除 BASE、LATEST、LEGACY 键名，排除集不对称，对 a、b 类编号无影响
convergence: envelope-covered=包络五键与凭据判定两段读码确认，两边凭据皆以编号为键、任一非空即算，fixed 读数一致;prior-root-causes=前审探针结论未复验，仅单测 6 条通过;frontier=空;observations=5 条
verdict: 部分
f：读码证据为 verify.py 第 68 至 76 行 evidence() 以编号为键、第 110 至 130 行 judge_envelope 对每条不变量查包络与报告两边凭据（or 关系）、envelope.py 第 42 至 43 行包络凭据以编号为键、第 88 至 95 行 rounds_of 升序返回；夹具读数 exit 1 报 b 无凭据、exit 0 共 21 条 PASS，与判断要点相符；未核查：末轮取位调用点、切块与字段顺序无关的实现、observations 与包络指针判红的实现、夹具原文；verdict 取部分仅因末轮取最大编号一点未能读到取位处，非发现缺陷。
