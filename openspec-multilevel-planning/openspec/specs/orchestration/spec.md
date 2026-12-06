# orchestration：completion-gate-hardening

#### Scenario: 直译锚第一天红
- 当在 S5 收口时运行 `python3 -m unittest tests.test_completion -v`
- 则 L1、L2、R1、R2、V1、P1 六条直译锚均失败，失败输出存入 `acceptance/red/completion-day1.log`

#### Scenario: 完成门经运行器
- 当叶行验证命令是测试类且未标「验证（非测试）」
- 则 `leaf done` 只在运行器事件非空、用例声明在案、退出码 0 且无失败时勾选并留凭据；合成命令、空转命令与未声明用例一律拒绝；guard 复跑同判

#### Scenario: 收尾凭据齐备
- 当全部叶 done
- 则 F1 基线之外零改动，F2 自测与 `tests/` 全绿，F3 `claims f`、`closure`、`verify f` 通过
