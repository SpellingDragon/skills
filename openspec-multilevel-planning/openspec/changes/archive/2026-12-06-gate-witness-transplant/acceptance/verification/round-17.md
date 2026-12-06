verifier: 独立只读验证者（≠实施者）
scope: 只复核一条处置：豁免新增两条回归不并入 01.4 叶行与 C5 登记命令，以是否新增契约分支为界；兼核 01.3 与 01.4 口径适用一致、各叶另有命令外回归、包络十条凭据行齐备。
inputs: changes/01-gates/specs/gates/spec.md 全文；changes/01-gates/tasks.md 第 5、6 行（01.3、01.4）；acceptance/claims.tsv 第 6、9 行（C5、C8）；tests/test_exempt.py 第 133 至 150 行；tests/test_runner.py 第 194 至 215 行；acceptance/verification/envelope-7.md 全文
not-given: 包络十条凭据的读数未重核（转录自 round-11、14、15、16），只核凭据行与来源标注齐备；claims.tsv 的 C1、C2 行未亲读，豁免两条与 accepts_renewed_directive 在登记表零次由亲读 C5、C8 行加 grep 行数 3 与“C1、C2 命令同 C8”的陈述间接得出（grep -c 按行计数，不按出现次数）；01.3 命令外回归未亲读，仅由 20 条等于 8 加 12 减命令所列 4 与 5 推得；其余十二项观察的处置未核（超出点名读取范围）。
commands:
- python3 -m unittest tests.test_exempt tests.test_runner -v 2>&1 | tail -n 5 → exit 0（Ran 20 tests，OK；exit 取自管道末位 tail）
- grep -c 'rejects_self_issued_by_mail\|accepts_directive_expiring_today\|ignores_sibling_test_in_module_named_like_target\|accepts_renewed_directive' openspec/changes/gate-witness-transplant/changes/01-gates/tasks.md openspec/changes/gate-witness-transplant/acceptance/claims.tsv → exit 0（tasks.md 计 1 行，即 01.3 行；claims.tsv 计 3 行，亲读其中 C8 行含点名）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 无
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
复核： 其一成立——test_check_exempt_rejects_self_issued_by_mail 断言“即作者”判红，是 [C5] 既有分支“签发人等于作者”的邮箱变体；test_check_exempt_accepts_directive_expiring_today 断言到期日当天放行，是 [C5]“过期”的当日边界；规格七场景均无对应新增分支。其二成立——运行器新增两条（模块名同名不计同模块其他用例、类名不可点名）同属新增场景 [C8] 的“当”句，01.3 叶行与 C8 登记命令逐字相同且各含两条；01.4 叶行与 C5 登记命令逐字相同且不含豁免两条；两叶均另有命令外回归，口径适用一致。包络 a 至 j 十条各有带 exit 的凭据行，六条注 round-11 与 round-14，四条注 round-15 与 round-16。
