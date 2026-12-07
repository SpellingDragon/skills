# Proposal: 01-wave-core

## 边界与依赖

- 依赖：无。
- 被依赖方：02-hooks、03-docs。
- 接口面：`wave.summary(change)`（供 leaf 接入）与 `wave.py <change>` 命令（经 `validate.sh wave` 接线，接线行归 Ω 单写）。
- 禁止：改叶完成判定；写任何文件（只读计算）。

## 现状与目标

长程运行中无就绪集/理论并发度可查。目标：新增 `wave`，按严格语法算就绪叶、宽度与 DISPATCH 建议；依赖声明不可解析即具名报错。
