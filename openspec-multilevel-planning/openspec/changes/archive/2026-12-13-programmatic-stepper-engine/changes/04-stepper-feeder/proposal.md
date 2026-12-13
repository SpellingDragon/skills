# Proposal: 04-stepper-feeder

## Why

M4: 无状态单按钮步进喂食器与五重交单围栏：无状态单按钮喂食器 osmp step/sign/done、触碰集合单、五重交单围栏与 M''/F 自动核验

## What Changes

- `04.1`：实现无状态单按钮喂食器、签字快照锁与触碰集连通分量合单
- `04.2`：实现子代理交单五重反模式围栏与 F 收尾核验

## 边界与依赖

- 依赖：01-antipattern-engine、02-plan-ir-compiler、03-logical-plan-view
- 被依赖方：05-wiring-and-dogfood
- 接口面：osmp.main / osmp.cmd_step / osmp.cmd_sign / osmp.cmd_done
- 禁止：禁止创建 state.json 等持久状态指针文件，禁止未签字或首日未红即吐单，禁止绕过运行器事件造凭据
