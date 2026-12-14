# gates：03-direct-sign-server

#### Scenario: 127.0.0.1 会话令牌审阅微服务端一键直签、绝对路径步进指引与 R42 全单元确认门控 [C44]
- 当 运行 osmp step 或启动 osmp review 本地审阅微服务端调用 /api/sign
- 则 osmp step 输出绑定真实绝对路径的 osmp review 与掩码签字命令（不泄露 --ack 明文），osmp review 仅绑定 127.0.0.1 并在内存注入一次性令牌，/api/sign 严格拦截缺失/错误令牌（osmp:审阅会话令牌非法）与未全选图表单元（osmp:审阅焦点未确认，R42），全确认后直调 cmd_sign 写入 plan.lock.json 并通过 checkcov 与 antipattern coverage
