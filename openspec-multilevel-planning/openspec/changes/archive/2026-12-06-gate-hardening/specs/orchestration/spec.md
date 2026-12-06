# orchestration：gate-hardening

#### Scenario: 直译锚第一天红
- 当在 S5 收口时运行 `python3 -m unittest tests.test_hardening -v`
- 则 T1 至 T8 八条均失败，失败输出存入 `acceptance/red/hardening-day1.log`

#### Scenario: 叶完成只经脚本
- 当任一叶完成时
- 则 `validate.sh leaf done changes/<域> <叶号>` 退出 0，凭据入 `acceptance/ledger.tsv` 并带当时的工作树哈希
- 且手改 checkbox 会使 `validate.sh sub changes/<域>` 转红；哈希已变的凭据须复跑通过才续命

#### Scenario: 收尾凭据齐备
- 当全部叶 done
- 则 F1 基线之外零改动，F2 自测与 `tests/` 全绿，F3 `claims f`、`closure`、`verify f` 通过
