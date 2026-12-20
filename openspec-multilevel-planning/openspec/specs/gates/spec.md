# gates：门禁见证

#### Scenario: 伪造证据被拒 [C1] [C2]
- 当登记的命令不是运行器进程产出用例事件，或测试文件里没有该用例的声明
- 则 claims 判红

#### Scenario: 包络文件被校验 [C3]
- 当轮次报告指向独立的包络文件
- 则 verify 校验五键齐全、每条不变量有凭据且缺一判红，并校验报告所记的 sha256 内容绑定

#### Scenario: 规则降级被测出 [C4]
- 当任一登记规则的报错被降级为不判错，或登记表所列模块里有带规则号的判决而未登记
- 则前者使对应的负例测试变红，后者由 checkcov 直接判红

#### Scenario: 豁免到期 [C5]
- 当豁免指令过期、期限超过 30 天或签发人等于作者
- 则判红

#### Scenario: 契约常数唯一 [C6]
- 当同一契约常数出现两个定义点，或其字面值在定义点以外出现
- 则判红

#### Scenario: 逐叶锚 [C7]
- 当域叶行缺非空验证命令或缺任一种锚，或消费者锚的路径不存在、记号未出现在该文件，或一级 tasks 混入叶形行
- 则 `sub` 与 `orch` 判红

#### Scenario: 点名用例不被同名顶替 [C8]
- 当点名的用例与模块名或类名同名，而事件流里只有同模块或同类的其他用例
- 则 claims 判该行空转

#### Scenario: 包络指针按多个基准解析 [C9]
- 当报告里的包络指针写作相对报告所在目录的路径、相对变更目录的路径或绝对路径
- 则 verify 读到该包络并照常校验五键与逐条凭据；三个基准都找不到才判包络不可读

#### Scenario: 标题行结束字段块 [C10]
- 当报告的命令块之后紧跟 markdown 标题
- 则标题及其后的行不计入命令块，命令块只对真正的命令行要求记 exit

#### Scenario: 一级引用行不算叶形行 [C11]
- 当一级清单里的任务行带有 changes/ 引用
- 则 anchors 不把它判为叶形行；不带引用的点分编号行仍判混入

#### Scenario: 空转命令不算验证 [C15]
- 当测试类叶行的验证命令经运行器切段后没有任何测试运行器进程，且未标「验证（非测试）」
- 则 `leaf done/guard` 与 `anchors` 均判红；标非测试分类的叶行不在此判

#### Scenario: 消费者锚按扩展根解析 [C18]
- 当消费者锚的路径不在仓库根下，而 CLOSURE_EXTRA_ROOTS 的某个扩展根下有该文件且含记号
- 则 anchors 视同命中，测试文件判定与记号在场判定照旧
- 且扩展根未设或任何根下都没有该文件时仍判路径不存在

#### Scenario: 管道与分号 [C17]
- 当验证命令用管道或分号串联
- 则下游照常执行、退出码按 shell 语义，事件仍只取运行器原始输出
- 且「运行器不在原始 PATH」的拒绝照旧；「前置 PATH 整条拒绝」一款由本变更修改为：允许作子进程环境，身份绑定原始 PATH（见 [C12]）

#### Scenario: 运行器身份绑定原始 PATH [C12]
- 当登记命令用 PATH 前置一个同名假运行器（含工具链前缀形式）
- 则 runner 不执行它、不采信其输出，事件仍取原始 PATH 解析出的真实运行器
- 且 PATH 赋值（prepend 与 append）只作子进程环境，不再是整条拒绝的理由

#### Scenario: 凭据随树失效并复跑 [C13]
- 当已勾叶的凭据行记录的工作树哈希与当前不同，或该行没有哈希，或该行记为 nogit 而没有可比的哈希
- 则 leaf guard 复跑该叶的验证命令：通过则追加带当前哈希的新凭据，不通过则判红，并在该叶的树再次变化前保持红
- 且守卫被要求全量复跑时，不看哈希，对全部已勾叶复跑

#### Scenario: 手改台账不能续命 [C13]
- 当台账里出现手写的通过行，它没有哈希或哈希已不是当前树，而该叶的验证命令在当前树下并不通过
- 则 leaf guard 判红

#### Scenario: 判决必须登记 [C14]
- 当任一经判决出口的模块里有带规则号的判决未登记进规则表
- 则 checkcov 判红，无论该模块此前是否出现在表里

#### Scenario: 规则降级被负例测出 [C14]
- 当任一登记规则的判决被降级为通过
- 则对应的负例测试变红，checkcov 报降级被测出

#### Scenario: 规则号显式且精确 [C14]
- 当检查器调用判决出口时
- 则规则号必须显式给出；降级只认精确相等的规则号，输出行尾附规则号

#### Scenario: 存量叶行补齐三锚 [C16]
- 当对存量域运行补锚脚本并给出逐叶推导的消费者表
- 则叶行补上同行的正锚、负锚与消费者锚；正负锚取自闭包账，闭包账外的叶取自补锚输入表，消费者锚只取自输入表
- 且补齐后的叶行通过逐叶锚判定（夹具域全绿）

#### Scenario: 不编造消费者锚 [C16]
- 当某个叶行在输入表里没有消费者锚
- 则脚本不写消费者锚并点名报告该叶，逐叶锚判定继续判缺

#### Scenario: 消费者锚按扩展根判定 [C16]
- 当叶产出在生产仓外、消费者锚的路径不在主仓根下
- 则逐叶锚判定经 CLOSURE_EXTRA_ROOTS 在扩展根下解析该路径，命中且记号在场才通过

#### Scenario: 完成门判定运行器事件 [C19]
- 当叶行验证命令是测试类且未标「验证（非测试）」
- 则 `leaf done` 只在运行器事件非空、事件用例均在测试文件中声明、退出码 0 且无失败时勾选并留凭据
- 且任一条件不满足即判红，不勾选、不留通过凭据；guard 复跑同判

#### Scenario: 非测试显式分类 [C19]
- 当叶行以「验证（非测试）：」标注命令
- 则 `leaf done/guard` 照跑该命令并按退出码判定，不要求运行器事件与声明，台账记录分类

#### Scenario: 非测试标记不得自证 [C19]
- 当叶行标「验证（非测试）」而其命令含测试运行器段
- 则 `leaf done/guard` 判分类冲突并拒绝——标记不能把测试类命令洗成自由通道

#### Scenario: 声明遍历全部目标模块 [C21]
- 当验证命令点名多个测试模块
- 则 runner 逐个解析目标模块，用例在其中任一模块声明即视为已声明

#### Scenario: 批量事件接口
- 当完成门需要判「事件非空、全部声明」
- 则 run_all 按解析与执行结果返回全部事件及其声明状态；事件为空照实返回、不当作问题（空转由完成门判），问题只表示不可核

#### Scenario: 包络哈希不符 [C22]
- 当报告所引包络的 sha256 缺失或与文件内容不等
- 则 verify 判「包络哈希不符」，视同包络不可读

#### Scenario: 正例回放与负例并列 [C23]
- 当运行自测
- 则归档真实命令与工具链前缀、多模块、非测试分类三种真实形状作为正例被判定层接受，同时伪造运行器形状仍不被采信

#### Scenario: 就绪集与宽度按 DAG 计算 [C24]
- 当变更的叶行以 `⇥` 声明前置、设计 D2 的依赖列以严格语法声明域依赖
- 则 wave 只把未勾且前置全部满足的叶计入就绪集，宽度即就绪叶数，并就绪 ≥1 时给出 DISPATCH 建议

#### Scenario: 依赖不可解析即具名 [C24]
- 当叶行 `⇥` 后或 D2 依赖列出现严格语法之外的形态
- 则 wave 具名判红（叶前置不可解析／域依赖不可解析），不得静默当作无前置

#### Scenario: 无就绪叶零噪声 [C24]
- 当全部叶已勾或前置均未满足
- 则 wave 报无就绪叶且不输出 DISPATCH 建议

#### Scenario: 完成后给出并发提示 [C25]
- 当叶 done 成功且变更仍有就绪叶
- 则输出 HINT 行列出就绪数与可并派集合，但完成判定与台账凭据不受影响

#### Scenario: 全完与解析失败不制造噪声 [C25]
- 当变更全部叶已勾，或依赖声明不可解析
- 则全完时不出提示；解析不可解析时 leaf done 仍完成但输出带规则号的 FAIL 行（leaf:依赖不可解析），leaf status 非零退出

#### Scenario: 调度闭环接线 [C26]
- 当阅读 SKILL 的 ⚙ 列表与 apply §九
- 则 wave 命令在列，且 M' 明写回收后先跑 wave、就绪 ≥2 时并发派发；接线测试对缺失即判红

#### Scenario: 承诺见证三分类强制闭合 [C27]
- 当 运行 witness.py 与 claims.py 校验承诺登记表
- 则 强制区分 test/detector/unjudged，拦截无运行器 test、含运行器或 shell -c 的 detector 及缺理由 unjudged

#### Scenario: 约束性注释必须登记见证 [C28]
- 当 扫描范围内源码引号外注释命中规范性约束词
- 则 未在 constraint-comments.tsv 登记 check: 或 unjudged: 者具名判红并定位文件与行号

#### Scenario: R01-R41 全覆盖与四要素反模式处方诊断 [C29]
- 当 校验反模式注册表或格式化任意门禁 FAIL 判决行
- 则 R01-R41 100% 绑定真实规则号或 unjudged 审计协议，且违例输出含 R#、file:line 实证、危害机理与标准处置步骤

#### Scenario: 完成期命中账哈希硬门与退役升层门控 [C30]
- 当 启用变更进入 verify f 或执行 antipattern retire/escalate
- 则 verify f 强制校验 completion 报告存在且 SHA-256 相符，retire 与 escalate 满足静默期、负例回放与累计命中门控

#### Scenario: 计划真源归一化与规划期反模式静态拦截 [C31]
- 当 加载 plan.json 或等价 plan.yaml 并执行规划期校验
- 则 归一化语义哈希相等，静态拦截无症状溯源叶、指向测试的消费者锚、含 mock 的症状锚与依赖环

#### Scenario: 向下单向确定性编译兼容物理门禁且防手改漂移 [C32]
- 当 从合法 Plan IR 编译物理层 OpenSpec 产物并执行漂移检查
- 则 生成产物 100% 通过 validate.sh review 与 witness.py，保留台账已证勾选态并拦截任何人工私改派生文件

#### Scenario: 离线四视图、合单 DAG 与签字锁横幅可视化 [C33]
- 当 从 Plan IR 渲染 LOGICAL_PLAN.html
- 则 零外部 CDN 依赖渲染症状契约 Diff、架构禁边 SVG、数据流对比、合单工单 DAG 下钻抽屉与 UNSIGNED/SIGNED/DRIFTED 横幅

#### Scenario: 无状态步进、任务类型路由、签字篡改打回、触碰集合单与幂等包络投喂 [C34]
- 当 零会话上下文运行 osmp step/sign
- 则 不创建 state.json，确定性返回 NEXT_TASK_TYPE、EXECUTOR_ROLE 与 OMEGA_GUIDANCE，篡改契约打回检查点，touches 相交自动合单并发吐单，全叶绿后冻结 M'' 包络且重复调用逐字节幂等

#### Scenario: 交单五重反模式围栏拦截、四要素处方与交回 Ω 类型输出 [C35]
- 当 子代理运行 osmp done 交单
- 则 依次核验写面白名单、架构禁止依赖边、锁定症状锚 AST、约束注释登记与运行器真实事件，违例拒收输出 SUBAGENT_FENCE_REPAIR 与四要素处方，通过输出 OMEGA_FIVE_CHECKS_AND_STEP 引导交回主代理 Ω

#### Scenario: 单按钮喂食器协议、主代理 Ω 分工引导、追问卡三要素规范与本变更自举闭合 [C36]
- 当 检查 SKILL.md、apply-orchestration.md、review-checklist.md 与本变更自举产物
- 则 完整接入 osmp step/sign/done、主代理默认仅履行 Ω 职责并按 NEXT_TASK_TYPE 分派子代理引导与追问卡三要素规范，保留 C26 wave 兼容，且本变更自身生成 plan.json 与 LOGICAL_PLAN.html

#### Scenario: 全维架构状态主权与双核心逻辑增量真源校验、v1 废弃拦截及主动审阅焦点导出 [C37]
- 当 加载并校验 v2 plan.json 或 plan.yaml 并派生主动审阅焦点摘要
- 则 拒绝残留 dataflow/allow_edges 废弃字段，强制校验模块端口签名、依赖边 op、Authority/Projection 状态主权、ADR 否决项与双核心逻辑（时序分叉或状态转移三态），拦截任何无承载叶映射的非 keep 增量，并确定性生成 review_checkpoints 与 review_ack_digest

#### Scenario: 架构端口、状态主权、ADR 与双核心逻辑增量单向编译入 design.md 及派生账 [C38]
- 当 从 v2 Plan IR 单向编译物理 OpenSpec 四件套与防漂移清单
- 则 design.md 完整呈现 ADR 取舍、组件端口与依赖边增量、状态主权表、对齐控制流分叉及状态机转移异常三态（消除硬编码修法套话），100% 通过 validate.sh review 并拦截人工私改派生文件

#### Scenario: 渐进披露离线 HTML、同构叠加架构 SVG、核心逻辑对齐分叉 Diff 与勾选解锁 --ack 签字台 [C39]
- 当 从 v2 Plan IR 渲染离线自包含 LOGICAL_PLAN.html
- 则 零外部 CDN 依赖按渐进披露置顶 ADR 与主动审阅勾选台、同构叠加染色架构与状态主权 SVG（+/-/~/keep 1跳爆炸半径）、对齐时序分叉与状态转移三态 Diff、末位合单工单 DAG，且未全勾选焦点前锁定 --ack 签字命令

#### Scenario: Parnas 主动审阅 --ack 签字硬门、AST 架构精化围栏与 R01-R43 全覆盖处方闭合 [C40]
- 当 运行 osmp step/sign/done 或校验反模式注册表
- 则 osmp step 不直吐 --ack 明文，osmp sign 缺有效 --ack 拒签并报 R42，osmp done 与收尾门以 AST 实测拦截删除边残留依赖、strict_edges 未声明跨模块暗边与缺失端口符号并报 R43，R01-R43 注册表与 checkcov 100% 闭合

#### Scenario: 技能文档四件套接线架构逻辑增量与主动审阅协议及本变更纯 v2 自举闭合 [C41]
- 当 检查 SKILL.md、apply-orchestration.md、review-checklist.md、validate.sh 与本变更自举产物
- 则 完整写明架构状态主权与双核心逻辑增量表示、同构叠加与对齐分叉 Diff、--ack 主动审阅签字硬门及 AST 精化围栏，清除本变更过渡字段完成纯 v2 plan.json 与 LOGICAL_PLAN.html 自举并通过全套端到端直译锚

#### Scenario: 人话化审阅表述导出、图表认知决策单元聚合与 100% 增量 --ack 摘要闭合 [C42]
- 当 从 v2 Plan IR 导出 derive_review_checkpoints、derive_review_units 与 review_ack_digest
- 则 彻底消除 owner=... | derived_from=- 与 failure_post(disk=...) 机器键值拼接，输出面向人类决策的通顺中文表述与 unit_id 归属，按 ADR、架构与状态主权、时序分叉、状态机聚合导出图表审阅单元且 100% 覆盖底层非 keep 增量参与 review_ack_digest 计算

#### Scenario: 五类零 CDN 原生 SVG 工程图、图上原位点批进度导航与绝对路径双模签字台 [C43]
- 当 从 v2 Plan IR 渲染离线自包含 LOGICAL_PLAN.html
- 则 零外部 CDN 渲染 ADR 方案对比流图、分层拓扑+圆柱真源派生架构图、参与者泳道时序分叉图、有向转移弧+三色胶囊状态机图、跨波次前置连线工单 DAG 五类原生 SVG，取消独立键值文字墙改为各图右上角原位批准开关与浮动进度跳转条，并输出 shlex 转义真实绝对路径命令、file:// 剪贴板回退、Agent 回执及微服务端一键直签按钮

#### Scenario: 127.0.0.1 会话令牌审阅微服务端一键直签、绝对路径步进指引与 R42 全单元确认门控 [C44]
- 当 运行 osmp step 或启动 osmp review 本地审阅微服务端调用 /api/sign
- 则 osmp step 输出绑定真实绝对路径的 osmp review 与掩码签字命令（不泄露 --ack 明文），osmp review 仅绑定 127.0.0.1 并在内存注入一次性令牌，/api/sign 严格拦截缺失/错误令牌（osmp:审阅会话令牌非法）与未全选图表单元（osmp:审阅焦点未确认，R42），全确认后直调 cmd_sign 写入 plan.lock.json 并通过 checkcov 与 antipattern coverage

#### Scenario: 技能文档四件套接线图表原位审阅与双模直签协议及本变更五图自举闭合 [C45]
- 当 检查 SKILL.md、apply-orchestration.md、review-checklist.md、scripts/validate.sh 与本变更自举产物
- 则 完整写明 osmp review 本地一键直签与静态绝对路径双模签字协议、五类原生 SVG 图表与图上原位点批审阅规范，保持 C26/C36/C41 兼容，重绘本变更五图 LOGICAL_PLAN.html 并通过四条端到端直译症状锚

#### Scenario: 单一规范化投影 CanonicalReviewProjection、全局 1:1 稳定 ID 同构与 6-Hash 真源信封计算 [C46]
- 当 从 Plan IR、probe.json、工作树代码快照与 counterexamples.json 构建审阅投影与真源信封
- 则 导出全局唯一稳定 Archify ID、同源分桶爆炸半径计数、1-Hop 诱导子图与 100% 闭合 derive_review_units 的面板映射，并确定性计算 6-Hash 真源信封（plan_semantic_sha256、ack_digest、base_commit、probe_sha256、cand_tree_sha256、counterexamples_sha256）

#### Scenario: 基于 Archify 硬依赖的一页式 Explainer 证据控制台、Architecture Delta 三态图与零孤岛双向交互 [C47]
- 当 调用 logical_view.render_html 编译 Stage-A 与 Stage-B 离线审阅台
- 则 硬校验 archify CLI 就绪（缺失报 view:archify依赖缺失），单向编译并通过 archify finalize explainer 与 compare architecture 校验（失败报 view:archify编译失败 且不污染目标文件），原子输出零外部 CDN、零 emoji、零 6-Tab 孤岛、零重型播放器、零截断的单轴证据控制台（含 #answer 结论先行、左 Steps/Diff 右 1-Hop 超集图、Architecture Delta 模态抽屉、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流及划词/节点原位批注），并落盘 .osmp/archify/view-manifest.json 支持 check_view_drift

#### Scenario: 6-Hash CAS 视图防过期门控（409 VIEW_STALE）、.osmp/feedback.json 无状态返工回路与 Stage-B 批注并入裁决 [C48]
- 当 通过 osmp review（/api/status、/api/sign、/api/feedback、/api/rule）或 CLI（osmp sign、osmp feedback、osmp rule、osmp step）提交审阅动作
- 则 实时比对请求 6-Hash 信封与磁盘真源（失配返 409 osmp:视图真源过期 ✗R29），Stage-A 批注写入绑定 target_semantic_sha256 的 .osmp/feedback.json 后硬拦截 osmp sign（osmp:存在未决批注 ✗R42）并驱动 v2/v3 osmp step 纯函数返回 OMEGA_PLAN_REPAIR（FEEDBACK_PENDING）直至 plan.json 哈希演进，Stage-B reject 原位批注 notes[] 原子写入 .osmp/rulings.json 并失效关联已证工单收据

#### Scenario: 新增四条规则 checkcov 降级击杀闭合、技能四件套文档接线 Archify 证据控制台及自举端到端验收 [C49]
- 当 运行 checkcov、antipattern coverage、test_docs_wiring 与端到端直译症状锚
- 则 scripts/rules.tsv 完整登记 view:archify依赖缺失、view:archify编译失败、osmp:视图真源过期、osmp:存在未决批注 并 100% 击杀降级变异，SKILL.md、apply-orchestration.md、review-checklist.md、scripts/validate.sh 完整接线 archify 一等依赖、osmp feedback 与 6-Hash CAS 真源对齐协议且兼容 C26/C36/C41/C45，本变更自举产物与全仓 selftest 全绿

#### Scenario: design_brief 高层设计简报字数预算、核心算法三要素与反编码噪音静态硬门及历史计划自动去噪投影 [C50]
- 当 校验包含或省略 design_brief 的 Plan IR 并构建 CanonicalReviewProjection
- 则 对显式声明的 design_brief 强制校验背景目标、概念架构与核心算法字数上限（违例报 plan:高层简报失格）、核心算法三要素输入前提+核心判据/状态分支+边界与不变量共 3~6 步及叶映射闭合（违例报 plan:核心算法披露缺失）、拦截源码路径后缀/函数参数返回值签名/机器 key=value/domain#leaf 叶号混入（违例报 plan:高层混入编码噪音）并纳入 semantic_hash 与 review_ack_digest；对历史未声明 design_brief 的计划经 strip_coding_noise 自动合成纯净四幕 executive_brief 投影且保持既有语义哈希零漂移

#### Scenario: 四幕高层与核心算法主视口、左右同屏并排引导布局、零编码噪音与唯一默认折叠底层契约附录 [C51]
- 当 调用 logical_view.render_html 编译显式 design_brief 或历史兼容计划的 LOGICAL_PLAN.html
- 则 主视口 .board 自上而下固定为四幕（①#answer 变更背景与目标三要点 → ②高层架构全景左 2~5 步人话因果导览右常驻紧凑概念拓扑图 .panel-body.guided → ③核心算法与关键机制左 3~6 步三要素机理卡右常驻流程/分叉图 .panel-body.guided → ④#panel-tradeoffs-impact 关键方案取舍与外部影响单张满宽表），主视口可见文本零 _format_module_detail 键值墙、零 KEEP 模块文字表、零窄栏挤压三列对比表且 1440x900 默认总高度不超过 3200px；端口签名、符号、状态载体、异常三态 DISK/MEM/RETRY、#work-orders-dag 波次泳道与全量真实 Git Diff 100% 零截断收纳于页尾默认关闭的 <details id="osmp-contract-appendix">

#### Scenario: 单轴 100% 同序焦点步进、统一原位批注入口、图节点原生点击恢复与批注草稿编辑删除回退 [C52]
- 当 审阅者在 LOGICAL_PLAN.html 使用顶栏胶囊、J/K/Space 键盘步进、点击 SVG 图节点或增删改原位批注草稿
- 则 DOCK.units 与顶栏 [data-jump-unit] 胶囊严格对齐页面 DOM 自上而下单元出现顺序（Act 2 -> Act 3 -> Act 4）零反向跳动，CSS 隐藏冗余 Archify .ask-button 追问入口，移除 [data-node-id] 点击弹窗劫持以恢复图节点原生聚光与源码卡检视，且每条批注草稿提供 [data-edit-note] 编辑与 [data-del-note] × 删除控件，删空草稿后主 CTA 即时从提交返工批注态回退至核签锁定态

#### Scenario: 新增三条简报规则 checkcov 变异击杀闭合、技能文档接线四幕高层+核心算法审阅规范及真实视口端到端验收 [C53]
- 当 运行 checkcov、antipattern coverage、test_docs_wiring 与端到端直译症状锚 test_executive_brief_direct
- 则 scripts/rules.tsv 与 references/anti-patterns/registry.tsv 完整登记 plan:高层简报失格、plan:核心算法披露缺失、plan:高层混入编码噪音 并 100% 击杀降级变异，SKILL.md、apply-orchestration.md、review-checklist.md 完整接线 design_brief 高层设计+核心算法三要素披露与 #osmp-contract-appendix 编码收底协议且保持 C26/C36/C41/C45/C49 兼容，真实浏览器或几何门禁验证 1440x900 主视口高度 <= 3200px、左右同屏并排生效且全仓 selftest 全绿
