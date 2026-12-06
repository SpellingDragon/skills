# Proposal: gate-witness-transplant — 门禁见证移植

## Why

用户裁定（2026-12-06）：“完成对本地skill的移植。遵循当前的方法论，完成对方法论的优化”。对象是 openspec-multilevel-planning 自身的检查器。

症状（本轮探针实测，S1 已确认）：

- S1 零真实断言的证据能过 claims 的 F 阶段门：测试文件只有一行注释、命令是 grep 冒充，`claims … f` exit 0。
- S2 verify 对 r8/r9：实质在场、字形不合，11 条 FAIL（独立包络文件与带 exit 的命令块不被识别）。勘误（2026-12-06）：直译夹具初稿漏了 observations 与 convergence 两行，它们是实质要求而非字形问题；补上后在基线 verify 上复红，凭据见 `acceptance/red/symptom-day1.log`。
- S3 review 只认域内字样：叶行不带锚、验证命令为空，只要 tasks.md 另有一行“正锚 负锚 消费者锚”，`sub` 14/0 通过。（更正：真把锚删光时 `sub` 是红的；弱点是全文件字样而非逐叶判定。）

必答一问：“这一整套做完，原话还会发生吗？”不会。S1 由命令归属与测试声明解析封住，S2 由包络文件校验封住，S3 由逐叶锚与非空验证判定封住。仍会发生的只剩语义审者层的空壳，不在本变更范围。

## What Changes

- 证据的判定依据从“字样在场、作者举证”升到“绑来源”：运行器进程的事件流、解析出的测试声明、包络文件、逐叶锚。
- 新增元门 checkcov：规则降级后对应测试必须变红；规则须登记，未登记即红。
- 新增带期限的豁免指令与契约常数闭合。
- 测试载体从 bash 自测的内联样例扩展为 `tests/` 下的 unittest（直译锚与各模块回归）。

## 裁剪面（S1 裁决）

- 落点：skill 目录建 git 仓与 OpenSpec，变更与代码同仓，基线提交 c371c66。
- 规模：六叶（T5、T2、T1、T3、T4，加 review 逐叶锚），单域。
- 运行器：unittest、cargo test、vitest、pytest、go test 五种全支持。

## Capabilities

- `gates`：门禁见证，契约见 `changes/01-gates/specs/gates/spec.md`。

## Impact

- 改 `scripts/` 下检查器与它们的调用方式；`SKILL.md` 等文档随代码更新。
- 归档变更不追溯。在飞变更首次使用新门时须补包络文件。
