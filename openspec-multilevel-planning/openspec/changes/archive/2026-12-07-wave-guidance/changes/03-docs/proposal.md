# Proposal: 03-docs

## 边界与依赖

- 依赖：01-wave-core、02-hooks。
- 被依赖方：无。
- 接口面：`SKILL.md` 的 ⚙ 列表、`apply-orchestration.md` §九 的调度句；接线测试 `tests/test_docs_wiring.py`。
- 禁止：改脚本行为。

## 现状与目标

SKILL 的 ⚙ 列表无 wave 行，apply §九 无回收后先跑 wave 的句。目标：接线两处文档，并以接线测试钉住。
