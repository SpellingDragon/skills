# Proposal: 02-runner-compat

## 边界与依赖

- 依赖：无（基线为当前 main）。
- 被依赖方：01-leaf-gate（完成门复用判定）、04-replay-suite。
- 接口面：`runner.run_claim`（签名不变）、`runner.declared` 语义（遍历全部目标模块）、PATH 赋值口径；若 01 需要批量事件接口，由本域提供 `runner.run_all`。
- 禁止：把运行器身份解析降级为「按命令内 PATH 解析」；放松事件归属与退出码语义。

## 现状与目标

`run_claim` 拒绝一切命令前置 PATH（[runner.py:288](file://$HOME/.qoder/skills/openspec-multilevel-planning/scripts/runner.py#L288)），真实工具链前缀命令（主仓 08 域 `PATH="$HOME/.cargo/bin:$PATH" … cargo test`）实测被拒；`declared()` 只取 `targets[0]`（runner.py:644），多模块命令的次模块用例实测未声明。目标：前缀放宽而身份不放（转发器仍以原始 PATH 解析运行器绝对路径），声明遍历全部目标模块。
