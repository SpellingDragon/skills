verifier: 独立只读验证者（≠规划者）
scope: 只核不变量 d，抽样 03.1、04.1、06.2 三条叶行的锚与验证命令，以及 06 域 BACKFILL_TARGET 写法；只读，未改任何文件。
inputs: /tmp/gh-evidence.md 第 1 至 4 节；03-runner-identity、04-ledger-freshness、06-backfill-anchors 三域 tasks.md；scripts/claims.py 与 scripts/anchors.py 的 grep 命中行；06 design.md 第 22、24 行。
not-given: 06 design.md“测试写法约束”一节正文（我用繁体字串检索无命中，未读到）；tests/test_backfill.py 与域内 tests 目录均不存在；tests/test_runner.py、tests/test_freshness.py 用例体未读；scripts/validate.sh 的 leaf.py 命中未自核；envelope 文件未读。
commands:
- Read 证据表与 03、04、06 三域 tasks.md → 读到（03.1 四锚、04.1 三锚、06.2 二锚逐字都在各自命令里，正负锚归类与证据表一致）
- ls 域目录与证据表 → exit 0（六个域目录齐全，证据表在）
- Bash 合并检索 → exit 1（claims.py 的 run_claim 三处命中 27、117、194；anchors.py 的 cmd_domain 两处命中 115、156；design 标题检索 exit 1；bishop 目标目录本机存在；test_backfill.py 不存在）
envelope: acceptance/verification/envelope-1.md
frontier:
非空
不变量 d 于 04.1→证据表第 4 节引口径“tree 为 nogit 的凭据每次都复跑”，而 04.1 叶文写“非 git 目录记 nogit 且不复跑”（口径原文我未自核）→最小反例：非 git 目录下已勾叶，用例按叶文固化不复跑并通过，即与上级口径相反。
不变量 d 于 06.2 负锚→design 一节未读到，测试文件尚不存在，仅 design 第 22 行可见“断言 exit 0 且无 FAIL”，这是正锚断言→最小反例：负锚用例若只断言报告模式出现未确认消费者，则与 06.1 的 test_backfill_flags_unresolved_consumer 同质，不是 06.2 自己的拒绝路径。
observations: 三条叶行锚名全部在命令里，BACKFILL_TARGET 前缀不影响这一判定；03.1 消费者锚自核成立，claims.py 第 117、194 行调用 run_claim 并取其裁决；06.2 至 06.8 七叶消费者锚同为 scripts/anchors.py 的 cmd_domain，靠各自的 BACKFILL_TARGET 区分；06 域命令用本机绝对路径，design 第 24 行自述离开本机不可复跑。
convergence: envelope-covered=no;prior-root-causes=open;frontier=open;observations=open
verdict: 部分
d：三条叶行的锚名都进命令，03.1 消费者锚实核为真消费；06.2 负锚断言与 04.1 的 nogit 口径冲突未闭环，06 域命令仅本机可跑，故部分放行。
