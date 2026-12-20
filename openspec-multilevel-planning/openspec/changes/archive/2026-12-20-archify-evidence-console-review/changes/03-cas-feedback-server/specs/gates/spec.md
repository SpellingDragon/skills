# gates：03-cas-feedback-server

#### Scenario: 6-Hash CAS 视图防过期门控（409 VIEW_STALE）、.osmp/feedback.json 无状态返工回路与 Stage-B 批注并入裁决 [C48]
- 当 通过 osmp review（/api/status、/api/sign、/api/feedback、/api/rule）或 CLI（osmp sign、osmp feedback、osmp rule、osmp step）提交审阅动作
- 则 实时比对请求 6-Hash 信封与磁盘真源（失配返 409 osmp:视图真源过期 ✗R29），Stage-A 批注写入绑定 target_semantic_sha256 的 .osmp/feedback.json 后硬拦截 osmp sign（osmp:存在未决批注 ✗R42）并驱动 v2/v3 osmp step 纯函数返回 OMEGA_PLAN_REPAIR（FEEDBACK_PENDING）直至 plan.json 哈希演进，Stage-B reject 原位批注 notes[] 原子写入 .osmp/rulings.json 并失效关联已证工单收据
