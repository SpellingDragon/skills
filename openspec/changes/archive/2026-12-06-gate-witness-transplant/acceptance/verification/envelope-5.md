# 审核包络 r5（冻结于派发前）

- changed: S5 收口前的两处勘误：`tests/test_symptom.py` 的 S2 夹具（补 observations 与 convergence 两行）、`acceptance/red/symptom-day1.log`（追加勘误后复红的记录）、`proposal.md` 的 S2 勘误注、`design.md`（01.2 触碰集与自审记录）、`changes/01-gates/design.md`（01.1 与 01.2 口径）、`ORCHESTRATION.md` 台账
- invariants:
  - k S2 夹具带 observations 与 convergence 两行并指向独立的包络文件；它在基线 verify 上为红，`scripts/verify.py` 相对 c371c66 零改动；首日日志含勘误后复红的记录
  - l 01.1 的域内口径写明四件事：解析与字段顺序无关、命令块接受无序列表或围栏代码块、observations 与 convergence 仍为末轮必填、不变量的凭据可在报告或包络文件
  - m 01.2 的触碰集含 `scripts/verdict.py`，口径写明判决经 verdict 的 fail 与 ok、规则号的取法、以 `OSMP_DEGRADE` 做降级
- exclusions: 其余规划内容（前四轮已取证）；脚本面；归档变更；在飞变更 unsupported-engines
- probe-budget: 命令至多 5 条
- stop: 三条不变量各有凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
