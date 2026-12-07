# round-2（wave-guidance，S6 末轮独立只读验证）

verifier: S6 末轮独立只读验证者（独立子代理，≠实施者，未参与本变更任何写作；全部读数由本轮命令重新取得）
scope: 六条不变量 a–f 的机判：leaf 状态/台账/首日红档、claims f 与严格语法四处、F1 写面与延迟导入、三域 sub/anchors/closure、W1–W4 与 hooks 两条负例、selftest/discover/checkcov、真实变更 wave 链路；只读，唯一写面为本报告
inputs: acceptance/verification/envelope-2.md 与 round-1.md；proposal.md、design.md、tasks.md、specs/orchestration/spec.md；changes/01-wave-core、02-hooks、03-docs 各自 proposal/design/specs/tasks 与 acceptance/closure.tsv、derived.tsv；acceptance/claims.tsv、ledger.tsv、red/wave-day1.log、mutations/C24–C26.patch；scripts/wave.py、leaf.py、anchors.py、claims.py、verify.py、closure.py、rules.tsv；tests/test_wave.py、test_wave_hooks.py、test_wave_direct.py、test_docs_wiring.py；SKILL.md、apply-orchestration.md
not-given: 未提供 Ω 的实施自述与修复清单，未提供本轮以外的验证记录；不引用上轮读数，全部重新复跑
envelope: acceptance/verification/envelope-2.md sha256=3ef7d46bce8c0563a1782e6ba8d2c5d0fc72b1a823f0d64f82fa390e3a6c5053

## 逐条不变量证据

- a: `python3 scripts/leaf.py status openspec/changes/wave-guidance` exit 0，三域均「已勾 1/1 未勾 0」，清单行 01/02/03 均 `[x]`「引用域叶已全勾」，末行 `WAVE:无就绪叶`；台账首读 4 行（表头 + 01.1/02.1/03.1，exit 列全 0；本条 d 探针触发的 guard 续凭据另追加 2 行、仍全 0，见观察 1）；首日红档在案：acceptance/red/wave-day1.log:1–4 为 W1 ERROR、W2 ERROR、W3 FAIL、W4 ERROR，:53–55 记 `Ran 4 tests`、`FAILED (failures=1, errors=3)`；三症状原话与落点见 proposal.md:15–17 与 design.md:7–9（01.1/02.1/03.1）
- b: `bash scripts/validate.sh claims openspec/changes/wave-guidance f` exit 0（22 PASS、0 FAIL）：C24/C25/C26 均「命令与叶一致」「非空转」「用例在测试文件中声明」「绿」「红日志在档」，并各「变异击杀 (failed=1)」；严格语法四处同名同形——01-wave-core/design.md:5–7、01-wave-core/specs/gates/spec.md:4/7–9、01-wave-core/tasks.md:1、tests/test_wave.py:27–31 夹具（另 :126–143 跨域正例、:145–158 散文 ⇥ 不声明前置、:160–178 两类负例）与 tests/test_wave_direct.py:29–30/93/95；[C24] 在 01 spec:3/7/11、[C25] 在 02 spec:3/7、[C26] 在 03 spec:3，与 design.md:45–47 同文，claims.tsv:2–4 分别挂 01.1/02.1/03.1
- c: F1 命令 `git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md'` 输出为空、exit 0；`grep -n 'import wave' scripts/leaf.py` → `207:    import wave`，位于 `wave_summary()`（leaf.py:205–209）函数体内，由 cmd_done:280 与 cmd_status:246 调用，模块顶层仅导入 runner/verdict（leaf.py:40–41），循环导入已以延迟导入解除；写面与 design.md:33 的 01/02/03/Ω 分工一致，`git status --short` 仅本变更的 6 M（SKILL.md、apply-orchestration.md、scripts/leaf.py、scripts/rules.tsv、scripts/runner.py、scripts/validate.sh）与 6 ??（变更目录、scripts/wave.py、四个新测试），无越界写面
- d: 前半绿、后半红。绿：`bash scripts/validate.sh sub <域>` ×3 exit 0，`python3 scripts/anchors.py domain <域>` ×3 exit 0（01.1/02.1/03.1 均「锚齐」，含消费者锚解析）。红：`bash scripts/validate.sh closure <域>` ×3 均 exit 1——01-wave-core: `FAIL closure:01.1 e2e 未引用 entry_symbol summary [closure:e2e未引用]`（closure.tsv:2 入口样本 vs tests/test_wave.py:88–109 用例体只调 run_main）；02-hooks: `FAIL closure:02.1 e2e 未引用 entry_symbol cmd_done`（tests/test_wave_hooks.py:71–81 只调 run_main）；03-docs: 三判 `entry_file 非 Go/Py/Rs SKILL.md`、`entry_symbol 未声明 validate.sh wave`、`e2e 未引用 entry_symbol validate.sh wave`。顶层 `closure openspec/changes/wave-guidance` 亦 exit 1（`产品叶缺账 01.1/02.1/03.1`）；归档域基线 `closure .../archive/2026-12-07-completion-gate-hardening/changes/01-leaf-gate` exit 0，检查器与环境正常，判红归因于本变更 closure 表与叶行/用例的配合缺陷。不变量 d 未满足
- e: `python3 -m unittest tests.test_wave_direct -v` exit 0（Ran 4，OK）：W1 :70–84、W2 :86–99、W3 :101–110、W4 :112–121；`python3 -m unittest tests.test_wave_hooks -v` exit 0（Ran 5，OK），含两条具名负例：test_leaf_done_failure_path_has_no_hint（:102–110，失败路径无 HINT/WARN，叶行保持未勾）与 test_leaf_done_warns_on_unparsable_dependencies（:112–124，WARN wave:域依赖不可解析、done exit 0、台账 exit 列「0」不变）；不可解析即具名判红见 test_wave.py:160–178（断言 FAIL 行带规则号）
- f: `bash scripts/validate.sh selftest` exit 0（59 PASS、0 FAIL，含 unittest 发现式钩子与 closure/leaf/verify/claims 自测）；`python3 -m unittest discover -s tests -p 'test_*.py'` exit 0（Ran 274 tests，OK）；`bash scripts/validate.sh checkcov scripts/rules.tsv` exit 0（128 条规则全「降级被测出」，含 wave:四条 127–130）；真实链路 `bash scripts/validate.sh wave openspec/changes/wave-guidance` exit 0 → 仅 `WAVE:无就绪叶`，DISPATCH 行数 0

## 机判命令与读数

commands:
- `python3 scripts/leaf.py status openspec/changes/wave-guidance` → exit 0（三域 1/1、清单行 [x]×3、WAVE:无就绪叶）
- `wc -l acceptance/ledger.tsv` + `awk -F'\t' 'NR>1{print $2"/"$3" exit="$6}'` → exit 0（首读 4 行、exit 全 0；guard 续凭据后 6 行、exit 全 0）
- `bash scripts/validate.sh claims openspec/changes/wave-guidance f` → exit 0（22 PASS、0 FAIL；C24/C25/C26 各变异击杀 failed=1）
- `grep -n '⇥\|不可解析\|严格语法' 01 design/spec/tasks 与 tests` → exit 0（四处同名：design:5–7、spec:4/7–9、tasks:1、测试夹具与负例）
- `git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md'` → exit 0（输出为空）
- `grep -n 'import wave' scripts/leaf.py` → exit 0（命中 207，函数体内延迟导入）
- `bash scripts/validate.sh sub <域>` ×3 → exit 0（sub 全项 PASS，含 leaf:凭据齐）
- `python3 scripts/anchors.py domain <域>` ×3 → exit 0（01.1/02.1/03.1 锚齐）
- `bash scripts/validate.sh closure <域>` ×3 → exit 1（01.1 e2e 未引用 summary；02.1 e2e 未引用 cmd_done；03.1 入口非源码/符号未声明/e2e 未引用）
- `bash scripts/validate.sh closure openspec/changes/wave-guidance` → exit 1（产品叶缺账 01.1/02.1/03.1）
- `bash scripts/validate.sh closure openspec/changes/archive/2026-12-07-completion-gate-hardening/changes/01-leaf-gate` → exit 0（归档基线的全部账项在场）
- `python3 -m unittest tests.test_wave_direct -v` → exit 0（Ran 4，OK）
- `python3 -m unittest tests.test_wave_hooks -v` → exit 0（Ran 5，OK，含两条负例）
- `bash scripts/validate.sh selftest` → exit 0（59 PASS、0 FAIL）
- `python3 -m unittest discover -s tests -p 'test_*.py'` → exit 0（Ran 274，OK）
- `bash scripts/validate.sh checkcov scripts/rules.tsv` → exit 0（128 条）
- `bash scripts/validate.sh wave openspec/changes/wave-guidance` → exit 0（WAVE:无就绪叶，DISPATCH 行数 0）

## 结论

frontier: 非空（d 未满足；三条 closure 判红，逐条附证据与处置）
- 1（d，01-wave-core）：closure exit 1——`FAIL closure:01.1 e2e 未引用 entry_symbol summary`。证据：changes/01-wave-core/acceptance/closure.tsv:2 声明 entry_file=scripts/wave.py、entry_symbol=summary、e2e_anchor=test_wave_reports_ready_set_and_width；tests/test_wave.py:88–109 用例体只调 run_main([...])，无 summary 记号（closure.py:818–823 要求 e2e 用例体出现入口符号；summary 的声明在 wave.py:226）。处置：实施者补一条直调 wave.summary 的 e2e（或按归档 01-leaf-gate 先例让 entry_symbol 与直调用例配对）后重跑 closure exit 0；⊘ 放宽 closure.py。
- 2（d，02-hooks）：closure exit 1——`FAIL closure:02.1 e2e 未引用 entry_symbol cmd_done`。证据：changes/02-hooks/acceptance/closure.tsv:2 声明 entry_symbol=cmd_done；tests/test_wave_hooks.py:71–81 只调 run_main(leaf, [...])，无 cmd_done 记号（声明在 leaf.py:251）。处置同 1。
- 3（d，03-docs）：closure exit 1 三判——`entry_file 非 Go/Py/Rs SKILL.md`、`entry_symbol 未声明 validate.sh wave`、`e2e 未引用 entry_symbol validate.sh wave`。证据：changes/03-docs/acceptance/closure.tsv:2；closure.py:775–784 只接受 Go/Py/Rs 入口并在入口文件核对声明，文档入口无解，tests/ 入口将被 :772 判「入口指测试」。处置：改叶行消费者锚为非路径记号（如 `scripts/validate.sh#wave`）使 03 不再被判产品叶并撤下该账目，或改由源码入口；需 Ω 决定后重跑 closure exit 0。

observations: 7 条，均不改变 a/b/c/e/f 的绿判；d 的红已入 frontier。
- 观察 1（a，台账行数变化，非缺陷）：首读 acceptance/ledger.tsv 为 4 行（表头 + 01.1/02.1/03.1，exit 全 0）；按 d 要求跑 `validate.sh sub` 时，cmd_sub 内部调 leaf.py guard（validate.sh:40），发现 01.1/02.1 凭据 tree 为旧树（0febe18d/94bd3eff）而当前树为 76f9f826，遂复跑通过并追加 2 行（2026-12-07T19:40:27，exit 全 0，leaf.py:316–327 的续凭据设计）；现为 6 行、exit 列仍全 0。处置：按证据只增不改的语义保留，不改档案；冻结快照「4 行」以首读为准。
- 观察 2（d，跨门冲突是红因）：三叶消费者锚 `scripts/validate.sh#wave.py`（01/03）与 `#leaf.py`（02）使 closure.py 的 PY_PATH_RE（closure.py:522–547）把裸记号 wave.py/leaf.py 当产品路径，三叶因此被判产品叶——closure 账目由「可选」变「必建」，而现有账目的入口/用例配对不满足 closure 契约。处置：随 frontier 1–3 一并修；修法二选一——补直调入口符号的 e2e，或改消费者锚为非路径记号并撤账。
- 观察 3（c，用法行）：validate.sh:694 用法行仍未列 wave（round-1 观察 5 的处置未落地）；分派本体 validate.sh:654–657 正常。处置：Ω 补用法行或记录不改。
- 观察 4（b/e，02 spec 场景）：02 spec 仍无 status 场景（round-1 观察 2 后半未落地），而 design:6 与 test_wave_hooks.py:94–100 已覆盖；两条具名负例已补（:102–124），C25 断言面未变。处置：补场景或记录不改。
- 观察 5（b，proposal 措辞）：proposal.md:33 能力面仍只列 [C24]/[C25]（[C26] 见 design:47、03 spec:3 与 claims.tsv:4），:28 仍写「严格子集」；claims 双向闭合为绿。处置：措辞，必要时勘误。
- 观察 6（c，措辞遗留）：design.md:29 已写明 03 依赖 01/02 的最终行为（仍以「按导入闭包串行」收句），:33 的写面句仍保留「scripts/validate.sh? 不——」自纠形态。处置：round-1 观察 4/5 属部分落地，随观察 3 一并处理。
- 观察 7（预算）：envelope-2 probe-budget 为 10 条，派发清单 a–f 本身要求二十余项读数；本轮按派发清单执行、尽量合并批量命令，实际命令数仍超预算。处置：以派发清单为准，如实记此偏离。

convergence: envelope-covered=yes;prior-root-causes=closed;frontier=open;observations=disposed
verdict: 不放行
