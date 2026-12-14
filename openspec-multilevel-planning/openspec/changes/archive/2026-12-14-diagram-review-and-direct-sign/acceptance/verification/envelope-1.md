# 审核包络 r1（diagram-review-and-direct-sign S5 规划收口独立语义审查，冻结于派发前）

- changed: openspec/changes/diagram-review-and-direct-sign 一级与 01–04 四域四件套、plan.json、LOGICAL_PLAN.html、acceptance/claims.tsv、acceptance/comment-scope.txt、acceptance/constraint-comments.tsv、acceptance/red/diagram-review-day1.log、tests/test_diagram_review_direct.py
- invariants:
  - a 用户原话痛点（P1 HTML 提示命令不可直接执行且不够方便、P2 审阅批准项难读懂需优化表述并尽量用图表表达不要让人看字、P3 确认追问卡 A2 本地微服务端一键直签+静态绝对路径双模降级与 B2 全 SVG 图表化+图上原位点批+按决策单元聚合）均完整映射至四域叶任务 01.1–04.1 与直译锚 D1–D4，无悬空叶
  - b 全部 S5 规划结构门禁（validate.sh review、claims s5、witness、comments、closure、wave、osmp step）均 exit 0，W1（01.1）冻结 derive_review_units 契约，W2（02.1 与 03.1）写面完全不相交可安全并发，W3（04.1）写面与首日锁定症状锚严格隔离
  - c 首日直译测试 tests/test_diagram_review_direct.py 四条用例 D1–D4 已落盘且在实现前真实全红（4/4 FAIL），红日志落盘于 acceptance/red/diagram-review-day1.log，零语法/导入低级错误且零被测模块 mock（✗R14/R33）
  - d [C42]–[C45] 契约与各域 spec 双向闭合且命令与叶 verify 逐字相等，每叶冻结正锚、负锚与非测试消费者锚，必答一问（must_answer_no）与 ADR-1..ADR-3 语义自洽且 R42 主动审阅安全强度零退化
  - e 除预期为红的首日直译锚 tests/test_diagram_review_direct.py 外，仓内既有 381 项存量单测保持 100% 通过零破坏
- exclusions: S6 各域尚未编写的实现源码与 F 阶段变异补丁，以及法定停点 osmp sign（待人类审阅确认）
- probe-budget: 只读验证命令至多 8 条
- stop: 五条不变量 a–e 均有带 exit 码的实测凭据，语义偏差入 frontier，包络外项入 observations
