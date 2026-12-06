# Design: 02-anchor-rules

## 口径

- 一级混入判定（`anchors.py top`）：叶形行清单里剔除行内含 `changes/` 的任务行；域级判定（`anchors.py domain`）不变。
- 空转判定（`anchors.py domain`，新增第五判）：验证命令经 `runner.split_chain` 切段，逐段 `runner.kind_of`；存在非 cd 的运行器段才通过。切段返回不支持时按空转处理并写明原因。
- 判决消息：“一级清单行带 changes/ 引用不算叶形行”不出声，只在对应用例里体现；空转判红消息为“验证命令空转（无测试运行器进程）”。
- 消费者锚跨根解析（`anchors.py domain`，`[C18]`）：路径先按仓库根解析；仓库根下没有该文件时，依 `CLOSURE_EXTRA_ROOTS`（`os.pathsep` 分隔的绝对目录，与 closure 门同款口径）依次在各扩展根下解析；扩展根未设或任何根下都找不到即照旧判「路径不存在」（消息附尝试根数）。命中扩展根时测试文件判定与记号在场判定照旧执行。

## 测试写法约束

- 用例直接调用 `anchors.main()`，用例体字面出现入口名 `main`。
- `test_anchors_top_ignores_rows_referencing_changes`：一级 tasks 含 `- [ ] 1.1 changes/01-demo/ …`，期望 exit 0。
- `test_anchors_rejects_leaf_row_in_top_tasks`（既有负锚）须仍成立：不带 `changes/` 的点分编号行照旧判混入。
- `test_anchors_rejects_idle_command`：叶行验证命令 `echo test_ok test_bad`，期望判红且输出含“空转”。
- `test_anchors_accepts_command_with_runner`：同一叶行换成带运行器的命令，期望“锚齐”。命令须同时点名正锚与负锚的用例（如 `python3 -m unittest tests.test_ok tests.test_bad -v`），因为“锚齐”要求正负锚名都逐字出现在命令里。
- 既有用例的夹具命令若为空转，改为点名运行器的命令，不改断言含义。
- 跨根解析三条用例共用同一夹具：叶行消费者锚指向只在扩展根下存在的生产文件。
- `test_consumer_resolves_through_extra_roots`：设 `CLOSURE_EXTRA_ROOTS` 为扩展根，期望 exit 0。
- `test_consumer_rejects_without_extra_roots`：同夹具不设扩展根，期望判红且输出含“路径不存在”。
- `test_consumer_extra_root_recovers_after_env_set`：同夹具先不设根判红，再设根判绿——扩展根是唯一变量。
- 用例直接调用 `anchors.main()`；环境变量在用例内设置与还原，不依赖外部 shell。
