# 审核包络 r3（executive-algorithm-review-brief F 收尾独立终审，由 osmp 自动冻结）

- changed: scripts/plan_ir.py, tests/test_plan_ir.py, scripts/logical_view.py, tests/test_logical_view.py, scripts/rules.tsv, references/anti-patterns/registry.tsv, SKILL.md, apply-orchestration.md, review-checklist.md, tests/test_docs_wiring.py
- invariants:
  - a 首日直译症状锚（`python3 -m unittest tests.test_executive_brief_direct -v`）由首日红转绿且无被测模块 mock
  - b 契约条款 [C50], [C51], [C52], [C53] 正负锚、变异击杀与生产消费者闭环全部成立；全部注册 unjudged 反模式与边界条件无退化
  - c 架构禁止依赖边零违例、约束性注释全部登记见证、写面不越出 allowed_roots
  - d 必答一问（若全部叶任务与门禁全绿归档，默认打开的审阅页主视口是否仍可能超过三点五屏（大于 3200px）、在主屏散落源码路径或函数参数签名与机器键值倾倒、遗漏核心算法三要素机理、出现导览步骤与右侧图表上下脱节或三列对比表被挤入窄栏、顶栏胶囊与键盘焦点反向乱跳，或点击图节点被弹窗强制劫持且批注草稿无法单条删除回退签字态？）实测回答为「不会」
- exclusions: 归档命令（openspec archive 属法定停点待用户明示）
- probe-budget: 只读验证与最小公共入口探针至多 8 条
- stop: 不变量 a-d 全部附带 exit 码实测凭据，frontier 为空且绑定 completion 报告 SHA-256
