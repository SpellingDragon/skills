# ORCHESTRATION: archify-evidence-console-review

## 一、结论

以人为本彻底重构审阅工作台：将 archify 确立为与 openspec 对等的一等硬依赖，移除 logical_view.py 中 2800+ 行脆弱手搓 SVG、6-Tab 孤岛、内嵌滚轮劫持与重型针孔播放器，重构为基于 Archify Explainer（结论先行、12 栅格问题驱动面板、10px 字号底线保护、正文词汇与图节点双向悬停聚光、1/N 原位步进条、1-Hop 变更超集图与原位删除幽灵几何、Semantic Passport 源码卡片）与 Architecture Delta（Before/Delta/After 全图拓扑三态审计）的一页式证据控制台，并通过单一规范化投影 CanonicalReviewProjection、6-Hash 真源信封 CAS 乐观并发防过期门控（409 VIEW_STALE）、内容寻址 localStorage 命名空间与无状态双向批注返工凭证（.osmp/feedback.json 驱动 OMEGA_PLAN_REPAIR，Stage-B 批注并入 .osmp/rulings.json）锁死七方数据一致性。；全流程经签字快照锁与无状态喂食器驱动：W1(01-truth-projection#01.1)；W2(02-archify-console#02.1, 03-cas-feedback-server#03.1)；W3(04-docs-checkcov-e2e#04.1)。

## 二、编排四问

- **次序**：W1(01-truth-projection#01.1)；W2(02-archify-console#02.1, 03-cas-feedback-server#03.1)；W3(04-docs-checkcov-e2e#04.1)，按前置满足与 `touches` 连通分量合单并发派发。
- **授权**：每单严格限制于叶 `touches` 白名单，禁止触犯 `forbidden_edges`。
- **凭据**：一律经 `osmp done` / `leaf done` 凭运行器事件写入 `acceptance/ledger.tsv`。
- **释放**：任一工单落账后运行 `osmp step` 纯函数重算就绪集当场续派。

## 三、明细

详见 [design.md](design.md)（D1–D5）与 `LOGICAL_PLAN.html` 四视图。

## 四、台账

- 编译初始化：从唯一计划真源 `archify-evidence-console-review` 单向生成物理 OpenSpec 产物。
- S5 自审与首日红锚：`implement` 落地零 mock 首日红锚 `tests/test_archify_evidence_console_direct.py`（4/4 FAIL 入 `acceptance/red/archify-evidence-console-day1.log`）；独立只读审计 `round-1.md` 结论 `放行`（`verify s5` 21/21 PASS）；人类核签 `OSMP_HUMAN_REVIEW_APPROVED` 后执行 `osmp sign` 锁定 `plan.lock.json`（`sha256=52b89652c8f3...`）。
- S6 三波实施全叶落账：W1 `WO-01-truth-projection_01_1`、W2 并行 `WO-02-archify-console_02_1` ∥ `WO-03-cas-feedback-server_03_1`、W3 `WO-04-docs-checkcov-e2e_04_1` 全部由独立 `implement` 子代理经 `osmp done` 过围栏落账至 `acceptance/ledger.tsv`（4/4 `FENCE: PASSED`）。
- Ω 跨域裁决修复（✗R8）：①消除 `scripts/ephemeral_engine.py:958-965` 与 `scripts/osmp.py` 重复登记的 `osmp:存在未决批注` 判决出口（改走 `OSMP_DEGRADE` 路径，`checkcov` 206/206 PASS）；②对齐 `tests/test_v3_ephemeral_e2e.py:1015-1021` 硬阻断区正则至 `id="stage-b-hard-blocks"`。
- Ω 真实 Chrome Playwright 端到端实测与 UI/交互闭环修复（✗R8）：实测捕获并修复 7 项端到端缺陷——①`scripts/plan_ir.py` 为 `base`/`head` 架构快照区分 `snapshot_side` 并压缩节点副标签，使 `Architecture Delta` 准确检出 `13 CHANGED`（5 组件 + 8 契约边）且无断词；②`scripts/logical_view.py` 修复 Archify `<header class="panel-head">` 原位确认复选框与 `[C 批注]` 注入并将复选框双射纳入编译期断言，同时将明细与 Stage-B 裁决框移出 `panel-body guided` 两栏网格；③修复 `Space` 快捷键勾选后自动推进至下一未确认单元；④对齐 `collectStageBRulings()` 载荷为 `counterexample_id` + `decision` 使 `POST /api/rule` 返回 `200` 落盘 `.osmp/rulings.json`；⑤折叠顶部离线 CLI 图例栏至页尾 `<details id="osmp-offline-tools">`、精炼 `#answer.summary` 并以 `<details id="osmp-full-why">` 保留完整零截断意图、优化跳转胶囊中文短名与 `SIGNED`/琥珀色批注 CTA 状态。真实 Chrome 5 条路径全绿（`consoleErrors: []`、`pageErrors: []`、`/api/feedback`/`/api/sign`/`/api/rule` 全 `200` 且三类凭证全落盘）。
- M'' round-2 独立终审打回与双阻塞根因闭合（✗R8）：独立只读终审 `acceptance/verification/round-2.md` 捕获 2 项真实阻塞项——①嵌套子目录 Git 仓（父目录含 `.git`）下 `scripts/plan_ir.py` 计算 `cand_tree_sha256` 混用 Git 顶层相对路径与子目录根导致已跟踪文件退化为 `__ABSENT__` 与 `exclude_rel_cdir` 失效：已按先红后绿补齐 `tests/test_plan_ir.py::test_nested_subdir_git_repo_cand_tree_sha256_tracks_files_and_excludes_change_dir`，在 `scripts/plan_ir.py` 统一以 `git rev-parse --show-toplevel` 裁剪前缀与作用域，`osmp view` 后 `logical_view.check_view_drift` 返回 exit 0；②`claims f` 报 `C46–C49` 缺红日志与变异记录：在 `scripts/plan_compile.py::_render_claims_tsv` 自动绑定在档红日志与 `acceptance/mutations/<id>.diff`（不动已签 `plan.json`，附 `tests/test_plan_compile.py` 单测），落地 `C46.diff`–`C49.diff` 四份最小生产源码变异补丁，`osmp compile` 后 `validate.sh claims ... f` 28/28 PASS（4/4 红日志在档 + 4/4 变异击杀 `failed=1`）。
