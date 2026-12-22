# S6 执行编排（M' 调度循环 · M'' 放行环 · F 收尾）

符号见 [SKILL.md §〇](SKILL.md)；R 全案与实证 → [references/anti-patterns/README.md](references/anti-patterns/README.md)。

□ 总纲 ≔ 一般情况下主代理仅履行 Ω（编排者）专属职责（用户停点交互、契约与共享资源收权、`osmp step` 调度、按返回的 `NEXT_TASK_TYPE` / `EXECUTOR_ROLE` 分派子代理、五查+轮间集成+越域唯一裁决、终态运行层亲验与 `FUSE_HALTED`〔`MAX_RETRY = 2`〕熔断上报），v3 四席隔离代理位——探针合成（`SUBAGENT_PROBE_SYNTH` / `probe`）、工单叶实施与定律内化（`SUBAGENT_IMPLEMENTATION` & `SUBAGENT_LAW_INTERNALIZE` / `implement`）、盲审对抗与变异体合成（`SUBAGENT_BLIND_ADVERSARY` / `blind-adversary` & `diff-mutator`）以及 v2 兼容波后/终态独立只读审查（`SUBAGENT_READONLY_AUDIT` / `readonly-auditor`）——一律分派子代理完成（⊘ 主代理亲自写叶代码或自审放行；仅同单重派≥3 次不可再拆、R8/R22 越域常数裁决或用户明示单代理直跑除外）∧ 代理对本单（白名单叶）负责 ∧ 一切「完成」⊢ 复跑凭据 ⊘ 汇报即勾

⇥ 长跑启动前置 ≔ ①`pgrep -f <脚本>` 查可比在跑实例 ②run 家族最新目录 metrics mtime 判活 ③同 config 在跑（尤用户手动档）→ 上报待裁 ⊘ 另起一路（双跑互踩实测）

## 〇 ORCHESTRATION.md（t4 产物，派发唯一依据）

□ 存在理由（反事实）∶无此档 → 次序/授权/凭据/释放四类承诺只活在会话记忆 → 释放后闲置旁观 ∧ 完成声明先于落盘验证（R18/R19 共同上游，✗R27）
□ 金字塔四层 ⊘ 倒装（⚙orch）∶①结论（抵达 DoD 唯一路径+当前最大风险，各一句）②编排四问 ③明细（派发单-叶矩阵/合单判据/预算/档位与真实路径欠账）④台账
□ 用法 ≔ 派发前重读②节（任一有变→先改档再派）∧ 单完/波后回填④ ∧ 计划回写同步 ∧ 归档时本档=编排证据（`plan.json` 驱动变更一至三节由编译器单向生成并受 `check-drift` 防手改守护 ✗R36，`## 四、台账` 条目跨重编自动保留）
□ 三档边界 ⊘ 互抄∶specs/orchestration ≡ 可验收契约 ｜ design ≡ 静态决策（D2/D4）｜ ORCHESTRATION ≡ 驱动方式+当场账；额外文件 ⊬ 破坏 CLI 4/4

## 一 派发前置（⇥ 缺一勿发）

⇥ 环境 ≔ 工具链达标（缺→brew/conda/官方安装器；环境排查支持 `scripts/validate.sh doctor`〔兼容 `validate.sh osmp doctor`〕）∧ 轻依赖先装即派纯逻辑域（重依赖随后，✗R17）∧ 预建包骨架（`__init__.py`/`mod.rs`/`index.ts` 空声明）后再 editable/install ∧ 设备/关键版本=环境情报随令
⇥ 资源划拨审计 ≔ 共享可变物收权 Ω（代理 ⊘ pip install；git/索引/lock 只归 Ω 写）∧ 设备/配额划片（长跑独占→同场代理显式限另侧∧API 配额归属+预算顶）∧ 写入划片=只勾本单叶（比「本域」更紧）∧ 付费三件套{熔断线，分段记账，先报价后正式}（账目无成本行=任务未完成）∧ 并发准入=依赖传递闭包不相交实测⊢（Go `go list -deps`/Rust `cargo tree`/TS `npm ls`·dependency-cruiser/Py `pipdeptree`）⊘ 包名直觉 ✗R21
⇥ 锁必携等待表 ≔ 独占资源划拨同时登记「释放后谁消费什么」∧ 释放事件=触发事件 → 当场消费等待表（派发∨执行）⊘「下一波再说」✗R18
⇥ verify 定稿 ✗R29/R42 ≔ 规划期随任务行定死（v3 `schema_version: 3` 变更先过 `S0_NEED_PROBE`——`probe` 子代理在仓外 `Sandbox_ephemeral/harness/`〔`<tempdir>/osmp-ephemeral-<repo-hash>/<change>/`（完全脱离仓库祖先目录树）或 `OSMP_EPHEMERAL_ROOT`〕合成 `probe_slice` 与 `probe_trace`，可选消费常数体积 `openspec/entry-seeds.json`，跑 `validate.sh osmp probe <change-dir>` 产 `.osmp/probe.json`；再进 `S1_DIFF_PLAN_AND_SIGN`，Ω 写 `plan.json`〔含 `expected_breaks` 与按文件分叶契约 `✗R44`〕及 `harness/symptom_witness`；v3 与 `v2` `plan.json` 变更均须经零截断多模态 Stage-A `LOGICAL_PLAN.html` C4 渐进披露五类零 CDN 原生 `SVG` 图表〔ADR 方案对比流图、同构叠加分层拓扑+圆柱真源派生架构图、参与者泳道时序分叉图、有向转移弧+三色胶囊状态机图、跨波次工单依赖 DAG〕人审并在各图右上角完成原位点批审阅单元全选后，经 `validate.sh osmp review <change-dir>` 本地 `127.0.0.1` 一次性会话令牌微服务端〔内存注入令牌不落盘，`POST /api/sign` 拦截非法令牌与漏批单元〕网页一键直签，或 `file://` 离线打开全选解锁绑定真实绝对路径的 `validate.sh osmp sign <change-dir> --sha256 <hex> --ack <hex>` 双模回退命令双凭证核验 `ack_digest` 并写入 `.osmp/plan.lock.json` 锁死 `semantic_sha256`、`ack_digest` 与首日症状锚 AST；v3 签字时同步挂载只读 `tree-base` worktree 并证明 `harness/symptom_witness` 在 `tree-base` 上呈红⊢；`osmp step` 终端输出绑定真实绝对路径的 `osmp review` 与掩码签字命令且绝不直吐 `--ack` 明文，非法令牌、漏批单元或摘要失配均拒签报 `✗R42`；未签字 `UNSIGNED` 不吐单，签字后私改契约退回 `DRIFTED` 并报 `R29` 四要素处方；控制台以 `archify` 为一等硬依赖（`tt-a1i/archify v3.4+` 或 `OSMP_ARCHIFY_BIN`，缺失或编译失败报 `[view:archify依赖缺失]` / `[view:archify编译失败]`），基于 `CanonicalReviewProjection` 渲染 `Explainer` 结论先行 + 1-Hop 变更超集 + `Architecture Delta` 一页式证据控制台与内容寻址 `localStorage`，全程校验 `6-Hash` `truth_envelope` CAS（真源变更返 `409 VIEW_STALE` / `[osmp:视图真源过期]`）；若需修订设计，经 `POST /api/feedback` 或 `validate.sh osmp feedback <change-dir> --feedback-json '<json>'` 原子落盘无状态 `.osmp/feedback.json`（拦截签字并报 `[osmp:存在未决批注]`，由 `osmp step` 路由 `OMEGA_PLAN_REPAIR` / `FEEDBACK_PENDING`））∧ 派发前复核 ∧ 执行期只对账 ⊘ 改验收面 ∧ 追认缩水 → 该叶重开；α⁺（点名测试+命令，退出码唯一判定，名 ≡ `-run` 逐字符，跨栈 go test -run/cargo test/vitest -t/pytest -k，非空转⊢）∧ α⁻（具名错误路径，入验证面=勾选硬门）∧ αᶜ（生产入口调用⊢）；机器拦项→⚙{测试存在性，验证面覆盖证据，exit↔cmd 对齐，勾选↔状态一致}；检查器改规则必 selftest ⊢；三重程序化效率保障：①`osmp done` 对单工单 `wo_*_verify` 强制局部快验耗时硬预算门禁（默认 `15s`，`OSMP_WO_VERIFY_MAX_SEC` 可配置，超时即拒收 `[osmp:探针脚本失格]`，严禁串联全仓慢测，耗时写入 `.osmp/proven/<WO>.json` `verify_elapsed_sec`）②`osmp synth` 变异击杀短路路由与③多 `tree-scratch` 并发打靶工作池见 §六；verify 未定稿 ⊘ 派发
⇥ closure 定稿 ≔ ∀产品域: `validate.sh closure <domain-dir>` exit 0 ∧ ∀产品叶已答{谁在生产调用（小写内部 func/method 须有生产引用，⊘ 仅测试直调；导出公共入口可无仓内生产调用但 E2E 须引用）？失败后磁盘/内存/重试分别是什么？重开与后续写是否一致？} ∧ 最小端到端垂直切片（真实 OpenTier/Commit/Invoke 等）先红转绿，再扩失败矩阵；未过 ⊘ 派发
⇥ 四幕高层设计与核心算法审阅台 ≔ S2–S3 规划源头支持在 `plan.json` 声明 `design_brief`（物理分离人类高层审阅层与机器围栏契约层，历史旧计划自动去噪兼容投影），经 `plan_ir` 三重静态硬门校验：`plan:高层简报失格`（字数预算与必填段）、`plan:核心算法披露缺失`（每项核心算法完整披露「输入前提 → 核心判据/状态分支 → 边界与正确性不变量」3~6 步三要素机理与已声明承载叶）、`plan:高层混入编码噪音`（拦截文件路径、函数参数签名、`key=value` 与 `domain#leaf` 叶号混入高层描述）；Stage-A/Stage-B `LOGICAL_PLAN.html` 主视口控制在 2~3.5 屏（1440×900 下 ≤ 3200px）并按顶栏及 `J`/`K`/`Space` 焦点流同序固定为四幕：①变更背景与目标（`#answer` / `act-1-background`）→ ②高层架构全景（`act-2-architecture`，左人话因果导览 + 右常驻紧凑概念图 `.guided` 左右同屏并排）→ ③核心算法与关键机制（`act-3-algorithms`，左 3~6 步三要素机理卡 + 右常驻流程图 `.guided` 左右同屏并排）→ ④关键方案取舍与外部影响（`act-4-tradeoffs` / `#panel-tradeoffs-impact` 单张满宽表）；端口函数签名、公开符号、保留模块明细、异常三态 `DISK`/`MEM`/`RETRY`、`#work-orders-dag` 波次泳道与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的唯一折叠附录 `<details id="osmp-contract-appendix">`，并统一 `[C 批注]` 入口（隐藏冗余追问按钮、恢复图节点原生点击检视、支持批注草稿编辑 `data-edit-note` 与删除 `data-del-note` 并按 `state.notes.length` 回退签字态）

## 二 派发令九要素 + 代理纪律

令 ≔ ①定位（一级名+域路径〔CLI ⊬ 识别嵌套〕+单号+所辖叶清单——派发原子=叶，⊘ 清单则代理自扩改动面）②环境（解释器/运行器绝对路径随令）③必读（四件套+一级根 ORCHESTRATION.md 路径——CLI contextFiles ⊬ 列它，不递则永读不到）④已就绪资产（前序产物路径+可 import 签名，免重探）⑤写入白名单到文件 ∧ ⊘ 他域 ∧ ⊘ git commit/checkout ∧ v3 `S2_SANDBOX_EXEC` 并发实施子代理**只向 `Tree_cand` 写入生产代码**（零驻留单变更测试文件 `✗R45`），全部临时验证写至仓外 `Sandbox_ephemeral/harness/wo_<id>_verify`（`<tempdir>/osmp-ephemeral-<repo-hash>/<change>/`〔完全脱离仓库祖先目录树〕或 `OSMP_EPHEMERAL_ROOT`；严禁串联全仓慢测，`osmp done` 强制 `wo_*_verify` 耗时硬预算门禁——默认 `15s`，`OSMP_WO_VERIFY_MAX_SEC` 可配置，超时即拒收 `[osmp:探针脚本失格]`，耗时写入 `.osmp/proven/<WO>.json` `verify_elapsed_sec`），其他过程件亦只落隔离区（gitignored ∨ 仓外 /tmp 分域）⊘ 散落树根 ✗R26 ⑥验证纪律（验收面随令冻结∧`plan.json` 变更交单一律走 ⚙`validate.sh osmp done <change-dir> --order <WO>`〔依次过写面越界 ✗R17、v3 `Tree_cand` 零驻留单变更测试文件 ✗R45、禁止依赖边 ✗R02 与 AST 架构精化核验（`op=remove` 删除边零残留、`strict_edges` 未声明跨模块暗边拦截、端口公开 `symbols` 在场 ✗R43）、锁定症状锚 AST 防篡改 ✗R38、约束注释见证登记 ✗R37、运行器真实事件围栏，违例输出 `R01–R48`（兼容 v2 `R01–R43`）四要素诊断处方，全过写入 `.osmp/proven/<WO>.json`（v2 内部调 `leaf done` 落账）〕，传统手写变更走 ⚙`leaf done`：验证 exit 0 才勾并留台账凭据 ⊘ 手改 checkbox/派生文件 ✗R36∧豁免须写在叶行上：`exempt:<规则号> until=<日期> by=<身份> reason="<理由>"`，过期、期限超过 30 天或签发人即作者判红，claims 的 pending 行凭有效豁免放行 ∧ 训练类=run-id+指标存在）⑦质量门自检（本单白名单所及门必绿∧零容忍自清 finding∧门命令随令）⑧探针单+据实回退分支（失败按 spec 回退场景执行∧原样报错=交付物∧附参考源码路径）⑨边界与授权分级（物理上做不了什么+延后波次/触发条件 | 允许替身{脚手架/mock/小模型，键与真货分家} | 偏离预授权∨必须上报；编译/解释同仓并发+「窗口内本包可编译/可导入∧验证面 ⊘ 全仓构建」）
□ 战报五段（随派发令下发，执行者类型无关）≔ ①完成情况（逐叶附正锚/负锚/消费者锚凭据，三锚缺一不计完成）②错误与阻塞 ③自行决策 ④偏离 ⑤产物清单；四红线：无凭据报全完成／瞒失败与绕行／数字无可复跑命令／测试手工补接线冒充生产消费者或追认缩水照勾 = 无效战报
□ 代理纪律 ≔ 改文件 ⊘ 与跑验证同批并行 ∧ 写后三连 ⚙`after-write.sh`（wc/tail3/锚 grep）∧ 新文件 tail 三行核对 ✗R15 ∧ 大文件断言锚点小块替换 ⊘ sed 行号删改∧跨多节一次拼接 ∧ 重构前带时间戳快照 ∧ 未复核文件的结果=可疑 ∧ 后台长任务受管 ∨ `nohup … & disown`

## 三 推进 SOP（每轮六步）+ 收尾

轮 ≔ 一次并发派发批；波次 ≔ 汇报分组 ✗R3。派发前重读 ORCHESTRATION ②（有变先改档）。
轮 ≔ ∥派发（§一+§十准入）→ ①五查（§四，按单）→ ②集成验证（全量门禁复跑；各自绿 ≢ 整体绿，中间态只认最终态 ✗R9）→ ③跨域情报裁决（先读码/复现实证真伪 → 确真 Ω 修+回归 ✗R8）→ ④一级账目勾选（附凭据摘要，回填台账）→ ⑤情报下传（产物路径+签名入下轮令④）→ ⑥释放巡检（锁归还+index 形态核对+对照等待表当场补派；无 ready→显式记空档原因；队列余量入轮次总结）
□ 前序写面与全仓清理时机 ✗R17 ≔ `plan.json` 变更在全叶 `osmp done` 落账前，前序已落账文件按具体文件哈希冻结于 `.osmp/proven-touches.json`：不阻塞当前单编译/验证的全仓 lint、`gofmt -w` 与跨波次级联死代码清理统一延后至全叶 `osmp done` 落账后的 F2 窗口执行（进入 `M2_INDEPENDENT_AUDIT` / `_check_f_gates` 后不再卡单张工单写面围栏，由注释门、AST 架构精化、`claims f` 与独立只读终审兜底）；若前序缺陷确阻塞当前单编译或验证，须先请用户授权阶段性 `git commit` 前序已落账波次，或把受影响文件补入当前单 `touches` 重签，⊘ 在未完结工单交单前私改前序已落账文件或篡改 `.osmp/`
□ 连续推进 ✗R31 ≔ 波次收尾=记账 ≢ 停点 ∧ 单完即派∧波完即续 ∧ 停 ⇔ ◉∈{资源门缺凭据，提交/推送/归档需明示，重大取向待裁，blocked/就绪面空，DoD} ∧ 至◉→停+列清单待裁
□ 波次收尾 ✗R30 ≔ 每波执行完∧勾选/结束前 → 派独立验证子代理（≠实施者）对照**原任务行验收面**（≢ 追认缩水后）五面查{①产物盘点+白名单越界 ②正式入口/真实路径链路真实在用 ③α⁻ 存在且绿 ④勾选真实性抽查+非空转⊢ ⑤目标-任务覆盖对照} → 偏差报告{发现→证据→处置}入台账 ∧ 偏差分级{达标勾选，补差重开（保域内成果，只补入口接线+负向例），回归重验（前置重开连带），计划回写} ∧ 返工止于波内 ∧ 子代理结论 Ω 复核后入账（✗R7 不因分权而免）∧ 与 §七 分工：波后查偏离∨终态查成色 ⊘ 互代

## 四 五查与重派协议（每单必做）

查1 勾选真实 ≔ 台账在档的变更：核 `acceptance/ledger.tsv` 该叶 exit 0 凭据（⚙`leaf guard`）∧ 抽查复跑⊢；无台账：逐勾选复跑⊢（成本高→抽查关键+全量兜底）∧ 勾了不过=假勾→按未完成 ∧ 假勾≥2 次 → 重派加「逐条粘贴验证输出」
查2 产物盘点 ≔ 白名单预期文件 vs 落地（git status/find）∧ spec scenarios↔测试映射存在（spec 有而测试无=遗漏）
查3 数字溯源 ≔ N passed/run-id/指标/编译键逐个 grep∨复跑；对不上→以实测为准+追记 ✗R7
查4 遗漏检测 ≔ 本单叶 vs 勾选状态 ∧ 未勾归类{计划内可延后→放行，其余=遗漏} ∧ 对照覆盖矩阵复查 → 暴露计划外任务 → 触发 §五
查5 生产消费者实测 ≔ 完成证据 ∋ 正式公共入口调用路径 ∧ 负向反例⊢（验收命令原文+原始退出码+入口路径+非空转⊢）；测试手工补接线（额外 Declare/Approver/Recorder/替身）≢ 生产消费者；组件绿∧域内绿 ⊬ 顶此条
□ 归因三分 ≔ 验收/集成失败 → a 产品缺陷（修产品+回归）∨ b 骨架与既定契约语义错位（修骨架断言 ⊘ 产品 ✗R23）∨ c 环境噪声（轮询目标恢复后复跑）
□ 未完成三型 ≔ a 代理未完成{空返/部分/假勾→重派} ∨ b 代理做错{域内→重派；跨域→情报裁决} ∨ c 计划缺任务（先 §五回写再派）
□ 重派三型 ≔ 复跑验证型（空返有产物）∨ 补缺型（只补缺 ⊘ 重做）∨ 修复型（附缺陷证据+限定范围+回归）；重派同过五查；同单重派≥3 次不清 → 拆小 ∨ Ω 亲做（run notes 记因）；域内全 done=域清零
□ 空返处置 ≔ ①先验工作区实况（文件/勾选/测试）再定重做 ✗R6 ②重派改「逐条复跑验证 ⊘ 重做」③仍空返无产物→拆小再派

## 五 计划缺陷回写（执行期复盘，防复发）

□ ≔ ①定位类别（对照 R 编号与案例库）②补计划（域 tasks 补叶+标【P1 回写】；跨域语义→proposal/一级补边界）③补检查（checklist 无对应项→增项）④记证据（返工根因/代价/规划期抓住能省多少 → 当前 run notes）⑤保编号（⚙r-ids 接续 max，⊘ 重排）

## 六 F 收尾（一级直管，顺序不变量）

F1 契约零改动（`git diff <基线>..HEAD -- <契约目录>`=∅⊢）→ F2 全量门禁（CPU+设备档+全仓 lint/格式/跨波次级联死代码清理，修复后总回归，CI exit 0⊢）→ F3 DoD（∀产品域 ⚙closure ∧ `witness`/`comments`/`claims f` 全绿 ∧ 完成期反模式报告 `acceptance/anti-patterns.tsv` 与独立终审 `verify f` 哈希绑定⊢；`v2` `plan.json` 变更在末轮终审放行后运行 `osmp step` 经终态门与 AST 架构精化核验（`op=remove` 删除边零残留、`strict_edges` 未声明跨模块暗边拦截、端口公开 `symbols` 在场 ✗R43）逐字节幂等收敛 `STATE: F_READY_TO_ARCHIVE` 并自动勾选 `F1–F3`，停于 `◉ F4` 待用户明示；设备证据须过 `validate.sh runtime-evidence`，✗R40；笔误以追加更正行处理 ⊘ 重写）→ F4 导览（README 表：实现↔手册↔runs 三向映射，run-id 逐字符核对⊢；归档前先转正主 `openspec/specs/`、刷新 `leaf guard` 并勾选 `F4`）+ `openspec archive <name> --yes`（直写 `#### Scenario:` 规格用 `--skip-specs --no-validate`）；编译态 `LOGICAL_PLAN.html` 与 `.osmp/archify/*.html` 由 `.gitignore` 忽略，严禁随归档提交入 Git □ DoD 未过 ⊘ 归档
□ v3 双树临时对抗与结构折叠闭环（`S3_BLIND_ADVERSARY_SYNTH -> S4_COUNTEREXAMPLE_RULING -> S5_READY_TO_FOLD`，连续失败超 `MAX_RETRY = 2` 熔断停机于 `FUSE_HALTED`）≔
- `S3_BLIND_ADVERSARY_SYNTH`（`SUBAGENT_BLIND_ADVERSARY`）：全叶 `osmp done` 落 `.osmp/proven/<WO>.json` 后，替代散文重审计分派隔离代理：①`blind-adversary` 必须将 `BLIND_WORKTREE_ROOT`（只读 `tree-base`）设为子代理唯一工作根，严格只接收只读 `tree-base` + `plan.json` 端口/状态机契约 + 基线不变量（**绝不挂载或读取 `Tree_cand` 源码 `✗R47`**），写 `Sandbox_ephemeral/harness/blind_pbt`（要求 `executed_cases > 0`，输出收缩 `STATE_FAULT_SEQ`）；②`diff-mutator` 写 `Sandbox_ephemeral/harness/diff_mutator`，生成覆盖每一个代码 Diff Hunk 的 AST 变异补丁；随后运行 `validate.sh osmp synth <change-dir>` 静态阻断 `blind_pbt` 中的 `..` / `.parents` 相对路径上溯（含 `../`、`..\`、`os.pardir`，`✗R47`），基于 AST 剥离 docstring/类型注解伪变异并对 `breaking: false` 公开接口正常调用免报 `UNDECLARED_BLAST`，同时注入 `OSMP_SKIP_AUTO_VIEW_RENDER=1` 嵌套重绘抑制、`killpg` 进程组超时回收与 `cand_graph` 反向依赖闭包剪枝，执行三大语言无关校准器（①切片完整性校准 `CALIBRATION_FAIL:SLICER_INCOMPLETE` ②双树 `probe_trace` `INVARIANT_DRIFT` & `blind_pbt` ③去注释 SHA256 `CALIBRATION_FAIL:MUTATOR_FAKE` 与 `tree-scratch` 变异击杀 `✗R46`；变异击杀采用 `touches` 白名单命中优先 + `.osmp/proven/<WO>.json` `verify_elapsed_sec` 耗时升序短路路由，配合多 `tree-scratch` 并发打靶工作池 `OSMP_SYNTH_WORKERS` 执行，保持反例编号确定性并自动回收临时 worker worktree），落盘 `synth-snapshot` 供后续 `osmp fold` 增量 Diff 校验，产出 `.osmp/counterexamples.json`（`UNDECLARED_BLAST` / `ORPHAN_SYMBOL` / `INVARIANT_DRIFT` / `STATE_FAULT_SEQ` / `SURVIVING_MUTANT`）；反例按 `escalation`（`human` | `engineering`）程序化分流，`SURVIVING_MUTANT`/`ORPHAN_SYMBOL` 等工程项归入工程附录审计账，`human == 0` 时零打扰跳过 `S4` 直通 `S5_READY_TO_FOLD`。
- `S4_COUNTEREXAMPLE_RULING`（默认 `SUBAGENT_COUNTEREXAMPLE_REPAIR` 子代理自修 / 仅显式高层争议 `HUMAN_RULING_CHECKPOINT` `◉`）：**严禁将代码级调用链、文件行号或执行期反例抛给人类审阅**——未触犯架构 `forbidden_edges` 且探针测试全绿的 `UNDECLARED_BLAST` 与 `SURVIVING_MUTANT`/`ORPHAN_SYMBOL` 全归 `engineering` 台账在 `S3` 零打扰直通 `S5`（触犯禁边记 `CALIBRATION_FAIL:FORBIDDEN_EDGE` 硬阻断打回子代理修代码）；真实契约/不变量回归（`INVARIANT_DRIFT`/`STATE_FAULT_SEQ`）默认 `escalation == "agent_repair"` 由 Ω 重开违规叶工单派 `implement` 修代码清零（确需调整高层设计边界则回退修订 `plan.json` 重走 Stage-A 高层审阅）；仅显式 `escalation == "human"` 项渲染零编码噪音 Stage-B `LOGICAL_PLAN.html`（原生 `.guided` 影响引导图 + 原生满宽 `comparison` 纯中文一键三选一拍板表），并保留 `/api/rule` 与 `validate.sh osmp rule <change-dir> --rulings-json '...'` 对 `reject`（透传原位批注 `notes[]` 供返工单消费）/ `waive`（强制非空 `reason` `✗R48`）/ `fold_as_law`（`type_or_visibility` | `entry_assertion` | `topology_rule` + `law_target` `✗R48`）的底层协议兼容。
- `S5_READY_TO_FOLD`（`SUBAGENT_LAW_INTERNALIZE` / `HUMAN_FOLD_CHECKPOINT` `◉`）：先派 `implement` 将已裁定的 `fold_as_law` 守卫/断言内化至 `Tree_cand` 生产入口并过双树复验；再由人类确认运行 `validate.sh osmp fold <change-dir>`，基于 `synth-snapshot` 仅在目标符号的新增非注释 Diff 行上校验 `fold_as_law` 代码防护构造（封堵仅改注释绕过既有类型签名的漏洞），并在折叠焚毁前强制复跑 `symptom_witness`（`tree-base` 红、`Tree_cand` 绿）与全部已证工单 `wo_*_verify` 脚本确认无回归；折叠写入常数体积 $O(|M|)$ `openspec/topology.json`（及可选 `openspec/entry-seeds.json` / `openspec/specs/`；合并时保护顶层 `openspec/specs/orchestration/spec.md` 不被单次变更标题覆盖），输出 `FOLD_RECEIPT`，并物理焚毁 `tree-base`、`tree-scratch`、`Sandbox_ephemeral` 与 `openspec/changes/<change>/`（零 $O(t)$ 历史验证债）；编译态 `LOGICAL_PLAN.html` 与 `.osmp/archify/*.html` 由 `.gitignore` 忽略，严禁随归档提交入 Git。

## 七 终态验收双路（与 §三 波后评估分工 ⊘ 互代）

□ 代码层 ≔ CodeReview 子代理（唯一一个）+prompt{范围（git status/diff），契约清单，假绿测试/数值正确性/安全重点}；Critical/Major/Minor 分级；Major 逐条修复+回归，评审-修复-回归闭环
□ 运行层（Ω 亲验 ⊘ 代理）≔ 全量 CPU 门+设备门复跑⊢ ∧ repro 复跑取新 run-id 链⊢（可重复）∧ runs 逐 run 核账（config.commit ≡ git HEAD 实取∧metrics 单调∧notes 结论行齐）∧ 数字溯源抽查 ∧ 性能数字=预热后热态（冷启动 ⊘ 决策表）
□ 测试隔离 ≔ 全局可见态「不存在/为空」断言 → 快照差集（R16）∧ 修复纪律 ≔ 发现即修 ∧ 修测试 import 生产常量 ⊘ 猜名 ∧ 裸数据=复制真产物抹键 ∧ 修复引入新败 → 取 traceback⊢再正法∧如实记录

## 八 执行期守卫一行式（R6–R26，全案→案例库）

R6 空返先验工作区→重派改复跑令｜R7 数字/绿灯 Ω grep 校账+全量复跑｜R8 跨域 Ω 唯一裁决+回归｜R9 轮间即集成｜R15 写后三连+tail3｜R16 快照差集｜R17 划拨先行+账目单点｜R18 等待表+释放即消费｜R19 修复类 commit 前 `grep -c`/`bash -n`/exit 码三验⊢（无输出=未完成，勾选与 commit ⊬ 先行）｜R20 仅编译验证→本地工具链；上卡动作制品化单文件 bundle ⊘ 临场命令链｜R21 闭包不相交实测+窗口内本包可编译+红绿采证 overlay/备份复原法（go test -overlay；通用=拷半成品临时目录替换再测）｜R22 共享面庞大→契约冻结波（字段/签名/哨兵/键名入一级 design=启动常数，该波 ⊘ 产代码只产常数）后按闭包拆分派发；异构仓各语言分别验收｜R23 b 型修骨架 ⊘ 产品｜R24 三态门（无门 Skip/缺凭据 Fatal=「缺配置算通过」是假绿/开=非空转⊢ 不可路由端点真调用零产出被拒收）+预算常量集中+入账｜R25 同树对照（新旧 API 同树并存∧同 fixture 同进程计时，差值=新增开销；判决双记绝对值+比值+分配数）｜R26 过程件仓外+波后 `git reset` 清 index（status 只剩 `??`/`M` ⊬ `A`；已进→`git reset -- <path>` 后删文件）＋迁 prose 入注释槽先读门词法（多行 bullet 判 prose/残留词表/尾部垃圾行）

## 九 M' 调度循环（按文件分叶 · 按叶编排 · 仅按单波并发度合批 ✗R28 ✗R44）

□ 派发原子 = 就绪叶（∨合批叶集）≢ 域 ∧ 域 ≔ 边界单位{四件套上下文，白名单归属，spec 场景验收，账目分段} ⊬ 调度 ∧ 默认叶级 high-throughput（整域派发=反模式 ⊢R28）
□ 按文件分叶与按叶编排铁律（`✗R44`）≔ ①**按文件分叶（File-level leaf granularity）**：v3 `plan_ir` 硬门控强制**一具体生产文件一叶**（禁止目录前缀 `touches`，无 `atomic_reason` 禁止单叶塞入多文件）②**按叶编排（Leaf-level dependency DAG）**：禁止粗粒度整域 `domain.depends_on` 制造全叶串行栅栏，一切前置依赖精确下沉至 `leaf.depends_on` ③**合批唯一考量点 = 单波并发度（最小单批有效变更量）**：彻底废除按域、按目录簇、按 spec 场景的过早合批；除物理同文件写面互斥合并与共享文件 Ω 单写外，只要单叶体量达标（`weight >= min_batch_weight`）或单波独立叶可撑起充分并发（`>= 3`），严格 **1 叶 = 1 并发工单零合批**；仅在碎叶变更内容过少（`weight < min_batch_weight`）或单波总叶数 `< 3` 且均为微小改动时，才按均衡装箱合并碎叶，以在保住单波最大并发度的同时避免单次派发内容过少。
M' ≔ ⟲{①枚举就绪叶 R≔{叶|`leaf.depends_on` 与共享面满足∧¬派∧¬完} → ②算 T（改写具体文件∪其构建闭包∪验证读取目标）→ ③合批（仅当物理同文件写面互斥合并，共享文件 Ω 单写；彻底废除按域/目录簇/spec 场景过早合批；其余叶凡 `weight >= min_batch_weight` ∨ 单波独立叶 `>= 3` 严格 1 叶 = 1 并发工单零合批，仅碎叶 `weight < min_batch_weight` ∨ 单波总叶数 `< 3` 且均微小改动时按均衡装箱合批 `✗R44`）→ ④∥派全部 T 两两不相交单；与在跑单相交→串行∨合同单 → ⑤任一单完→五查复核→回填台账→⟲① 重算就绪集当场补派（释放=触发 ✗R18），⊘ 等波次指令}
□ 回收后先跑 `validate.sh wave <change-dir>`：就绪 ≥2 时按其 DISPATCH 建议并发派发，⊘ 逐叶串行；启用 `plan.json` 的变更直调单按钮喂食器 `validate.sh osmp step <change-dir>`（驱动 v3 六态 `S0_NEED_PROBE -> S1_DIFF_PLAN_AND_SIGN -> S2_SANDBOX_EXEC -> S3_BLIND_ADVERSARY_SYNTH -> S4_COUNTEREXAMPLE_RULING -> S5_READY_TO_FOLD` 与 `FUSE_HALTED`〔`MAX_RETRY = 2`〕并兼容 v2：未签字时输出绑定真实绝对路径的 `validate.sh osmp review <change-dir>` 本地 `127.0.0.1` 一键直签微服务端启动命令与 `file://` 离线掩码签字回退命令；已签字后纯函数按物理写面互斥与单波并发度最小有效变更量自动分批并发吐单 `✗R44`、全叶落后在 v3 路由 `SUBAGENT_BLIND_ADVERSARY`〔v2 冻结 `M''` 审核包络〕，固定输出 `NEXT_TASK_TYPE`、`EXECUTOR_ROLE`、`RECOMMENDED_SUBAGENT` 与 `OMEGA_GUIDANCE` 引导主代理 Ω 分派 `probe` / `implement` / `blind-adversary` / `diff-mutator` 或 v2 `readonly-auditor`）与 `validate.sh osmp done <change-dir> --order <WO>`（围栏拦截越界/禁边与 AST 架构精化脱节 ✗R43/v3 `Tree_cand` 驻留单变更测试 ✗R45/篡改症状锚/漏登记约束注释并输出 `R01–R48`〔兼容 v2 `R01–R43`〕四要素诊断处方，通过后落 `.osmp/proven/<WO>.json` 并返回 `OMEGA_FIVE_CHECKS_AND_STEP` 指示子代理交回五段战报停手、由主代理 Ω 五查续派）；`leaf done`/`status` 自带 HINT/WAVE 提示 ∧ 以 wave/osmp 读数为唯一调度依据——人工推断并发=绕行，解析降级（`leaf:依赖不可解析` FAIL）即修 D2 语法，⊘ 以经验或「建议性警告」绕过
□ 合批判据（`✗R44`）≔ 合批唯一考量点 = 单波并发度（最小单批有效变更量），彻底废除按域、按目录簇、按 spec 场景的过早合批 ∧ 物理同文件写面互斥必合一单 ∧ 单叶体量达标（`weight >= min_batch_weight`）∨ 单波独立叶 `>= 3` ⇒ 严格 **1 叶 = 1 并发工单零合批** ∧ 仅碎叶（`weight < min_batch_weight`）∨ 单波总叶数 `< 3` 且均为微小改动时按均衡装箱合并碎叶 ∧ 叶无自含验收判据→先修计划再派 ∧ 跨域合批 ⇔ 两域白名单∧T 均不相交⊢（否则违 R8 归属）
□ 同仓并发交单 ≔ `osmp done` 对同轮就绪兄弟单未落账的脏文件写面放行（不判越界），但工单验证脚本跑在主树上会编译到兄弟单写到一半的文件 ∧ 兄弟单共属同一编译单元（同 crate/包/模块）→ 各自在独立 `git worktree` 写并回交补丁，Ω 逐单落主树后立即 `osmp done` 串行交单 ∨ 体量小时直接串行派发 ⊘ 两单同时在主树半成品态互相拖红验证
□ 账目换单位 ≔ 代理只勾本单所列叶 ∧ 五查按派发单 ∧ 「重派≥3 升级」单元=单 ∧ 域清零 ≔ 域内全部叶 done 的派生视图
□ 叶状态 ⚙leaf ≔ ready（未勾；`validate.sh leaf ready <change>` 只列未勾叶，前置仍由 Ω 判）→ dispatched（Ω 派发，执行者类型不限）→ done（`validate.sh leaf done <域目录> <叶号> [--cwd DIR]` 跑叶行「验证：」命令，exit 0 才勾并把命令/退出码/摘要写入 `acceptance/ledger.tsv`）⊘ 代理手改 checkbox ∧ ⊘ 先勾后报；台账存在的变更，`sub` 自动核「已勾叶须有 exit 0 凭据」；一级进度 ≔ `validate.sh leaf status <change>` 派生视图（各引用域尚余叶数），清单行勾选由 Ω 据此更新 ⊘ 凭记忆
例：域 A 叶{a1→x, a2→y, a3→x+z, a4→w}，前置均满足且体量达标 ⇒ T: a1={x}, a2={y}, a3={x,z}, a4={w} ⇒ 仅因 a1,a3 物理同触具体文件 x 互斥合一单，其余 1 叶 1 单零合批 ⇒ 并发 3 单 {a1,a3}∥{a2}∥{a4} ⊘ 整域串行或按目录簇/场景过早合批

## 十 长跑单（✗R32）

□ 可见返回时间 = max(各单) ≢ sum ⇒ R32a 任务行标注预估墙钟，>10min 标「长跑」∧与快单分波（快单波先回收先续派）∧ R32b 纯运行单（只产证据：矩阵重跑/runner 验收）→ 后台 shell+轮询 ⊘ 占子代理并发槽 ∧ R32c 墙钟以首轮实测为准，外推标「未实测」 ⊬ 波内时长预期 ∧ R32d 60s 级等待断言按「等待×触发次数」计预算 ⊘ CPU 外推 ⊢R32

## 十一 M'' 放行环（v2 兼容 ✗R35/R41；v3 由 §六 `S3_BLIND_ADVERSARY_SYNTH -> S4_COUNTEREXAMPLE_RULING -> S5_READY_TO_FOLD` 盲审对抗与结构折叠替代；R29/R30 操作面已落 §一/§三）

□ 触发 ≔ 凡声明「已修/可放行」——**规划收口（S5，提前暴露语义偏差）**∨波次收尾∨修复批次后∨归档前；语义判读由子代理替代人，人只裁取舍；与 R30 分工：波后查本波偏离，放行查剩余问题 ⊘ 互代
□ 审者 ≔ 独立只读子代理 ∧ ≠实施者 ∧ ⊘ 带上轮拷问记录（防锚定）∧ 每轮新开 ⊘ 复用 ∧ 只读当前产物与仓库 ∧ ⊘ 改文件/commit
□ 审核包络 ≔ 派发前冻结为独立文件 `acceptance/verification/envelope-<N>.md`（兼容 `envelope-r<N>.md`；v2 `osmp step` 在全叶清零且待审时自动生成并同步 `acceptance/anti-patterns.tsv` 覆盖 `R01–R48`〔兼容 `R01–R43`〕，独立终审一并核对架构状态主权、双核心逻辑异常三态与 AST 架构精化闭合 ✗R43）：顶层五键 changed、invariants、exclusions、probe-budget、stop，不变量逐条带字母编号；审后每条不变量在该文件或报告里追加一行 `- <编号>：<凭据>`。包络内容{待验声明；本批触碰集 T 与受影响语义单元；不变量；显式排除；探针预算；收敛判据}；未变基线由 ⚙ 回归，审者重读契约而非重做全案；扩大范围须 Ω 先改包络再派
□ 发现三分 ≔ blocker{违反包络内不变量或使待验证据失真→入 frontier，附「不变量→生产入口最小反例→根因类→关闭条件」}；observation{包络外且不改变待验结论→入 observations，⊘ frontier；涉及安全/数据完整性/用户原话违约→Ω 先扩包络再判}；question{信息不足→标待证，⊘ 断言缺陷}；同根因的字段/别名/类型变体合并一条，按根因类计 frontier
□ 探针预算 ≔ 按已声明不变量列等价类，每类默认最多 3 个适用代表{边界，身份/类型/时序，拒绝路径}；随机变异仅从该矩阵取样且总数不超包络预算；只有复现揭示新根因类才追加探针并记原因，⊘ 以未列字段或未列威胁模型扩充 frontier
M'' ≔ ⟲{①审者按包络自建复现（隔离区 `/tmp/<change>-grill-r<N>/`∨gitignored；必调公共入口/真实路径——「helper 拒而公共入口放行」本身即缺陷；脚本 ⊬ 入库 R26）→ ②Ω 逐条三选一{成立→修，不成立→驳回附反证，范围外→列 observations 待裁} ⊘ 整批默认采纳∨驳回；裁定+证据入 ORCHESTRATION 台账；frontier 编号携轮次前缀（r4 N1——跨轮复用裸编号必误读）→ ③先红后绿（修复前公共入口复现/负例红⊢→修复后同脚本绿⊢，两侧输出入凭据；测试名带 rejects 却调 helper ≢ 红）→ ④修复后再审一轮（本批整体交新审者，重扫包络内受影响面+同机制他路；上批修复新增缺陷只在此轮暴露 ⊘ 同轮自证关闭）} → ⑤末轮放行 ≔ 审者输出扫描范围（查了什么/没查什么）+逐项证据+显式「frontier 空⊢」∧ Ω 复核 ∧ 范围外残留列 observations 逐条定「修/登记」⊘ 缩小包络∨「不影响功能」冒充空 ∧ ⑥提交树证据 ≔ 放行以提交树复跑⊢（未提交修复=「工作区时点」◷ ⊬ 计入放行）∧ 退出码直接检查（管道串联下 FAIL 可 exit 0）
□ 收敛判据 ≔ 包络覆盖矩阵全部有凭据 ∧ frontier 空 ∧ 上轮根因类已关闭 ∧ observations 逐条有处置 ∧ Ω 复核；「本轮没发现」或「继续随机变异未再命中」单独 ⊬ 收敛
□ 自驱与停线 ≔ 授权内连跑「审→裁→修→再审」⊘ 逐轮请示 ∧ 停线映射◉{范围变更，取舍，轮次上限，同类三振（同机制三次修复仍出新缺陷→停线升级交用户裁设计 ⊘ 继续打补丁）}=重大取向裁定 → 按派发令⑨上报
□ 派发令（Ω→审者，缺一勿发）≔ ①目标：<change> 当前状态与待验声明（已修/可放行清单）②契约源：proposal/design/specs/**/claims.tsv 原文，不转述 ③机判命令：`validate.sh claims <dir> s5|f`、`validate.sh closure <dir>` 与点名测试命令，原样可复跑 ④隔离复现：/tmp/<change>-grill-r<N>/ 自建，必调公共入口/真实路径 ⑤只读边界：⊘ 改文件/commit/装依赖 ⑥⊘ 历史：不递上轮报告与 Ω 假设（防锚定）⑦审核包络：待验声明/T/不变量/排除/探针预算/收敛判据，逐项可核对 ⑧报告格式：verifier（独立并 ≠实施者）/scope/inputs/not-given/envelope（指向包络文件，并带 `sha256=<hex>` 内容绑定）/completion（F 收尾启用反模式账时指向 `acceptance/anti-patterns.tsv`，并带 `sha256=<hex>` 内容绑定）/commands(含 exit；字段顺序无关、各占一行)/frontier（blocker 逐条：不变量→证据→处置，空则写“空”）/observations（无则写“无”）/convergence(envelope-covered=yes|no;prior-root-causes=closed|open;frontier=empty|open;observations=disposed|open)/verdict（放行|部分|不放行）
□ 报告落盘 ≔ Ω 逐字入 `acceptance/verification/round-N.md` ∧ `validate.sh verify <dir> f` 机判结构 ∧ 末轮须有 envelope 指针（启用反模式账时并校验 completion 指针与哈希）且每条不变量有凭据 ∧ frontier 空+verdict 放行才进 F3；设备验收另附 `validate.sh runtime-evidence <manifest.tsv>` 当前构建绑定（✗R40）；仅汇报不入档=未派发
□ 分工 ⚙claims/closure ↔ 子代理 ≔ claims 判结构/字面/退出码/变异击杀；closure 只判声明、引用与证据项在场，⊘ 宣称语义正确；post_* 条件充分性、派生结构唯一真源归 S5/M''/独立审计；二者 ⊘ 互代，齐备才放行

## 旧锚映射

§〇→〇｜§一→一（1.1 环境/1.2 划拨/1.3 等待表/1.4 verify ⇒ ⇥ 四门）｜§二→二｜§三→三｜§四→四｜§五→五｜§六→六｜§七→七｜§八+§九→八｜§十→九｜§十一→（R29/R30 指针并入〇–三）｜§十二→十｜§十三→十一
