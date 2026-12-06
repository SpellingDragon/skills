verifier: 独立只读验证者（≠实施者）
scope: 仅包络 r4 的 i、j 两条不变量；只读，未改仓库任何文件
inputs: envelope-4.md；changes/01-gates/ 下 specs/gates/spec.md、tasks.md、design.md、acceptance/closure.tsv
not-given: 无（未读 acceptance/verification/ 下其他文件属守界，非受阻）
commands:
- python3 /tmp/r3-probe-anchors.py → exit 0（六叶未点名皆“无”，消费者锚六条俱列）
- grep -n 'Scenario' -A 2 openspec/changes/gate-witness-transplant/changes/01-gates/specs/gates/spec.md → exit 0（六景，行 3 至 25）
- grep '^01.2' openspec/changes/gate-witness-transplant/changes/01-gates/acceptance/closure.tsv → exit 0（一行：e2e 锚 test_checkcov_clean_run_passes，失败锚 test_checkcov_kills_degraded_rule）
audit-envelope: changed=spec.md、tasks.md、design.md、closure.tsv 四档；invariants=i、j；exclusions=其余五账行、脚本面、归档变更、unsupported-engines；probe-budget=实用三条（任务书上限三，包络上限四）；stop=两条不变量各有凭据
frontier: 空
observations: C3“五键不齐”所对负锚 test_verify_rejects_envelope_without_invariants 名义只指缺 invariants 一键，design 01.1 已载此对应；C7“路径不存在”与“记号未出现”两条共对一个负锚 test_anchors_rejects_unresolved_consumer_anchor；C7“缺任一种锚”所对负锚名义为 token_only_lines，design 01.6 释为“仅字样”；以上皆对应关系的广狭注记，不构成对 i、j 的反例
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
i：拒绝条件按最细粒度共十六条（C1/C2 二、C3 二、C4 二、C5 三、C6 二、C7 五）逐条对到叶行负锚；六叶正锚 test_verify_accepts_envelope_file_report、test_checkcov_clean_run_passes、test_run_claim_accepts_real_unittest、test_check_exempt_accepts_valid_directive、test_constants_accepts_single_definition、test_anchors_accepts_complete_leaf 名与义均为接受/通过。j：账行 01.2 的 e2e 锚与叶行正锚同为 test_checkcov_clean_run_passes，失败锚与负锚之一同为 test_checkcov_kills_degraded_rule，一致。
未核查：锚所引测试的实际存在与行为（执行未开始，规划阶段无法核）、其余五账行、脚本面（均属包络排除项）。
