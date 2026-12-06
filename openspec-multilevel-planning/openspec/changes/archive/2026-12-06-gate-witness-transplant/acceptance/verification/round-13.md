verifier: 独立只读验证者（≠实施者）
scope: 仅 h checkcov：登记规则被降级时对应负例变红；有判决而未登记判红
inputs: checkcov.py 58-64、66-107、115-177；verdict.py 全文；rules.tsv 全文；tests/test_checkcov.py 28-79
not-given: checkcov.py 1-57（ROOT、parse_table、negative_file、declares 定义）；test_checkcov.py 1-27（ROGUE 常量）；openspec 目录；scripts 下其余模块
commands:
- python3 -m unittest tests.test_checkcov -v 2&gt1 | tail -n 5 → exit 未取（tail 管道；读数 Ran 4 tests, OK）
- python3 scripts/checkcov.py scripts/rules.tsv → exit 0（两行 PASS：降级未被测出、判决未登记 均降级被测出）
- /tmp/osmp-h-probe.4s0C9c 复制树登记表追加一行指向恒通过用例的无负例规则后跑同命令 → exit 1（FAIL checkcov:探针规则 降级未被测出；原两行仍 PASS）
envelope: openspec/changes/gate-witness-transplant/acceptance/verification/envelope-7.md
frontier: 空
observations: judge_unregistered 只扫登记表里出现过的模块（第 142 行遍历 rows 的 module 列），不扫 scripts 下全部模块，未入表模块的判决不在判定范围；降级判定为子串匹配（verdict.py 第 17 行 target in msg）而非尾部定串精确匹配，规则号互为子串时会连带降级，当前两条规则号互不为子串；rules_of 只认末位占位之后的尾部定串为规则号，checkcov.py 自身仅“降级未被测出”一条可被提取；run_negative 的 cwd 为 ROOT，其定义未读，复制树子进程行为与仓库一致属推断；git status 显示 scripts/claims.py、validate.sh、verify.py 有改动，非本验证引入，调用前未取基线
convergence: envelope-covered=未核（openspec 禁读，无一手数据）；prior-root-causes=未核；frontier=空；observations=5 条
verdict: 放行
h：证据——run_negative 第 60 至 62 行以 env 向子进程注入 OSMP_DEGRADE，无任何文件写入，verdict.py 第 16 至 18 行据此降级；真实表两条登记规则均“降级被测出”，探针确认无负例的登记规则判红，四个用例断言分明（clean 返回 0；kills 断言非 0 且含“降级未被测出”；flags 断言非 0 且含“判决未登记”；always_passes 恒 True 作靶）；未核查——checkcov.py 1 至 57、tests 1 至 27、openspec、scripts 其余模块是否有未登记判决，“未入表模块不报红”的反例仅为代码推导未实跑（工具配额已尽）；若契约要求扫 scripts 全部模块，则后半句仅在表内模块范围成立。
