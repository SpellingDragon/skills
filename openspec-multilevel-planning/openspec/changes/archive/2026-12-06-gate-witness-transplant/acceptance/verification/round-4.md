verifier: 独立只读验证者（≠实施者）
scope: 仅包络 r3 的不变量 g 三子句：claims 对无验证命令叶行判红、登记命令夹带内容判须逐字相等、runner.events 以末尾汇总为权威
inputs: envelope-3.md；scripts/claims.py 第 97 至 111 行；scripts/runner.py 第 21 至 22 与 91 至 115 行；scripts/leaf.py 的 command_of；tests/test_wiring.py；tests/test_runner.py；夹具 /tmp/r3-g-noverify、r3-g-superset、r3-g-exact；探针 /tmp/r3-probe-events.py
not-given: acceptance/verification 下除 envelope-3.md 外的文件；不变量 b、h；后缀加内容的专用夹具；pytest 与 go 运行器事件流
commands:
- cd /tmp/r3-g-noverify/repo && CLAIMS_SRC=/tmp/r3-g-noverify/repo/src /usr/bin/python3 ~/.qoder/skills/openspec-multilevel-planning/scripts/claims.py /tmp/r3-g-noverify/repo/openspec/changes/demo f → exit 1（FAIL claims:C1 叶行无验证命令，无从核对一致性；其余 9 行 PASS）
- cd /tmp/r3-g-superset/repo && CLAIMS_SRC=/tmp/r3-g-superset/repo/src /usr/bin/python3 ~/.qoder/skills/openspec-multilevel-planning/scripts/claims.py /tmp/r3-g-superset/repo/openspec/changes/demo f → exit 1（FAIL claims:C1 命令与叶验证命令不一致（须逐字相等）；其余 9 行 PASS）
- cd /tmp/r3-g-exact/repo && CLAIMS_SRC=/tmp/r3-g-exact/repo/src /usr/bin/python3 ~/.qoder/skills/openspec-multilevel-planning/scripts/claims.py /tmp/r3-g-exact/repo/openspec/changes/demo f → exit 0（PASS claims:C1 命令与叶一致；10 行全 PASS）
- cd ~/.qoder/skills/openspec-multilevel-planning && python3 /tmp/r3-probe-events.py → exit 0（probe-1 警告正文夹独占 ok 且末尾 FAIL: test_x，得 [('tests.t.T.test_x', False)]；probe-2 普通 ok 行得 [('tests.t.T.test_y', True)]）
- python3 -m unittest tests.test_wiring tests.test_runner 2>&1 | tail -n 4 → exit 0（Ran 4 tests in 1.058s，OK；退出码取自 pipestatus，tail 管道本身恒为 0）
audit-envelope: changed=01-gates 的 tasks.md（01.1、01.3、01.6 锚与命令）、design.md（叶形行定义、分支与负锚对应）、closure.tsv 的 01.3 行，scripts/claims.py，scripts/runner.py，tests/test_wiring.py，tests/test_runner.py;invariants=g（本轮唯一受派，b、h 不在本次范围）；exclusions=a、c、d、e、f 前两轮已取证不重验，未落地五模块内部实现，归档变更，在飞变更 unsupported-engines;probe-budget=每条不变量至多 3 探针，命令至多 8 条，本轮用 5 条；stop=三条不变量各有带 exit 的凭据，blocker 逐条挂不变量与最小反例，observations 逐条列明
frontier: 空
observations: 三夹具两两 diff 仅 claims.tsv 的 command 栏与 01-dom/tasks.md 叶行有无验证命令不同（另有 tests 下 pyc 二进制差异，属路径内嵌），判定由 claims.py 第 105 至 109 行的通用串比较导出而非写死；exact 夹具叶行带正负锚面注而登记命令为裸命令仍判一致，面注经 command_of 截除不入逐字比较；superset 除一致性一行外全 PASS，无此检查则夹带 echo pre 的登记命令会 exit 0；events 第 100 行把末尾 FAIL 或 ERROR 汇总里的用例名记入 failed 集，第 115 行把已记 ok 者翻为 False；无验证命令与不一致两例判 FAIL 后不中断，后续行照常输出；后缀加内容无专用夹具，仅由不等比较无方向性推得，未实测；执行前后仓库 git status 一致（5 行无变）；/usr/bin/python3 为 3.9.6，PATH 上 python3 为 3.12.8
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
g 证据：无验证命令判红 exit 1、前缀夹带判须逐字相等 exit 1、逐字相等 exit 0、events 探针两例符合、4 条回归 OK exit 0，五条命令皆有 exit 读数。
未核查：登记命令在叶命令之后加内容的一侧未单独取证，属源码推断；不变量 b、h 未验；pytest 与 go 事件流未适配（runner.py 第 160 行）不在范围。
