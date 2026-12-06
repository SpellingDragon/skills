# Proposal: 04-replay-suite

## 边界与依赖

- 依赖：01-leaf-gate、02-runner-compat、03-verify-envelope 入主干。
- 被依赖方：无。
- 接口面：`tests/test_replay.py`（新）。
- 禁止：跑重型构建或外部工具链；改 scripts/。

## 现状与目标

用户原话「负例覆盖不等于正例兼容」：119 条降级全红不证明合法命令可过；「把归档真实命令作为正例回放集，补进自测，与负例覆盖并列」。目标：`tests/test_replay.py` 以归档命令与用户实测的真实形状（工具链前缀、多模块 unittest、非测试分类叶）为正例回放，另留一条伪造运行器形状作负向对照。
