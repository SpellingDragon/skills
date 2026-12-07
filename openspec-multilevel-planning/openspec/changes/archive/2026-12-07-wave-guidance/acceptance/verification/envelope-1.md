# 审核包络 r1（wave-guidance，冻结于派发前）

- changed: 新变更 wave-guidance 的四件套与三个域四件套；`tests/test_wave_direct.py` 四条直译锚（首日红档 `acceptance/red/wave-day1.log`）；`acceptance/claims.tsv`（[C24]–[C26] pending）；`scripts/validate.sh` 的 wave 分派接线（Ω 单写）。
- invariants:
  - a 三症状（N1 无就绪集可查、N2 回报无提示、N3 文档未接线）各有原话/探针与落点叶（design D1）
  - b 契约场景与域 design 口径一致；严格语法（叶行 `⇥`、D2 依赖列）在 01 design、01 spec、叶行与测试四处同名；[C24]–[C26] 与 spec 场景对得上
  - c 依赖与波次无环：02 等 01（导入 summary）、03 等 01/02（接线测试读最终行为）；写面相交处已注明；validate.sh 接线归 Ω 且已落地
  - d 三个叶行三锚在修复后能成立（含消费锚 `scripts/validate.sh#wave.py`，接线已在 validate.sh 中）
  - e 没有削弱实质要求：提示为 warn 级、不改变完成判定与凭据；依赖不可解析即具名判红，不得静默当无前置
- exclusions: 代码实现细节；主仓变更
- probe-budget: 每条不变量至多 2 个探针，命令总数至多 8 条
- stop: 五条不变量各有带 exit 的凭据或挂 blocker；frontier 空
