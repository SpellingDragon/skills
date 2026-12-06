# Design: 04-replay-suite

## 口径

- 回放集构成（全部为 python3 夹具，不跑 cargo/外部工具）：
  - 归档命令：从归档变更的域任务清单（`openspec/changes/archive/2026-12-06-gate-witness-transplant/changes/*/tasks.md`）抽取 `验证：` 命令，断言至少抽到一条 `-m unittest` 命令（一级 tasks.md 无 unittest 命令，不得作为唯一来源）；对抽到的命令断言 `runner.split_chain` 可解析且其 unittest 运行器段被 `run_claim` 接受（点名其中首个用例）。
  - 真实形状：用户复核引用的三种形状——工具链前缀 `PATH="<目录>:$PATH" python3 -m unittest …`、多模块 `python3 -m unittest A B …`（用例在次模块）、非测试分类叶（「验证（非测试）：」）。
- 负向对照：前置目录放同名假运行器，事件仍须来自真实运行器（回放集与负例覆盖并列，不是替代）。
- 只调 scripts 的公开判定（run_claim/run_all/leaf.main），不复制其内部逻辑。

## 测试写法约束

- 新增 `tests/test_replay.py`；用例直接调被测入口；夹具用临时目录。
- 归档命令的抽取须容忍锚注记（剥离「（正锚」「；负锚」等面注），与 leaf.command_of 同口径。
