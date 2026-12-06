# Design: gate-witness-transplant

## D1 判据

门 = 产物 + 谓词 + 证人。强度序由反例是否可构造决定：封路 > 绑来源检测 > 绑名字检测 > 字面在场 > 作者举证。本变更把 claims、verify、review 三道门从最低两档升到“绑来源”，并加一道保护门的元门。

## D2 域表

| 域 | 职责 | 依赖 | 被依赖方 | 接口面 | 禁止 |
|---|---|---|---|---|---|
| 01-gates | 门禁见证六叶及其测试 | 无（基线 c371c66） | 无 | `runner.run_claim`、`exempt.check`、`constants.main`、`anchors.main`、`checkcov.main`、`verify.main` | 改归档口径；动 `leaf.py` 的完成协议 |

## D3 波次表

| 波 | 内容 | 执行者 | 解锁 |
|---|---|---|---|
| W0 | 测试骨架、直译锚红、最小垂直切片（S1 红转绿，仅 unittest 一种运行器） | Ω | S5 通过 |
| W1 | 01.1 ∥ 01.2 ∥ 01.5 ∥ 01.6，Ω 收尾接共享钩子 | implement ×4，Ω | W0 入 main |
| W2 | 01.4 | implement ×1 | W1 入 main |
| W3 | F1–F4 | Ω | 全叶 done |

## D4 合并规则

- 共享文件 Ω 单写：`validate.sh`、`claims.py` 的钩子只由 Ω 写；代理只交新模块与其测试。
- 触碰集：01.1 = {`scripts/verify.py`, `scripts/envelope.py`, `tests/test_verify.py`}；01.2 = {`scripts/checkcov.py`, `scripts/verdict.py`, `scripts/rules.tsv`, `tests/test_checkcov.py`}；01.3 = {`scripts/runner.py`, `tests/test_runner.py`}；01.4 = {`scripts/exempt.py`, `tests/test_exempt.py`}；01.5 = {`scripts/constants.py`, `tests/test_constants.py`}；01.6 = {`scripts/anchors.py`, `tests/test_anchors.py`}。两两不相交。
- 新判定一律落 Python 模块并在 `tests/` 配 unittest；`validate.sh` 的 bash 自测不再增长，只加一条发现式钩子。
- Ω 的写面：`scripts/validate.sh`、`scripts/claims.py` 的接线、`tests/test_symptom.py`、`tests/test_wiring.py`。

## D5 三级验收

- 一级：`tasks.md` 的 F 行。
- 域级：spec 场景映射到 `tests/` 的具名测试；`closure.tsv` 登记每叶的入口、E2E、失败锚与恢复锚。
- 叶级：α⁺ 点名测试加命令；α⁻ 具名拒绝路径测试；αᶜ 生产入口调用凭据；完成只经 `leaf done`。

## 约束（[Cn] 对应 `acceptance/claims.tsv`）

- [C1] claims MUST 以运行器进程的事件流判定用例结果，命令里其他进程的输出不得计入。
- [C2] claims MUST 在被解析的测试文件中找到该用例的声明，找不到即红。
- [C3] verify MUST 校验报告指向的包络文件：五键齐全，且每条不变量在报告中有凭据。
- [C4] checkcov MUST 对每条登记规则做降级变异并要求对应测试变红；登记表所列模块里带规则号的判决未登记即红。
- [C5] 豁免 MUST 带到期日、签发人与理由；过期、期限超过 30 天或签发人即作者即红。
- [C6] 契约常数 MUST 恰有一个定义点；字面值在定义点以外出现即红。
- [C7] 域叶行 MUST 逐叶带非空验证命令与三种锚，仅字样在场不得通过。
- [C8] runner MUST 只把完整点分路径或末段用例名所点名的事件算作该用例的结果；路径里的模块名与类名不得让同模块或同类的其他用例顶替。

## 自审记录（S5）

- c6 对标：Cargo Book 写明 `--format json` 只在 nightly 提供；归档命令用稳定工具链，所以 cargo 事件解析默认文本输出。`go test -json`、`pytest --junitxml`、vitest 的 JSON reporter 未做当期实查，按既有知识列为可选：命令自带这些标志时优先解析结构化输出。
- 取舍：claims 不改写用户命令，事件适配器以命令现有输出为输入。
- c3 不适用：无配置档位。c7、c9、c14、c17 不适用：本仓尚无主 spec，无多阶段账目，无派生结构，无设备验收。
- R4：01.3 不拆。五种运行器的适配共用命令解析与同一出口，拆成多叶只是同文件串行，没有并发收益。
- 更正：review 探针的原始结论不成立，以 proposal 的 S3 表述为准；实测见 `acceptance/red/symptom-day1.log`。
- 方案外：在飞变更的 r8、r9 报告补包络引用，不属本变更写面。
- W0 实测：closure 认出 `tests/test_runner.py` 的恢复锚；claims 的叶行命令解析与 `leaf.py` 共用一个口径，同行带锚不再误判。
- 方案外（先于本变更存在，立案）：closure 的产品叶判定靠叶行是否含裸 .py 文件名，属字样判定；叶行缺此字样时删其账行不报缺账。本变更期内的补偿是 F3 核对 `closure.tsv` 恰有六行账。后续方向是产品叶改显式声明。
- S2 夹具勘误：初稿要求一份缺 observations 与 convergence 的报告通过，等于削弱实质要求；01.1 开工前补上两行，并在基线 verify 上复红，`verify.py` 相对 c371c66 零改动。
- 01.2 的触碰集补入 `scripts/verdict.py`：判决共用的出口，降级变异靠它在子进程里生效。
