# 审核包络 r3（冻结于派发前）

- changed: r2 之后的修订：`changes/01-gates/tasks.md`（01.1、01.3、01.6 的锚与命令）、`changes/01-gates/design.md`（叶形行定义、分支与负锚对应）、`changes/01-gates/acceptance/closure.tsv`（01.3 行）、`scripts/claims.py`（空命令判红、逐字相等）、`scripts/runner.py`（失败汇总为权威）、`tests/test_wiring.py`、`tests/test_runner.py`
- invariants:
  - b 每个叶行的验证命令逐字点名全部正锚与负锚，负锚覆盖契约场景里的每个拒绝分支；消费者锚为“路径#记号”写法；“叶形行”在域 design 有定义且与 leaf.py 的正则同口径
  - g 叶行无验证命令时 claims 判红；登记命令仅在叶命令前后加了内容时判“须逐字相等”；unittest 警告正文含独占 ok 而真实结果为 FAIL 时 runner 记为失败
  - h closure 账行 01.3 的 e2e 锚是接受真实 unittest 的用例，失败锚是伪造计数的负例
- exclusions: a、c、d、e、f 已在前两轮取证，不重验；尚未落地的五个模块的内部实现；归档变更；在飞变更 unsupported-engines
- probe-budget: 每条不变量至多 3 个探针，命令总数至多 8 条
- stop: 三条不变量各有带 exit 的凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
