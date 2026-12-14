# Proposal: 03-sign-and-refinement-fence

## Why

M3: Parnas 主动审阅 --ack 签字硬门、AST 架构精化围栏与 R42-R43 注册闭合：在 osmp sign 强制核验 --ack 焦点确认摘要（R42），在 osmp done 与收尾门以 AST 实测删除边清零、strict_edges 暗边拦截与端口符号在场（R43），完成 R01-R43 与 rules.tsv 变异元门闭合

## What Changes

- `03.1`：升级 scripts/osmp.py 落地 --ack 签字硬门与 AST 架构精化围栏，新增 R42/R43 反模式档案并完成 rules.tsv 与步进/围栏单测升级

## 边界与依赖

- 依赖：无
- 被依赖方：04-wiring-and-bootstrap
- 接口面：osmp.cmd_step / osmp.cmd_sign / osmp.cmd_done / osmp._check_architecture_refinement / antipattern.check_coverage
- 禁止：禁止在 osmp step 终端输出中泄露 --ack 明文绕过网页审阅，禁止创建 state.json，禁止漏登记任何 verdict 判决规则号
