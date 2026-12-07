# Proposal: 02-hooks

## 边界与依赖

- 依赖：01-wave-core（`wave.summary`）。
- 被依赖方：03-docs。
- 接口面：`leaf.cmd_done`、`leaf.cmd_status` 的输出。
- 禁止：让提示改变叶完成判定或阻断完成；全完时制造派发噪声。

## 现状与目标

`leaf done` 成功只有 PASS 行，回报时刻不提醒并发。目标：done 成功后追加并发提示，status 附 WAVE 摘要；解析失败仅 WARN，不影响完成。
