# Design: completion-gate-hardening

## D1 症状与修法

门 = 产物 + 谓词 + 证人。本轮五条症状全部来自用户 2026-12-06 的实测复核，各有一条用户原话与一条探针读数（见 proposal）。每条修法溯源到一条症状；追不到的不做。

| 症状 | 修法 | 落点 |
|---|---|---|
| T1 叶完成门弱 | `leaf done/guard` 对未标非测试的叶行复用运行器判定：问题/空转/未声明/失败任一即拒，通过才勾/续凭据 | 01.1 |
| T1′ 非测试命令无出口 | 叶行显式分类「验证（非测试）：」：`leaf.command_of` 识别，`leaf done/guard` 走分类路径（照跑、记分类、不再要求事件与声明），`anchors` 空转判据同认 | 01.1 |
| T2 工具链前缀被拒 | runner 接受 PATH 赋值前缀（含 prepend）作为子进程环境；运行器身份仍按调用时原始 PATH 解析为绝对路径；前置的同名假运行器不被执行或采信 | 02.1 |
| T3 多模块声明 | `declared()` 的 unittest 分支遍历命令点名的全部目标模块 | 02.1 |
| T4 包络无哈希 | 轮次报告的 envelope 指针带 `sha256:<hex>` 内容绑定；`verify f` 校验，不符或缺失即判不可读 | 03.1 |
| T5 正例无覆盖 | `tests/test_replay.py`：以真实命令形状（工具链前缀、多模块 unittest、非测试分类叶、归档 unittest 命令）为正例回放，与负例覆盖并列 | 04.1 |

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-leaf-gate | 完成门复用运行器与非测试显式分类 | 02 入主干（leaf 的判定复用 runner） | 04 | `leaf.cmd_done`、`anchors.judge_runner` | 改运行器判定口径本身 |
| 02-runner-compat | 工具链前缀与多模块声明 | 无 | 01、04 | `runner.run_claim`（签名不变） | 放松运行器身份来源 |
| 03-verify-envelope | 包络内容哈希 | 01 入主干（同 rules.tsv） | 04 | `verify.judge_latest` | 改包络五键语义 |
| 04-replay-suite | 正例回放集 | 01、02、03 入主干 | 无 | `tests/test_replay.py` | 跑重型构建 |

## D3 波次表

| 波 | 内容 | 执行者 | 解锁 |
|---|---|---|---|
| W0 | 直译锚红（tests/test_completion.py 六条 L1/L2/R1/R2/V1/P1）、口径定稿 | Ω | S5 通过 |
| W1 | 01.1 ∥ 02.1 | implement ×2 | W0 入 main |
| W2 | 03.1 | implement ×1 | W1 全部入 main |
| W3 | 04.1 | implement ×1 | W2 入 main |
| W4 | F1 至 F4 | Ω | 全叶 done |

共 4 叶。01 与 02 的写面不相交，但 01 复用 02 的判定，故 01 的测试在 02 落地前可能红——按「一方所写的文件在另一方的导入闭包里即须串行」的口径，01 的测试导入 runner（现行 tests 已如此），01 等 02 入主干。03 与 01 同改 `scripts/rules.tsv`，须串行排在其后。04 只读脚本行为、写新测试文件，排最后。

## D4 合并规则

- 触碰集：01 = {`scripts/leaf.py`, `scripts/anchors.py`, `scripts/rules.tsv`, `tests/test_freshness.py`, `tests/test_anchors.py`, `tests/test_leaf_gate.py`}；02 = {`scripts/runner.py`, `tests/test_runner.py`}；03 = {`scripts/verify.py`, `scripts/rules.tsv`, `tests/test_verify.py`}；04 = {`tests/test_replay.py`, `tests/test_completion.py` 只读}。
- 导入关系（grep 实证）：`leaf.py` 导入标准库、verdict 与 runner（完成后落实）；`anchors.py` 导入 leaf、runner、verdict；`runner.py` 只导入标准库；`verify.py` 导入 envelope、verdict；`claims.py` 导入 exempt、leaf、runner、verdict；`exempt.py` 导入 leaf、verdict；`backfill-anchors.py` 导入 anchors、leaf、verdict。测试侧：`tests/test_completion.py` 导入 kernel 判定（leaf/runner/verify）与其 `tests.test_verify` 的夹具常量；`tests/test_leaf_gate.py`、`tests/test_replay.py` 导入被测入口。
- 01 新增的叶判决规则须入 `rules.tsv` 并配击杀负例（负例落 `tests/test_freshness.py`）；03 的新规则负例落 `tests/test_verify.py`。checkcov 扫表所在目录下全部引用判决出口的模块，01、03 落地后须各自保持 `checkcov` 全绿。
- Ω 单写：`tests/test_completion.py`、`tests/test_hardening.py`、`tests/test_wiring.py`、`scripts/validate.sh`、本变更的登记表与台账。

## D5 三级验收

- 一级：`tasks.md` 的 F 行，含直译锚红转绿双证据与独立复审。
- 域级：spec 场景映射到 tests 的具名测试；每个域建 `acceptance/closure.tsv` 与 `derived.tsv`。
- 叶级：α⁺ 点名测试加命令；α⁻ 具名拒绝路径测试；αᶜ 生产入口调用凭据；完成只经 `leaf done`。

## 约束（[Cn] 对应 `acceptance/claims.tsv`）

- [C19] leaf MUST 在 done/guard 对未标「验证（非测试）」的叶行复用运行器判定（问题/空转/声明/退出码），通过才勾选或续凭据；标记者走显式分类路径。
- [C20] runner MUST 接受 PATH 赋值前缀（含 prepend）作为子进程环境，运行器身份仍按原始 PATH 解析为绝对路径；前置的同名假运行器不得被执行或采信。
- [C21] runner 的 unittest 声明解析 MUST 遍历命令点名的全部目标模块。
- [C22] verify MUST 校验轮次报告所引包络的内容哈希（`sha256:` 绑定），缺失或不等即判不可读。
- [C23] 自测 MUST 含真实命令形状的正例回放集，与负例覆盖并列。

## 自审记录（S5）

- 待 S5 填写。
