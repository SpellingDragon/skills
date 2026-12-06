verifier: 独立只读验证者（≠规划者）
scope: 只核不变量 b；取 03-runner-identity 与 04-ledger-freshness 两域的 specs/gates/spec.md 场景、design.md 口径，对照 tests/test_hardening.py 的 h5、h6；只读，未改任何文件。
inputs: /tmp/gh-evidence-abc.md 第 4、5 节；03 与 04 的 design.md、specs/gates/spec.md；tests/test_hardening.py 第 89 至 120 行；acceptance/verification/envelope-1.md 与 round-3.md（补读，为取 b 原文与前行记录）。
not-given: 03、04 的 proposal.md 与 tasks.md 正文未读，round-3 第 12 行所报 04.1 叶文“非 git 目录记 nogit 且不复跑”未自核；scripts/runner.py 与 scripts/leaf.py 未读，h5、h6 现状为红系按夹具推演，未运行；tests/test_runner.py 在仓根 tests/ 而用例体未读；tests/test_freshness.py 仓内不存在，04 正锚只见 04 design 第 14 行用例名；round-2.md、一级四件套、acceptance/red 日志未读。
commands:
- Read /tmp/gh-evidence-abc.md → 读到第 4 节 h5、h6 用例与第 5 节口径摘录，第 95 至 104 行共 10 条
- Read 03、04 的 design.md → 读到 03 第 5 至 9 行五条口径、04 第 5 至 9 行五条口径，与证据表第 5 节逐字相同，摘录属实
- Read 03、04 的 specs/gates/spec.md → 读到 03 场景 C12“该命令判为不支持”“PATH 追加形式的赋值仍可使用，只作子进程环境”；04 场景 C13 两条“凭据随树失效并复跑”“手改台账不能续命”
- Grep tests/test_hardening.py test_h5、test_h6 → 读到第 99 行 h5 断言 (passed, failed) 等于 (0, 0)，第 109 行台账行只有 7 列且无哈希，第 116 行删 ok，第 120 行 h6 断言 code 等于 1，与证据表第 4 节逐字相同
- Glob 两域目录与全仓 tests → 读到两域目录内无 tests 子目录，test_freshness.py 全仓不存在，test_runner.py 仅在仓根 tests/
envelope: acceptance/verification/envelope-1.md
frontier:
非空
不变量 b 于 04 场景二→04 spec 第 8 至 9 行“手写的通过行，而该叶的验证命令在当前树下并不通过 则 leaf guard 判红”不限定该行有无哈希，04 design 第 7 行只在 tree 不同、缺失、nogit 时复跑，第 16 行测试约束自限于“没有哈希的通过凭据”→最小反例：手写第 8 列填当前 HEAD 哈希的通过行而 ok 已删，守卫判 tree 相同不复跑、exit 0，契约期望 exit 1。
不变量 b 于 h6→tests/test_hardening.py 第 120 行只断言 code 等于 1，04 design 第 14 行正锚 test_guard_reruns_and_renews_stale_ledger_row 只有用例名，tests/test_freshness.py 仓内不存在→最小反例：守卫改成凡已勾叶一律 exit 1 且不复跑，h6 与 04 design 第 15、16 行两个负例全绿，“通过则追加带当前哈希的新凭据”无人把守。
observations: 03 契约第 5 至 6 行与 03 design 第 5 至 6 行逐条相合，h5 回滚后假 python3 打印的 ok 行使 passed 为 1 即红，而“判为不支持”由 03 design 第 14 行用例承担、h5 只断言计数为 (0, 0)，03 的追加形式正锚见 03 design 第 16 行、用例体未读；04 契约第 4 至 5 行三种情形与 04 design 第 7 行相合，h6 走“缺失则复跑、非 0 判红”得 exit 1，回滚后守卫见 exit 0 行放行即红；04 design 第 8 行“最后一条凭据行不是通过行时直接判红，不再复跑”是契约未载的补充，复跑失败后即使树修好也不能自愈、须 leaf done 重记；03 design 第 6 行以“值以 $PATH 开头”判追加形式，带引号的 PATH 写法会被判为前置，design 未言引号处理；round-3 第 12 行所报 04.1 叶文与 04 design 第 7 行 nogit 口径相反一事若属实，叶文亦与契约第 4 行相反，本轮未自核。
convergence: envelope-covered=no;prior-root-causes=open;frontier=open;observations=open
verdict: 部分
b：03 spec 第 5 至 6 行与 03 design 第 5 至 6 行口径一致，04 spec 第 4 至 5 行与 04 design 第 7 行口径一致，h5（第 98 至 99 行）与 h6（第 109、116、120 行）在修法回滚后都重新变红；未闭二处为 04 spec 第 8 行手写行未限哈希而 design 第 7 行哈希相同即不复跑，以及 h6 只钉负向、正锚仅有 04 design 第 14 行用例名而测试文件尚不存在，故部分放行。
