verifier: 独立只读验证者（≠实施者）
scope: 只验包络 r2 的 a、b、d 三条文档面不变量，核对上一轮后的规划修订是否到位；规划自审阶段，执行未开始
inputs: envelope-2.md；一级 tasks.md、design.md、acceptance/claims.tsv；changes/01-gates 下 tasks.md、specs/gates/spec.md、acceptance/closure.tsv；另读 validate.sh 的分发与 cmd_sub、cmd_orch、cmd_review 三段以确认子命令只读
not-given: 上一轮审查报告与根因清单；六个待建测试文件（执行未开始，不存在）；acceptance/verification 下其余文件（按边界未读）；运行后未做 git status 复核（命令预算已尽），三次 validate.sh 调用均带 PYTHONDONTWRITEBYTECODE=1、python 探针不导入仓库模块，scripts 与 tests 下既有的 __pycache__ 未被本次写入
commands:
- bash scripts/validate.sh review openspec/changes/gate-witness-transplant → exit 0（PASS=32 FAIL=0，含 orch:一级纯编排；工具栏显示的 Exit code 1 是我附加的 grep '^FAIL' 零匹配所致，非验证器失败）
- bash scripts/validate.sh sub openspec/changes/gate-witness-transplant/changes/01-gates → exit 0（PASS=14 FAIL=0；α⁺、α⁻、αᶜ 三项为全文件字样在场）
- CLAIMS_SRC=scripts bash scripts/validate.sh claims openspec/changes/gate-witness-transplant s5 → exit 0（11 行全 PASS，C1–C7 pending 指向 01.3、01.3、01.1、01.2、01.4、01.5、01.6）
- python3 -c 解析一级与 01-gates 两份 tasks.md → exit 0（a：5 行=changes、F、F、F、F；b：六叶正锚与消费者锚格式全合规，01.1–01.5 负锚全在命令内，01.6 neg_in_cmd=False）
- python3 -c 核对 claims.tsv 与 spec.md → exit 0（d：7 行全 pending，7 个叶目标均可解析，6 个场景标题均带 [Cn]，标签集等于 id 集）
- python3 -c 逐锚列 01.6 并计数消费者记号 → exit 0（01.6 命令只含上述两测试，另两负锚不在命令内；记号出现数见 observations 6）
audit-envelope: changed=核到 01-gates 的 tasks.md、spec.md、claims.tsv、design.md、一级 tasks.md、closure.tsv，未核 changes/01-gates/design.md、ORCHESTRATION.md 与 scripts、tests 接线；invariants=a 成立、b 因 01.6 不成立、d 成立（c、e、f 不在指派）；exclusions=遵守，未读 verification 其余文件，未碰归档变更、unsupported-engines、五个未落地模块内部；probe-budget=6 条，a 2、b 3、d 2，b 超限一次，总数在 6 与 16 之内；stop=满足，三条各有带 exit 凭据，blocker 挂 b 与最小反例，observations 逐条列明
a 证据：一级 tasks.md 五个任务行为 01 域 changes/01-gates/（目录存在）加 F1–F4，其余非空行仅一条注释与一个 mermaid 块；review exit 0。01 行带 leaf status 验证命令但无锚词，是否算叶形取决于 01.6 的判据。
b 证据：不成立。01.6 行命令缺两个负锚；01.1–01.5 正锚与全部负锚逐字点名齐全；六条消费者锚均为 路径#记号 且路径存在。sub 与 review 均绿，说明现行工具对该缺口不敏感。上一轮报告未给，根因清单无法逐条对账；b 在改动集内仍未到位，故记 open。
d 证据：成立。claims.tsv 七行 pending 全部指向 01-gates 下存在的叶；spec.md 六个场景标题均带 [Cn]。
未核查：c、e、f 三条；ORCHESTRATION.md、proposal.md、changes/01-gates/design.md 正文；scripts 接线代码与 tests；上一轮报告。
frontier: 非空
b→01.1、01.3、01.6 的负锚与场景拒绝分支只能按测试名对应，测试文件尚不存在→最小反例：若 test_verify_rejects_envelope_without_invariants 只测缺 invariants 键，则“某不变量无凭据”一支无任何测试见证
b→“叶形行”在契约源中无定义（仅见 spec [C7] 与 01.6 行），一级五个任务行全带验证命令→最小反例：anchors.py 若以“带验证命令”判叶形，F1–F4 与 01 行全部判红
observations: 1) blocker 挂 b：01.6 行验证命令只跑 test_anchors_accepts_complete_leaf 与 test_anchors_rejects_token_only_lines，负锚另列的 test_anchors_rejects_leaf_row_in_top_tasks、test_anchors_rejects_unresolved_consumer_anchor 不在命令内，[C7] 自己的拒绝分支“一级 tasks 混入叶形行”因此无命令见证；2) observation 挂 b：sub 对 α⁺、α⁻、αᶜ 的 PASS 是全文件字样在场，review 的“一级纯编排”是子串判定，二者对 01.6 缺锚均不敏感，工具全绿不证 b；3) question 挂 b：01.1 场景 [C3] 有“五键齐全”与“每条不变量有凭据”两个缺一口径，负锚仅一名，指向哪支字面不可定；4) question 挂 b：01.3 的 [C1][C2] 两支拒绝分支中伪造计数一支被列为正锚（六叶中唯一 rejects_ 正锚），负锚只覆盖未声明一支，closure.tsv 另记 test_run_claim_accepts_real_unittest 为恢复锚；5) question 挂 b：01.6 的“缺非空验证命令”一支无同名负锚；6) observation 挂 b：消费者记号在生产文件的当前出现数 verify.py 8、run_claim 3、checkcov.py 0、constants.py 0、anchors.py 0、exempt.check 0，后四者待各叶落地；exempt.check 为点号路径，若 claims.py 以 from exempt import check 引入则字面永不出现，规划未钉引入形式；7) observation：b 用 3 条探针，超包络“每条至多 2”一次
convergence: envelope-covered=yes;prior-root-causes=open;frontier=open;observations=open
verdict: 不放行
