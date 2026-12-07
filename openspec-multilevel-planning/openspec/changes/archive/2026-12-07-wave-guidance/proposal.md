# Proposal: wave-guidance

## Why

用户原话（2026-12-07）：

> 目前的skill，还会出现长程运行后需要我主动提醒充分并发执行的情况。感觉需要有一个工具在接到子代理回报时，检查完成情况、计算理论并发度，引导主agent充分并发推进。

现状：M' 调度循环（apply §九）有「任一单完 → 重算就绪集当场补派（释放=触发）」的散文纪律，但没有可执行的工具；`leaf status/done` 只报叶状态，不算就绪集与理论并发度，长程运行中 Ω 靠自觉、漂移后靠用户提醒。

## 症状与验收锚

| 症状 | 探针（实现前） | 落点 |
|---|---|---|
| N1 无就绪集/宽度可查 | `wave` 子命令不存在；leaf status 只列已勾/未勾 | 01.1 |
| N2 回报时刻无自动提示 | `leaf done` 成功输出只有 PASS 行，无并发建议 | 02.1 |
| N3 文档未接线 | SKILL 的 ⚙ 列表无 wave，apply §九 无回收后先跑 wave 的句 | 03.1 |

直译锚（tests/test_wave_direct.py，W0 首日六红档之外的 W1–W4 四条）：
- W1 4 叶 DAG（a、b 无前置；c 依赖 a；d 依赖 a∧b）：开工就绪 {a,b} 宽度 2 并给 DISPATCH；a 完 → {b,c}；b 完 → {c,d}；全完宽度 0。
- W2 依赖声明不可解析 → 具名报错（负例），不得静默当作无前置。
- W3 `leaf done` 成功后自动追加并发提示（就绪 ≥1 时列可并派集合）；`leaf status` 附同一摘要。
- W4 全完的变更 → 「无就绪叶」且零派发建议。

## 裁剪面（用户裁决 2026-12-07）

- 报告 + 接入点，**仅引导**（warn 级，不过门；单叶就绪是合法态）。
- 依赖数据源：叶行 `⇥ 01.1∧02.1` 的严格子集 + D2 依赖列的严格语法；`wave` 兼作语法校验，不可解析即具名报错。
- 单变更多域；W1–W4 即验收面。

## Capabilities

- gates：新增 [C24]（就绪集/宽度按严格语法计算，不可解析具名）、[C25]（完成后并发提示，全完零建议）。
- orchestration：直译锚第一天红、回收后先跑 wave、收尾凭据齐备。

## Impact

- 新增 `scripts/wave.py`、`tests/test_wave.py`、`tests/test_wave_hooks.py`、`tests/test_docs_wiring.py`；修改 `scripts/leaf.py`、`scripts/rules.tsv`、`SKILL.md`、`apply-orchestration.md`；Ω 单写 `tests/test_wave_direct.py`。
