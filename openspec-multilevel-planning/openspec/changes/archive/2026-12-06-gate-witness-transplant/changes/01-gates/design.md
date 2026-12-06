# Design: 01-gates

## 判据来源

六叶都做同一件事：把判定依据从作者写的字样换成独立机制产出的事实。约束条款与 [Cn] 的对应关系统一放在一级 design，本文件只记各叶口径。

## 各叶口径

- 01.1 包络文件：顶层五个键 changed、invariants、exclusions、probe-budget、stop；invariants 下每条带字母编号；报告须对每个编号给出凭据。两支拒绝各有负锚：`test_verify_rejects_envelope_without_invariants` 对应五键不齐，`test_verify_rejects_uncovered_invariant` 对应某条不变量无凭据。命令块接受无序列表或围栏代码块两种形态，每条带 exit。verify 的解析不依赖字段顺序。observations 与 convergence 仍是末轮必填；不变量的凭据行可在报告或包络文件中。
- 01.2 checkcov：规则登记在 `scripts/rules.tsv`，列为 规则号、模块、负例测试。降级方式是在进程内把该规则的判决强制为通过，再跑对应负例，负例必须变红。登记表所列模块里有带规则号的判决而未登记的判红。正锚是接受性用例：登记齐全且无降级时通过；两支拒绝（规则被降级、判决未登记）各一负锚。新模块的判决一律经 `scripts/verdict.py` 的 fail 与 ok；规则号取消息里最后一个格式占位之后的定串。checkcov 用环境变量 `OSMP_DEGRADE=<规则号>` 让该规则在子进程里判通过，再跑登记的负例，负例必须变红。
- 01.3 运行器归属：命令先解析为进程链，只允许 cd、环境变量前缀与 `&&`；每个进程的输出分开捕获；用例结果只取运行器进程的事件；声明解析按运行器各配一个适配器。正锚是接受真实 unittest 的用例；伪造计数与未声明两支拒绝各一负锚。
- 01.4 豁免：叶行上的指令形如 `exempt:<规则号> until=<日期> by=<身份> reason="<理由>"`。`claims.py` 以 `import exempt` 引入并调用 `exempt.valid`，使消费者锚的字面可核。
- 01.5 契约常数：定义点是带 [K-n] 标签的行；字面值按 token 边界比对。两支拒绝（两个定义点、字面值在定义点以外）各一负锚。
- 01.6 逐叶锚：每个点分编号的叶行单独判，验证命令非空且三种锚在同一行。叶形行 ≔ 编号为点分数字（可带字母后缀）的任务行，与 `leaf.py` 的 LEAF 正则同口径；一级 tasks 的 F 行与两位域号行不是叶形行。一级 tasks 的任何叶形行即判红。消费者锚形如 `路径#记号`：路径须存在且不是测试文件，记号须在该文件中出现。四支拒绝各一负锚：仅字样、空验证命令、一级混入叶形行、消费者锚不可解析。另机检一项：验证命令须逐字包含该行的全部正锚与负锚用例名，漏一个判红。

## 测试写法约束

- `tests/` 下的用例直接调用模块入口，例如 `verify.main()`、`runner.run_claim()`，不经 subprocess。closure 要求 e2e 用例体字面引用入口符号。
- 测试类名固定为 TestVerify、TestCheckcov、TestRunner、TestExempt、TestConstants、TestAnchors，叶行的验证命令按“模块.类.用例”逐字点名，命令须包含该叶的全部正锚与负锚。
