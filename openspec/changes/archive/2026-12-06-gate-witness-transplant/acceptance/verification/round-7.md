verifier: 独立只读验证者（≠实施者）
scope: envelope-5 的 k、l、m 三条
inputs: R=~/.qoder/skills/openspec-multilevel-planning；envelope-5.md；R/tests/test_symptom.py；symptom-day1.log；changes/01-gates/design.md；design.md
not-given: acceptance/verification 下其余文件；proposal.md 勘误注；ORCHESTRATION.md 台账；verify.py 源码
commands:
- cd R && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_symptom.TestSymptomAnchors.test_s2_verify_accepts_envelope_file_report 2>&1 | tail -n 12 → exit 0（管道尾 tail 之码；unittest 报 FAILED failures=1；observations 已记录、convergence 完整、收敛条件满足皆 PASS；FAIL 仅见 audit-envelope 缺非空键）
- git -C R diff --stat c371c66 -- scripts/verify.py | wc -l → exit 0（读数 0，无报错输出）
- tail -n 14 R/openspec/changes/gate-witness-transplant/acceptance/red/symptom-day1.log → exit 0（末段为勘误后复红记录，traceback 行号 61 与现行夹具一致，FAILED failures=1）
- grep -n observations/convergence/envelope 三字段 R/tests/test_symptom.py → exit 0（46 envelope 指向 envelope-1.md，49 observations，50 convergence）
- grep -n verdict.py/OSMP_DEGRADE/字段顺序/围栏 两份 design.md → exit 0（01-gates/design.md 第 9、10 行；design.md 第 25、56 行）
audit-envelope: changed=按 envelope-5 所列，本轮只核 k、l、m 涉及的 test_symptom.py、symptom-day1.log、两份 design.md;invariants=k、l、m 各有凭据;exclusions=遵包络，未读 acceptance/verification 其余文件与脚本面;probe-budget=5 条用尽;stop=三条各有凭据，无 blocker
frontier: 空
observations: 命令一的 exit 0 属 tail 而非 unittest；tail 12 行未含「缺字段 audit-envelope」「commands 无条目」两行，该两行仅于首日日志复红段得见；命令一加了 PYTHONDONTWRITEBYTECODE=1 前缀以免在仓内写 pyc
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
k：S2 现红之因仅字形（内联 audit-envelope 键缺、围栏命令块不入条目），observations 与 convergence 为 PASS，verify.py 对 c371c66 零改动。l：01-gates/design.md 第 9 行四事俱全。m：design.md 第 25 行触碰集含 verdict.py，01-gates/design.md 第 10 行三事俱全。未核查：proposal.md 勘误注与台账。字段与五条命令各占一行，故共 16 行，超 12 行上限。

envelope: acceptance/verification/envelope-5.md
勘误（Ω，2026-12-06，只附不改）：verify 改为校验独立的包络文件后，补记本轮审查所依据的包络指针；原报告 inputs 一行已载 envelope-5.md。
- l：01-gates/design.md 第 9 行四事俱全（原报告同句，凭据与 k 同写一行，此处按行拆附）
- m：design.md 第 25 行触碰集含 verdict.py，01-gates/design.md 第 10 行三事俱全（原报告同句，同上）
