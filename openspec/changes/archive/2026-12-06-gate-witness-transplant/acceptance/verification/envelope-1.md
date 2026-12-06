# 审核包络 r1（冻结于派发前）

- changed: 本变更的规划四件套与域四件套、账目、`scripts/runner.py`（W0 切片）、`scripts/claims.py` 的 runner 接入、`scripts/validate.sh` 自测样例、`tests/test_symptom.py`
- invariants:
  - a 一级 tasks 只编排：每行匹配 F 行或 changes/ 引用，不含叶
  - b 每个叶行的验证命令逐字点名正锚与负锚用例，三种锚在同一行
  - c closure 账行六叶齐全，entry_symbol 是各模块将声明的入口
  - d claims 七条 pending 均指向域内存在的叶，与 design 的 [C1]–[C7] 一一对应
  - e runner 接入后自测全绿，且未削弱既有判定（缺变异的负例仍被拦）
  - f 症状测试三条在首日日志全红，当前 S1 转绿、S2 与 S3 仍红
- exclusions: 归档变更；在飞变更 unsupported-engines；其他项目对这些脚本的用法；Lauren Tan 资料的准确性
- probe-budget: 每条不变量至多 3 个探针，命令总数至多 25 条
- stop: 六条不变量各有带 exit 的凭据；blocker 逐条挂不变量与最小反例； observations 逐条列明
