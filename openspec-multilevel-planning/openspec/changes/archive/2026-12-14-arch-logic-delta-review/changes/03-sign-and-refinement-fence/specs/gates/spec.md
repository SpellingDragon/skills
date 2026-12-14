# gates：03-sign-and-refinement-fence

#### Scenario: Parnas 主动审阅 --ack 签字硬门、AST 架构精化围栏与 R01-R43 全覆盖处方闭合 [C40]
- 当 运行 osmp step/sign/done 或校验反模式注册表
- 则 osmp step 不直吐 --ack 明文，osmp sign 缺有效 --ack 拒签并报 R42，osmp done 与收尾门以 AST 实测拦截删除边残留依赖、strict_edges 未声明跨模块暗边与缺失端口符号并报 R43，R01-R43 注册表与 checkcov 100% 闭合
