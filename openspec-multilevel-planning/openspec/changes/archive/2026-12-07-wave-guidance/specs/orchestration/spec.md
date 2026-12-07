# orchestration：wave-guidance

#### Scenario: 直译锚第一天红
- 当在 S5 收口时运行 `python3 -m unittest tests.test_wave_direct -v`
- 则 W1、W2、W3、W4 四条直译锚均失败，失败输出存入 `acceptance/red/wave-day1.log`

#### Scenario: 回收后先跑 wave
- 当任一叶完成（子代理回报回收）
- 则 Ω 先跑 `validate.sh wave <change>` 得到最新就绪集与宽度，就绪 ≥2 时按其 DISPATCH 建议并发派发，而非逐叶串行

#### Scenario: 收尾凭据齐备
- 当全部叶 done
- 则 F1 基线之外零改动，F2 自测与 `tests/` 全绿，F3 `claims f`、`closure`、`verify f` 通过
