# Proposal: completion-gate-hardening

## Why

上一轮 gate-hardening 之后，用户对本版技能做了实测复核（2026-12-06），确认五条仍存的差距（用户原话）：

1. 「`leaf done` 直接 `shell=True` 跑叶行命令，没有复用 runner 的“运行器事件归属 + 测试声明”判定」——合成叶行 `python3 -m unittest nope -v; true` 实测 exit 0、被勾、台账留通过凭据；官方完成路径成了最弱门。
2. 「runner 明确拒绝“命令前置 PATH”，而归档里 22 条 cargo 命令正是用 `PATH="$HOME/.rustup/...:$PATH"` 指定工具链」——实测该形状返回“命令前置 PATH，运行器身份不可信”；转发器已把运行器固化为原始 PATH 解析的绝对路径，这条 blanket rejection 过强。
3. 「声明解析只看第一个目标模块」——`python3 -m unittest A B -v` 中属于 B 的用例实测 `declared=False`。
4. 「给 verify 的包络加内容哈希」。
5. 「负例覆盖不等于正例兼容」——「把归档真实命令作为正例回放集，补进自测，与负例覆盖并列」。

## 症状探针（Ω 实测复现，2026-12-06）

| 症状 | 探针 | 现读数 |
|---|---|---|
| T1 叶完成门弱 | 合成叶行 `python3 -m unittest nope -v; true` 跑 `leaf done` | exit 0、已勾、台账写通过凭据 |
| T2 工具链前缀被拒 | `PATH="$HOME/.cargo/bin:$PATH" cargo test …` 过 `run_claim` | problem=命令前置 PATH，运行器身份不可信 |
| T3 多模块声明 | `python3 -m unittest tests.test_verdict tests.test_checkcov -v` 点第二模块用例 | declared=False |
| T4 包络无哈希 | 改包络一字节后跑 verify f | 包络无内容绑定，无从检出 |
| T5 正例无覆盖 | 自测全部为负例/夹具，真实命令形状无正例回放 | 119 条降级全红不证明合法命令可过 |

## 裁剪面（用户裁决 2026-12-06）

- 四条全做：叶完成门复用运行器 + 非测试显式分类（L1/L2）、工具链前缀与多模块声明（R1/R2）、包络内容哈希（V1）、正例回放集（P1）；种子缺陷实验与第三方变异按用户原话「再考虑」留待后续。
- 非测试类验证命令的显式分类：叶行显式标注「—— 验证（非测试）：」，`leaf done/guard` 与 `anchors` 空转判据一致认此分类（两门同认，避免自相矛盾）。
- 单变更多域、严格按技能执行。

## Capabilities

- gates：新增 [C19] 至 [C23]（续主 gates spec 编号，主规格现至 [C18]）；修改 [C3]（包络校验增加内容哈希）、[C12]（前置 PATH 放宽）、[C15]（空转判据增加非测试分类例外）与 [C17]（管道场景的「前置 PATH 拒绝照旧」一款随 [C12] 一并修改）的语义。
- orchestration：直译锚第一天红、完成门经运行器、收尾凭据齐备。

## Impact

- 脚本：`scripts/leaf.py`、`scripts/anchors.py`、`scripts/runner.py`、`scripts/verify.py`、`scripts/rules.tsv`；测试：`tests/test_leaf_gate.py`（新）、`tests/test_runner.py`、`tests/test_verify.py`、`tests/test_replay.py`（新）、`tests/test_completion.py`（Ω 的直译锚）。
- 契约变更：`[C12]` 由「前置 PATH 整条拒绝」改为「允许、身份仍按原始 PATH、前置假运行器不被采信」；`[C15]` 的空转判据对「验证（非测试）」叶行豁免。
