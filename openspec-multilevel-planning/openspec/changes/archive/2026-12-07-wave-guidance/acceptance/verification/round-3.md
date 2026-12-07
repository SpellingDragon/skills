# round-3（wave-guidance，S6 末微复审 + F2 收敛，独立只读）

verifier: round-3 末微复审者（独立只读子代理，未参与本变更任何写作与修复，与本变更实施者无重叠；全部读数由本轮命令重新取得）
scope: 六条不变量 a–f 的机判：三域 closure 三条 frontier 的闭环、01.1/02.1/03.1 入口与 e2e 用例体直调、claims f 变异击杀、checkcov 128、W1–W4 与两条观察负例、三域 sub 与 anchors、selftest/discover/三模块；只读，唯一写面为本报告
inputs: acceptance/verification/envelope-3.md 与 round-2.md 的 frontier 原文；三域 acceptance/closure.tsv 与 derived.tsv、tasks.md；acceptance/claims.tsv、ledger.tsv；scripts/wave.py、leaf.py、closure.py、verify.py、anchors.py、validate.sh；tests/test_wave.py、test_wave_hooks.py、test_wave_direct.py、test_docs_wiring.py；proposal.md、design.md
not-given: 未提供实施者对本轮 closure 修复的自述与 patch 清单；不引用前轮读数作凭据，本报告全部读数由本轮命令重新取得
envelope: acceptance/verification/envelope-3.md sha256=991613e7a6ae286263398af0069ab5f22633cb248dd7a6f79d6d3e877c5c4a2c

## 逐条不变量证据

- a: `python3 scripts/leaf.py status openspec/changes/wave-guidance` exit 0：01/02/03 三域均「已勾 1/1 未勾 0」，清单行 01/02/03 均 [x]「引用域叶已全勾」，末行 `WAVE:无就绪叶`。三症状原话/探针与落点叶一一对应：proposal.md:15–17（N1 wave 子命令不存在、N2 done 无并发建议、N3 文档未接线）与 design.md:7–9（修法并列落点 01.1/02.1/03.1），三落点叶均已勾（三域 tasks.md 首行 [x]）。
- b: `bash scripts/validate.sh claims openspec/changes/wave-guidance f` exit 0（22 PASS、0 FAIL）：C24（claims.tsv:2）命令与叶一致、非空转、用例在测试文件中声明、绿、红日志在档、变异击杀 failed=1（/tmp/r3-claims.log:5–10）；C25（claims.tsv:3）与 C26（claims.tsv:4）各同六项、击杀均 failed=1（/tmp/r3-claims.log:11–16、17–22）。严格语法四处同形：design.md:11 与 design.md:45 的声明、tests/test_wave.py:27–31 夹具，反例面 tests/test_wave.py:145–178 三类（跨域正例、散文 ⇥ 不声明前置、两类不可解析）本轮均 ok（/tmp/r3-three-v.log:3–4、7–8）。
- c: F1 命令 `git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md'` exit 0、输出 0 行；`git status --short` 仅 6 M（SKILL.md、apply-orchestration.md、scripts/leaf.py、scripts/rules.tsv、scripts/runner.py、scripts/validate.sh）与 6 ??（本变更目录、scripts/wave.py、四个新测试），与 design.md:33–35 的 01/02/03/Ω 分工一致。延迟导入实证：`grep -n 'import wave' scripts/leaf.py` 只命中 207 行，位于 wave_summary() 函数体内（leaf.py:203–209），模块顶层仅导入 runner/verdict，循环导入已解除。
- d: `bash scripts/validate.sh closure openspec/changes/wave-guidance/changes/01-wave-core`、`.../02-hooks`、`.../03-docs` 三条均 exit 0，各 3 PASS（leaf_id 唯一、产品叶覆盖 1、全部账项在场）、0 FAIL；`bash scripts/validate.sh sub <域>` ×3 全 exit 0（各 12 PASS、0 FAIL，含 anchors:锚齐）；`python3 scripts/anchors.py domain <域>` ×3 全 exit 0（01.1/02.1/03.1 各「锚齐」，含消费者锚解析）。逐条核入口与用例体：01-wave-core/acceptance/closure.tsv:2 声明 entry_file=scripts/wave.py、entry_symbol=main（wave.py:247 `def main()`），e2e_anchor=test_wave_main_is_the_dispatch_entry，用例体 tests/test_wave.py:201–213 在 :209 直调 `wave.main()`；02-hooks/acceptance/closure.tsv:2 声明 entry_file=scripts/leaf.py、entry_symbol=cmd_done（leaf.py:251），e2e_anchor=test_leaf_cmd_done_is_the_completion_entry，用例体 tests/test_wave_hooks.py:126–131 在 :130 直调 `leaf.cmd_done(...)`；03-docs/acceptance/closure.tsv:2 入口改指 scripts/wave.py 的 main 与同一调度入口用例，属机械入口引用，文档本身的实质覆盖仍由 03.1 叶命令的接线用例钉住（claims.tsv:4 的 C26，tests/test_docs_wiring.py:36/39；closure 行 recovery_anchor=test_skill_and_apply_wire_wave 亦在场）。
- e: `python3 -m unittest tests.test_wave_direct -v` exit 0（Ran 4、OK）：W1 tests/test_wave_direct.py:70、W2 :86、W3 :101、W4 :112 四条直译锚全绿；`bash scripts/validate.sh checkcov scripts/rules.tsv` exit 0（128 条规则全「降级被测出」，wave 四条在末尾，含 wave:tasks缺失、wave:域依赖不可解析、wave:叶前置不可解析）。两条具名观察负例仍具名判红：tests/test_wave_hooks.py:102–110（done 失败路径无 HINT、叶行保持未勾）与 :112–124（依赖不可解析仅 WARN、done 仍 exit 0、台账 exit 列不变），本轮 -v 两者均 ok（/tmp/r3-three-v.log:16–17）。无削弱的结构证据：scripts/closure.py 不在 git status 改动面，closure/verify/claims 门禁实现未改，三域 closure 通过来自账目与用例配对修正而非放宽检查器。
- f: round-2 的三条 closure frontier 全部闭环——前轮判红的 01.1「e2e 未引用 summary」、02.1「e2e 未引用 cmd_done」、03.1「入口非源码/符号未声明/e2e 未引用」在本轮三域 closure 输出中均消失（三域各 exit 0、各 3 PASS、0 FAIL），且入口/用例配对逐条核对如上（d 段）。F2：`bash scripts/validate.sh selftest` exit 0（59 PASS、0 FAIL，含 unittest 发现式钩子与 closure/leaf/verify/claims 自测）；`python3 -m unittest discover -s tests -p 'test_*.py'` exit 0（Ran 276 tests、OK）；`python3 -m unittest tests.test_docs_wiring tests.test_wave tests.test_wave_hooks` exit 0（Ran 17 tests、OK，两条新直调 e2e 在绿列 /tmp/r3-three-v.log:6 与 :14）。

## 机判命令与读数

commands:
- `git status --short` → exit 0（6 M + 6 ??，写面与 design.md:33–35 一致，无越界文件）
- `shasum -a 256 openspec/changes/wave-guidance/acceptance/verification/envelope-3.md` → exit 0（实算 991613e7a6ae286263398af0069ab5f22633cb248dd7a6f79d6d3e877c5c4a2c，与 envelope 指针逐字一致）
- `bash scripts/validate.sh closure openspec/changes/wave-guidance/changes/01-wave-core` → exit 0（3 PASS、0 FAIL：leaf_id 唯一、产品叶覆盖 1、全部账项在场）
- `bash scripts/validate.sh closure openspec/changes/wave-guidance/changes/02-hooks` → exit 0（3 PASS、0 FAIL，账项同 01）
- `bash scripts/validate.sh closure openspec/changes/wave-guidance/changes/03-docs` → exit 0（3 PASS、0 FAIL，账项同 01）
- `bash scripts/validate.sh sub openspec/changes/wave-guidance/changes/<域>` ×3 → 各 exit 0（各 12 PASS、0 FAIL，含 leaf:凭据齐与 anchors:锚齐）
- `python3 scripts/anchors.py domain openspec/changes/wave-guidance/changes/<域>` ×3 → 各 exit 0（01.1/02.1/03.1 均「锚齐」）
- `bash scripts/validate.sh claims openspec/changes/wave-guidance f` → exit 0（22 PASS、0 FAIL；C24/C25/C26 各变异击杀 failed=1）
- `bash scripts/validate.sh checkcov scripts/rules.tsv` → exit 0（128 条规则全「降级被测出」）
- `python3 -m unittest tests.test_wave_direct -v` → exit 0（Ran 4、OK，W1–W4 全绿）
- `python3 -m unittest tests.test_docs_wiring tests.test_wave tests.test_wave_hooks` → exit 0（Ran 17、OK，含两条新直调 e2e）
- `bash scripts/validate.sh selftest` → exit 0（59 PASS、0 FAIL）
- `python3 -m unittest discover -s tests -p 'test_*.py'` → exit 0（Ran 276、OK）
- `python3 scripts/leaf.py status openspec/changes/wave-guidance` → exit 0（三域已勾 1/1、清单行 [x]×3、WAVE:无就绪叶）
- `git diff --name-only HEAD -- . ':!openspec' ':!scripts' ':!tests' ':!SKILL.md' ':!apply-orchestration.md'` → exit 0（输出 0 行）
- `grep -n 'import wave' scripts/leaf.py` → exit 0（命中 207，wave_summary() 函数体内延迟导入）
- `bash scripts/validate.sh verify openspec/changes/wave-guidance s5` → exit 0（46 PASS、0 FAIL，含包络哈希相符与不变量 6 条均有凭据）
- `bash scripts/validate.sh verify openspec/changes/wave-guidance f` → exit 0（49 PASS、0 FAIL，末轮 frontier 空、verdict 放行、收敛四值定序）

## 结论

frontier: 空

observations: 5 条，均不改变放行判定（逐条处置见下）
- 观察 1（d，03.1 为机械入口）：03-docs/acceptance/closure.tsv:2 的入口/e2e 指向 scripts/wave.py 的 main 与共享调度入口用例；文档叶的实质证据仍是 C26 接线用例（claims.tsv:4、tests/test_docs_wiring.py:36/39）与 recovery_anchor=test_skill_and_apply_wire_wave。与 envelope-3 changed 声明一致；未发现以入口改指替代文档断言的情况，记录不改。
- 观察 2（a，台账未增行）：本轮 sub ×3 全绿且未追加台账行（前后均 6 行、exit 列全 0），因 01.1/02.1 凭据 tree 76f9f826 与当前树一致；round-2 观察 1 的 guard 续行仍在案，属证据只增不改语义，保留。
- 观察 3（f，直调 e2e 的 stdout）：test_leaf_cmd_done_is_the_completion_entry（tests/test_wave_hooks.py:126–131）直调 cmd_done 未捕获 stdout，三模块运行会把 PASS/HINT 两行打到标准输出（/tmp/r3-three.log 末尾实证）；断言不受影响，仅输出噪声，可择机加 redirect_stdout。
- 观察 4（e，遗留口径）：02 spec 仍未补 status 场景（round-2 观察 4 遗留），而 design.md:8 与 tests/test_wave_hooks.py:94–100 已覆盖；本轮门禁不以其为约束，记录不改。
- 观察 5（预算）：envelope-3 probe-budget 至多 8 条，派发清单要求的离散命令至少 17 条；本轮以批量调用合并探针，含 verify 两次自检共 10 次调用，超预算 2 次；文件通读不计入，如实记此偏离并优先保证读数完整。

convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
