verifier: 独立只读验证者（≠实施者）
scope: envelope-6 的 a、c、d、i 四条不变量；只读，未改仓库任何文件，夹具仅在 /tmp
inputs: envelope-6.md；tests/test_symptom.py 与 tests/test_wiring.py 全文；scripts/claims.py 全文（第 110 至 116 行为一致性判定）；acceptance/red/symptom-day1.log 全文；SKILL.md 与 apply-orchestration.md 中含 包络、锚、anchors、envelope、verify 的全部命中行（13 行与 11 行）及 SKILL.md 66 至 87、apply-orchestration.md 82 至 92 上下文
not-given: 上轮报告与 Ω 假设；acceptance/verification/ 下其余文件；基线版 validate.sh、claims.py、verify.py 原文（未在基线上重跑 S3）；anchors.py、leaf.py 源码；anti-patterns.md、references/、台账；两份文档未通读全文
commands:
- ls、git status --short、wc -l（目录勘查） → exit 0（tests 八个文件、scripts 十六个文件在位；tests/、openspec/ 与 anchors.py 等新脚本均为未跟踪）
- python3 -m unittest tests.test_symptom -v 合并 stderr 后取末 6 行 → exit 0（Ran 3 tests, OK；exit 取自管道尾部 tail）
- grep -n '^## \|^FAIL: test_s' acceptance/red/symptom-day1.log → exit 0（FAIL 行 6、26、51；复红段行 78，其 FAIL 行 82）
- python3 scripts/anchors.py domain changes/01-gates → exit 0（PASS anchors 01.1 至 01.6 共六行）
- bash scripts/validate.sh closure changes/01-gates 输出重定向到 /tmp/r6-closure.log，echo exit，grep -c '^FAIL' 该日志 → validate exit 0（FAIL 行计数 0；grep -c 计数为零自身 exit 1）
- python3 -m unittest tests.test_wiring -v 合并 stderr 后取末 8 行 → exit 0（Ran 4 tests, OK）
- grep -n 'audit-envelope\|三锚字面' SKILL.md apply-orchestration.md → exit 1（无匹配）
- python3 /tmp/r6-d-probe.py scripts（首跑，夹具误用繁体「验证」） → exit 0（探针 A claims exit 1 落「叶行无验证命令」；探针 B 同落该分支，本次无效）
- python3 /tmp/r6-d-probe.py scripts（改简体重跑） → exit 0（A 叶行无验证命令：claims exit 1 命中该文案；B 叶命令后加 && echo post：claims exit 1 命中「须逐字相等」）
audit-envelope: changed=envelope-6 所列 scripts、tests、两份文档及本变更 acceptance 与 changes/01-gates 中与 a、c、d、i 相关的子集;invariants=a、c、d、i;exclusions=b、e、f、g、h 五条，verification/ 下其余文件，历史记录类文件（anti-patterns、references、台账），归档与在飞变更，方案外事项;probe-budget=9 条命令，超任务预算 7 条共 2 条（目录勘查 1、夹具繁体失误重跑 1），d 用 2 个探针，其余未加;stop=四条各有带 exit 的读数，blocker 一条挂 a，observations 三条列明
frontier:
非空
a → symptom-day1.log 第 54 行 traceback 指 test_symptom.py 第 69 行，现行文件该 assertNotEqual 在第 74 行（第 69 行现为写 tasks.md），即 S3 夹具在首日红之后有改动且无复红段；对照 S1（日志第 9 行 38 等于现行 38）与 S2 复红（日志第 85 行 61 等于现行 61）行号一致 → 最小反例：现行 S3 夹具在基线 validate.sh 上 exit 0（本次未取证，需 Ω 对现行文本复红或在 day1.log 补记勘误）
observations: d 的「后加内容」与「叶行无验证命令」两侧在 test_wiring.py 均无测试（仅测前加 echo pre），本次由 /tmp 夹具补测判红，该两侧仅凭代码路径未被测试钉住，checkcov 是否登记未核；命令 1 与命令 6 的 exit 取自管道尾部 tail 或 grep，绿与无匹配以输出字样为判据而非运行器退出码；apply-orchestration.md 第 90 行派发令报告格式列 envelope 指针字段而无 audit-envelope 字段，本次派发令另要求 audit-envelope 一行内联五键，属派发层面口径差，不构成文档旧口径残留
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=open;observations=open
verdict: 部分
a：现在绿（3 tests OK）与首日红（S1 行 6、S2 行 26 加行 82 复红、S3 行 51）两份凭据在档；S2 的红为勘误后所取（2026-12-06，verify.py 仍为基线 c371c66）；S3 红凭据对应改动前夹具，现行文本对基线的红未取证，本次未在基线上重跑。
c：closure 对 01-gates exit 0 且 FAIL 行 0；逐叶锚 01.1 至 01.6 六行 PASS、exit 0；closure 的产品叶判定语义属包络排除项，未核。
d：claims.py 第 110 至 116 行以「验证：」在场取叶命令，为空判「叶行无验证命令」，与登记命令 strip 后不相等判「须逐字相等」，纯字符串比较；test_wiring 仅断言逐字相等放行与前加判红，后加与无叶命令两侧由 /tmp 夹具补测均 exit 1；checkcov 登记未核。
i：两份文档无 audit-envelope 与「三锚字面」；SKILL.md 第 71、74、78、82 行与 apply-orchestration.md 第 84、90、91 行均为包络独立文件加指针、三锚由 anchors 逐叶判形；仅核 grep 命中行与两段上下文，未通读全文，历史记录类文件未读。
