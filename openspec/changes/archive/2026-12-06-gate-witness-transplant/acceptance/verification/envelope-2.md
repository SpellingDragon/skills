# 审核包络 r2（冻结于派发前）

- changed: r1 之后的规划修订：`changes/01-gates/tasks.md`、`changes/01-gates/specs/gates/spec.md`、`changes/01-gates/design.md`、`design.md`、`ORCHESTRATION.md`；接线修复：`scripts/claims.py`、`scripts/leaf.py` 的共用解析、`scripts/runner.py` 的 unittest 事件接入、`scripts/validate.sh` 自测、`tests/test_wiring.py`、`tests/test_runner.py`
- invariants:
  - a 一级 tasks 只编排，每行是 F 行或 changes/ 引用
  - b 每个叶行的验证命令逐字点名正锚与全部负锚，负锚覆盖契约场景里的每个拒绝分支；消费者锚为“路径#记号”写法
  - c closure 账行恰有六叶，且 01.3 的恢复锚已被 closure 认出
  - d claims 七条 pending 指向域内存在的叶，六个契约场景标题带 [Cn]
  - e 叶行三种锚同行时，claims 在 f 阶段对该行判“命令与叶一致”；自测含 claims 的缺变异负例且全绿
  - f 症状测试当前 S1 绿、S2 与 S3 红；unittest 输出里警告夹在“...”与状态之间时 runner 仍能接到事件
- exclusions: 归档变更；在飞变更 unsupported-engines；尚未落地的五个模块（envelope、checkcov、exempt、constants、anchors）的内部实现；Lauren Tan 资料的准确性
- probe-budget: 每条不变量至多 2 个探针，命令总数至多 16 条
- stop: 六条不变量各有带 exit 的凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
