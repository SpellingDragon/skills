verifier: 独立只读验证者（≠实施者）
scope: 变更 gate-witness-transplant 的两条待处置——a 症状测试现在全绿且现行文本对基线 c371c66 脚本三条全红；d claims 叶行一致性四个分支各有回归钉住
inputs: tests/test_symptom.py 全文；tests/test_wiring.py 第 19 至 68 行；scripts/claims.py 第 104 至 116 行；acceptance/red/symptom-day1.log 第 108 至 185 行；acceptance/red/wiring-mutation.log 全文；自跑六条命令的读数；仓库 HEAD 与 status
not-given: symptom-day1.log 追加前的版本（该文件从未入库）；该日志第 1 至 107 行正文（只经 grep 看到标题与汇总行）；test_wiring.py 第 1 至 18 行；acceptance/verification 下全部文件与包络；上轮复审报告原文
commands:
- python3 -m unittest tests.test_symptom tests.test_wiring -v（输出写入 /tmp 日志再 tail -n 5，未用管道，为的是取到真实退出码） → exit 0（Ran 9 tests，OK，ok 计数 9，无 FAIL 或 ERROR 行）
- 命令 2 整段照抄（git archive c371c66 scripts 到 /tmp/gwt-a.oT85nA，复制现行 test_symptom.py 后跑 tests.test_symptom -v） → exit 1（两份 sha1 同为 8292058fab3a01f8d44eb18402819b6a552322e7；三条 FAIL；traceback 指向第 38、61、74 行；FAILED (failures=3)）
- grep -n '^## \|line 74\|^FAILED' 对 symptom-day1.log → exit 0（## 标题在 78、110 两行；line 74 仅命中 163 行；FAILED 汇总在 76、107、185 行；全文 185 行）
- 探针 M1：把 scripts 与 tests 复制到 /tmp/gwt-m1.SkmabM，仅在复制树把第 113 行改为前缀比较（替换恰命中一处），跑 tests.test_wiring -v → exit 1（仅 test_claims_rejects_command_with_content_after_leaf_command 变 FAIL；Ran 6 tests；failures=1）
- 探针 M2：同法复制到 /tmp/gwt-m2.XKOec9，仅在复制树于第 111 行判空前插入一行让空命令沿用登记命令，跑 tests.test_wiring -v → exit 1（仅 test_claims_rejects_leaf_row_without_verify_command 变 FAIL；Ran 6 tests；failures=1）
- git rev-parse 与 status --short、grep -n '^#' 该日志、git log 查该日志的提交、shasum 仓库三文件 → exit 0（HEAD=c371c66；该日志、wiring-mutation.log 与 tests/ 均未跟踪；该日志无任何提交；仓库 claims.py sha1 21d200de31af6b12f07bf27ac13eee90d3deca82 在两次探针前后相同）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 该日志从未入库，“只附不改”只能结构性核对（追加段自 110 行起，其前 76、107 两处 FAILED 汇总仍在，line 74 在前段零命中），没有追加前版本可逐字节比对；指令称前有三段，grep 只见两处运行汇总，第三段未核对；wiring-mutation.log 记六条用例耗时 6.661s 与 6.345s，本地复现为 1.025s 与 0.998s，原因未查，但失败用例名与 PASS 行同日志一致
convergence: envelope-covered=未读（指令禁止）;prior-root-causes=两条均有独立复现；frontier=空；observations=三项，均为核对限度与耗时差异
verdict: 放行
a：现在九条全绿；现行文本 sha1 与基线树上的副本一致，对 c371c66 脚本三条全 FAIL，S3 traceback 指第 74 行，与追加段 112 至 185 行的读数一致。
d：claims.py 第 111 至 116 行四个分支齐备（判空、不等、相等）；两条新用例在第 57 至 67 行，断言退出码非零与文案“须逐字相等”“叶行无验证命令”；两种退化各自只杀对应的新增那条。
