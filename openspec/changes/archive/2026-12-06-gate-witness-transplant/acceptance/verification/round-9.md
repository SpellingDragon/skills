verifier: 独立只读验证者（≠实施者）
scope: 仓库 $HOME/.qoder/skills/openspec-multilevel-planning 的 b、e 两条不变量，只读复审
inputs: envelope-6.md 全文；scripts/runner.py 43–118、424–453、456–468；tests/test_runner.py 51–67、183–191；scripts/claims.py 104–122、167–198；/tmp/r6b-claims.log 全文；acceptance/claims.tsv 的 C1–C7 行（为核点名形态额外读，不在点名清单内）
not-given: runner.py 其余行（事件解析、计数、ASSIGN 与 BAD_CHARS 定义）；claims.py 198 行之后的还原段与绿的判定；门运行前的文件哈希；acceptance/mutations 与 red 日志；verification 下其余文件；既往根因清单
commands:
- CLAIMS_SRC=scripts bash scripts/validate.sh claims openspec/changes/gate-witness-transplant f，随接 git status --short scripts 与 scripts 下 .orig、.rej 计数 → exit 0（46 条全 PASS；.orig 与 .rej 共 0；status 仅实施面的 3 个 M 与 8 个未跟踪文件）
- grep -c 统计变异击杀、行首 FAIL、用例在测试文件中声明、非空转及 C 标签 → exit 0（7；0；7；7；C1–C7 齐全）
- python3 -m unittest tests.test_runner -v，先落盘再取尾五行以取退出码 → exit 0（Ran 10 tests，OK；forged_counts 与 dollar_path 两用例 ok）
- python3 /tmp/r6e-probe/probe.py（e 探针一与二）→ exit 0（P1a passed=1 failed=1；P1b passed=1 failed=0；P1c passed=1；P1d 拒为命令无测试运行器进程；P2a passed=1；P2b passed=1；P2b-ctl passed=0；切段三段原文保留）
- python3 /tmp/r6e-probe/probe2.py（同名干扰的分离复验）→ exit 0（Q1 passed=0 failed=1；Q2 passed=0；Q3 passed=1 failed=0；Q7 passed=0；Q8 passed=1；Q4 passed=1 failed=1 声明 False；Q5 passed=1 failed=1 声明 True）
envelope: acceptance/verification/envelope-6.md
frontier: 空
observations: 首轮 P1a、P1c 的 passed=1 初看像伪造计入，分离复验（Q1、Q2、Q3、Q7、Q8）证明前置、后置、通过、失败四面的伪造均未计入，真因是 matches 的任一段相等：点名 test_ok 与模块名同名时，同模块 test_pass 的真实通过事件被计入；由此点名类名（Q5 点名 T）或模块路径时同模块任一用例即可满足非空转与击杀且类名能过声明核对，而七条 Cn 的点名都是完整点分路径，不受影响；门的逐字还原无运行前哈希可比，仅有 .orig 与 .rej 为 0 和门后 tests.test_runner 全绿两项间接证据，其余变异目标文件未独立核对；命令 3 与所给形式只差先落盘再取尾
convergence: envelope-covered=b,e;prior-root-causes=未给定未核;frontier=0;observations=3
verdict: 放行
b：C1–C7 逐条命令与叶一致、非空转、用例在测试文件中声明、绿、红日志在档、变异击杀六项 PASS，击杀均为 failed=1，即由点名用例断言失败达成而非崩溃。
e：runner.py 109 至 113 行每段单独捕获输出、仅 kind 命中的运行器段进入事件，56 与 73 行保留每段原文；PATH 目录前缀与完整点分路径点名均 passed=1。
