# 审核包络 r4（冻结于派发前）

- changed: r3 之后的规划修订：`changes/01-gates/specs/gates/spec.md`（场景 C4 与 C7 各补一个拒绝条件）、`changes/01-gates/tasks.md`（01.2 的正锚与命令）、`changes/01-gates/acceptance/closure.tsv`（01.2 行）、`changes/01-gates/design.md`（01.2 口径）
- invariants:
  - i 契约六个场景的每个拒绝条件都能对到对应叶行的某个负锚，且六个叶行的正锚都是接受性用例
  - j 账行 01.2 的 e2e 锚与失败锚，与叶行 01.2 的正锚、负锚一致
- exclusions: 其余五条账行；脚本面；归档变更；在飞变更 unsupported-engines
- probe-budget: 命令至多 4 条
- stop: 两条不变量各有凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
