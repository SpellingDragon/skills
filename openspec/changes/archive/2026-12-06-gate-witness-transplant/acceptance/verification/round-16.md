verifier: 独立只读验证者（≠实施者）
scope: g 豁免判定与两条新回归；h checkcov 未登记判决的扫描范围与四处文档表述；i 两份文档不再要求内联包络字段、约束清单与规格场景、登记表三方对应；f verify 以编号最大轮次为末轮
inputs: scripts/verify.py 240-247；scripts/exempt.py 123-135；tests/test_exempt.py 133-148；scripts/checkcov.py 138-156；01-gates/specs/gates/spec.md 全文；design.md 35-44；01-gates/design.md 第10行；SKILL.md 第84行；acceptance/claims.tsv 全文；夹具 /tmp/gwt-f-probe/two 与 two-rev
not-given: a、b、c、d、e、j 六条凭据行未亲核；上轮处置中 S3 首日红凭据补证、一致性判定四分支回归、包络七份改六份、claims 门源文件哈希四项未亲核，点名匹配收窄只核到登记表 C8 一行；apply-orchestration.md 全文未读；包络、台账、acceptance/verification 未读
commands:
- 命令1（unittest tests.test_exempt，与命令2同一 shell 顺序执行）→ exit 0（exit 取自管道 tail；Ran 8 tests，OK）
- 命令2（checkcov.py scripts/rules.tsv）→ exit 0（PASS 降级被测出；PASS 判决未登记降级被测出）
- 命令3（verify.py 夹具 two）→ exit 0（PASS 33 行，FAIL 无）
- 命令4（verify.py 夹具 two-rev）→ exit 1（FAIL 3 行，均为 r2 缺字段 envelope、observations、convergence）；命令5（五文件 grep 四个旧字样）→ exit 1（无匹配）；命令6（三处 C 编号对照）→ 三处均为 C1 至 C8
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 登记表 C5 的 command 只列四个用例，未纳入本轮新增的 rejects_self_issued_by_mail 与 accepts_directive_expiring_today，登记表未随测试文件更新（新发现，未处置，改一行即可）；第二条新用例在 148 行之后的断言体不在点名区间，未读，到期日当天有效凭实现 days 小于 0 才判过期与测试通过佐证；HORIZON 取值与 AUTHOR 第二项为邮箱未读，按用例名推断；“不再要求内联包络字段”只核了命令5的四个字样，其他措辞不能排除
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=open
verdict: 部分
f：verify.py 243 行 latest 取 numbers 末位，247 行只对它按末轮判；完整轮编号较大时 exit 0，完整轮编号较小、另一份只有七个基础字段时 exit 1，FAIL 正落在编号较大的 r2。
g：exempt.py 127 行 days 小于 0 才判过期，当天 days 为 0 不判；129 行超过 HORIZON 判超期；133 行签发人按属于作者集合比对，姓名与邮箱同一路径；新用例一以 AUTHOR 第二项签发，断言退出码非零、输出含“即作者”、valid 为假，新用例二 until 取当日零天。
h：checkcov.py 142 行只扫登记表行中出现过的模块，表外模块不扫；SKILL.md 84 行“表内模块”、spec 12 行、design 40 行、01.2 design 10 行三处“登记表所列模块”，四处与实现一致，旧字样五文件无匹配。
i：[C1] 至 [C8] 在规格场景、约束清单、登记表 id 三方一一对应，[C1] 与 [C2] 共用一个场景但各自成条，[C5] 三项拒绝条件与 [C8] 顶替条件规格与设计对齐，无缺项；四条不变量均有带 exit 的凭据，未放行只因登记表 C5 未纳入两条新回归。
