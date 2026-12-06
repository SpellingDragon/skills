# Design: 02-runner-compat

## 口径

- PATH 赋值：任意形式的 `PATH=...` 段均作为子进程环境交给 shell（含 prepend `...:$PATH` 与 append `$PATH:...`）；不再整条拒绝。运行器身份仍按**调用时进程的原始 PATH** 解析为绝对路径（转发器既有行为）；命令内 PATH 前置的同名假运行器不会被转发器执行或采信。
- 事件与退出码：沿用转发器口径——事件只取运行器进程原始输出，多运行器按序拼接，整条命令退出码按 shell 语义。
- 声明解析：`declared()` 的 unittest 分支遍历命令点名的**全部**目标模块（`python3 -m unittest A B C` 逐个解析模块文件）；用例在其中任一模块声明即 True；全部不可解析才返回 None。cargo/vitest/pytest/go 分支不变。
- `run_all(command, cwd)`：批量事件接口——返回 `{rc, events: [(name, ok, declared)], problem}`；`problem` 只表示不可核（语法不支持、运行器不在原始 PATH），事件为空照实返回、不折算为问题（空转由完成门的 `leaf:空转` 判）；不改 `run_claim` 的单用例归属语义。

## 测试写法约束

- `test_run_claim_accepts_toolchain_path_prefix`：命令带 `PATH="<临时假工具链目录>:$PATH"` 前缀跑真实 unittest，期望 problem 空、事件来自原始 PATH 的运行器。
- `test_run_claim_ignores_forged_runner_in_prefixed_path`（负向）：前置目录放同名假运行器（打印伪造事件），期望事件仍来自真实运行器、passed/failed 与真实结果一致。
- `test_run_claim_declares_test_in_second_module`：两模块命令、用例在第二模块，期望 declared=True。
- 既有「前置 PATH 整条拒绝」用例按新语义改写（拒绝改为不采信），断言不得减弱：伪造事件必须仍被拦。
