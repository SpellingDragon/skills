verifier: 独立只读验证者（≠实施者）
scope: 仅四条：b 八条 claims 收尾门三项；c 01-gates closure 与逐叶锚；e 运行器进程事件归属、PATH 前缀赋值、完整点分路径点名；j 点名匹配收窄
inputs: runner.py 97-118 与 456-468；tests/test_runner.py 194-215；claims.tsv 八行；tasks.md 01.3 行；mutations/C8.diff；claims.py 104-122 与 167-214
not-given: envelope-7.md 正文（禁读，未读）；此前根因清单；e 中 PATH 项与 vitest/pytest/cargo/go 的既有覆盖证据
commands:
- claims 门（照抄）→ exit 0（PASS 52，FAIL 0，变异击杀 8，C8 六项全 PASS 且击杀 failed=1；scripts 哈希前后同为 960489e0；无 .orig/.rej）
- python3 -m unittest tests.test_runner -v → exit 0（Ran 12 tests，OK）
- anchors 逐叶 → exit 0（01.1 至 01.6 六行 PASS）；closure → exit 0（PASS 3：leaf_id 唯一、产品叶覆盖 6、全部账项在场；FAIL 行 0）
- 探针（/tmp 两棵复制树）→ exit 0（打 C8 后两条新回归均 FAIL、其余三条 ok，整条命令 failures=2；未打补丁树直接调用 run_claim：只跑 tests.test_ok.T.test_other 点名 test_ok 得 passed=0 failed=0）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: closure 调用整体 exit 1 仅来自末尾 grep '^FAIL' 零匹配，门本身 exit 0；门的 failed=1 只计被点名用例自身事件，故 C8 击杀对应的是 ignores_sibling 一条变红，与探针一致；自建撞名夹具（类名 collide 与点名相同、他类同名方法 m2）下 passed/failed 均为 0，完整路径与末段名命中为 1/0；PATH=目录:$PATH 前缀加完整路径或末段名均得 1/0；仓库 git status 哈希前后同为 ebd57eb9，未改动；claims.py 181 行用已弃用的 tempfile.mktemp，不影响还原正确性
convergence: envelope-covered=4/4;prior-root-causes=未给出;frontier=0;observations=5
verdict: 放行
b：八行 C1 至 C8 的非空转、声明、击杀三项逐条 PASS；C8 打到 /tmp 复制树后只有两条新回归变红，其余三条仍绿
c：closure 对 01-gates exit 0 且三条 PASS；anchors 01.1 至 01.6 六叶全绿
e：run_chain 第 109 行逐进程 capture_output，第 113 行只把带运行器种类的那一个进程的输出留给判定，多个运行器进程即报错；PATH 前缀与完整点分路径探针均为 1/0
j：matches 第 459 行只认完整路径相等或末段相等；同名模块的兄弟用例、点名类名、同名类、他类同名方法均不计入
