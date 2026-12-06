# Proposal: 01-gates — 门禁见证

## 边界与依赖

- 依赖：无外部域。本域只依赖仓内基线 c371c66 与 `leaf.py` 的完成协议。
- 被依赖方：无。一级编排经 `validate.sh` 的各子命令消费本域模块。
- 接口面：`runner.run_claim(command, test, cwd)`、`exempt.check(domain_dir)`、`constants.main`、`anchors.main`、`checkcov.main`、`verify.main`。
- 禁止：改归档变更的验收口径；改 `leaf.py`；代理写 `validate.sh` 与 `claims.py`。

## 职责

六叶对应六道判定，每叶一个模块加一份测试。症状与必答一问见一级 proposal。
