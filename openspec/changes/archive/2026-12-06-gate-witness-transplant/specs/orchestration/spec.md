# orchestration：gate-witness-transplant

#### Scenario: 直译锚第一天红
- 当在 S5 收口时运行 `python3 -m unittest tests.test_symptom -v`
- 则 S1、S2、S3 三条均失败，失败输出存入 `acceptance/red/symptom-day1.log`

#### Scenario: 叶完成只经脚本
- 当任一叶完成时
- 则 `validate.sh leaf done changes/01-gates <叶号>` 退出 0，凭据入 `acceptance/ledger.tsv`
- 且手改 checkbox 会使 `validate.sh sub changes/01-gates` 转红

#### Scenario: 收尾凭据齐备
- 当全部叶 done
- 则 F1 基线之外零改动，F2 自测与 `tests/` 全绿，F3 `claims f`、`closure`、`verify f` 通过
