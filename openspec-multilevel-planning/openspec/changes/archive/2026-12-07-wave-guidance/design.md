# Design: wave-guidance

## D1 症状与修法

| 症状 | 修法 | 落点 |
|---|---|---|
| N1 无就绪集/宽度 | 新 `scripts/wave.py`：按严格语法算就绪集、宽度与 DISPATCH 建议；`validate.sh wave <change>` 接线 | 01.1 |
| N2 回报时刻无提示 | `leaf done` 成功后追加并发提示；`leaf status` 附 WAVE 摘要；全完零建议 | 02.1 |
| N3 文档未接线 | SKILL 的 ⚙ 列表加 wave 行；apply §九 补「回收后先跑 wave，就绪≥2 时并发派发」 | 03.1 |

## D2 域表（依赖列严格语法：`无` 或 `NN-域` / `NN-域#叶号`，以 `、` 分隔）

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-wave-core | 就绪集/宽度/DISPATCH 计算与语法校验 | 无 | 02、03 | `wave.summary` | 改叶完成判定 |
| 02-hooks | done/status 的并发提示接入 | 01-wave-core | 03 | `leaf.cmd_done`、`leaf.cmd_status` 输出 | 让提示成为失败或阻断完成 |
| 03-docs | 文档接线与接线测试 | 01-wave-core、02-hooks | 无 | `SKILL.md`、`apply-orchestration.md` | 改脚本行为 |

## D3 波次表

| 波 | 内容 | 执行者 | 解锁 |
|---|---|---|---|
| W0 | 直译锚红（tests/test_wave_direct.py 四条 W1–W4）、口径定稿 | Ω | S5 通过 |
| W1 | 01.1 | implement ×1 | W0 入 main |
| W2 | 02.1 | implement ×1 | 01.1 入 main |
| W3 | 03.1（文档，含接线测试） | implement ×1 | 02.1 入 main |
| W4 | F1 至 F4 | Ω | 全叶 done |

共 3 叶。02 导入 01 的计算函数，03 的接线测试依赖 01 与 02 的最终行为——按导入闭包串行。本变更自身 D2 即严格语法的首个样本（狗食）。

## D4 合并规则

- 触碰集：01 = {`scripts/wave.py`, `tests/test_wave.py`, `scripts/rules.tsv`}；02 = {`scripts/leaf.py`, `tests/test_wave_hooks.py`}；03 = {`scripts/validate.sh`? 不——validate.sh 归 Ω, `SKILL.md`, `apply-orchestration.md`, `tests/test_docs_wiring.py`}。
- 导入关系：`wave.py` 导入 leaf（LEAF/command_of）与 verdict；`leaf.py` 导入 wave（summary）与 runner/verdict；`validate.sh` 经 `validate.sh wave` 调 wave.py（Ω 单写一行接线）。
- Ω 单写：`scripts/validate.sh`、`tests/test_wave_direct.py`、本变更的登记表与台账。

## D5 三级验收

- 一级：`tasks.md` 的 F 行，含直译锚红转绿双证据与独立复审。
- 域级：spec 场景映射到 tests 具名测试；三域各建 closure/derived。
- 叶级：α⁺/α⁻/αᶜ 随叶行冻结；完成只经 `leaf done`。

## 约束（[Cn] 对应 `acceptance/claims.tsv`）

- [C24] wave MUST 按叶行 `⇥` 与 D2 依赖列的严格语法计算就绪集与宽度；不可解析即具名报错，不得静默当作无前置。
- [C25] leaf 完成路径 MUST 在 done 成功后与 status 中给出并发提示（就绪≥1 列可并派集合），全完零建议；提示为 warn 级，不影响完成判定。
- [C26] 文档 MUST 把 wave 接入调度闭环：SKILL 的 ⚙ 列表含 wave，apply §九 写明回收后先跑 wave、就绪≥2 时并发派发。

## 自审记录（S5）

- 待 S5 填写。
