# gates：02-plan-ir-compiler

#### Scenario: 计划真源归一化与规划期反模式静态拦截 [C31]
- 当 加载 plan.json 或等价 plan.yaml 并执行规划期校验
- 则 归一化语义哈希相等，静态拦截无症状溯源叶、指向测试的消费者锚、含 mock 的症状锚与依赖环

#### Scenario: 向下单向确定性编译兼容物理门禁且防手改漂移 [C32]
- 当 从合法 Plan IR 编译物理层 OpenSpec 产物并执行漂移检查
- 则 生成产物 100% 通过 validate.sh review 与 witness.py，保留台账已证勾选态并拦截任何人工私改派生文件
