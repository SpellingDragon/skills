# Design: 02-archify-console

保留 compute_work_orders、ready_work_orders、batch_by_wave_concurrency、group_touch_components、lock_status_of、build_cli_commands（新增 feedback_cmd_prefix）公开接口完全兼容；render_html 在 .osmp/archify/ 写入规范化 review.explainer.json 与 base/head.architecture.json，带 ARCHIFY_UPDATE_CHECK_DISABLED=1 与 ARCHIFY_UPDATE_NOTICE_DISABLED=1 调用 archify（对相同 (archify_version, spec_sha256) 可复用本地内容寻址确定性缓存加速重复编译，但每次均执行 unit_id 双射断言与原子 os.replace 并写 .osmp/archify/view-manifest.json）；前端注入 #osmp-truth-envelope、顶栏状态/焦点进度/Delta 模态按钮/自适应主 CTA（签字/返工批注/反例裁决）、各决策面板右上角 data-unit-id 确认开关与 [C 批注] 按钮，桥接 Archify CSS.highlights 划词批注至内容寻址 localStorage 命名空间 osmp:v3:<change>:<plan_sha>:<ce_sha>，并同步升级 test_logical_view.py、test_diagram_review_direct.py 与 test_arch_logic_delta_direct.py。

- `02.1` 触碰集：`scripts/logical_view.py`, `tests/test_logical_view.py`, `tests/test_diagram_review_direct.py`, `tests/test_arch_logic_delta_direct.py`
