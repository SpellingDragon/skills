# Proposal: 02-archify-console

## Why

M2: Archify Explainer 证据控制台、Architecture Delta 与 OSMP Decision Dock 编译器：重写 scripts/logical_view.py 删除手搓 SVG/6-Tab/播放器代码，接入 resolve_archify_cli 硬依赖与 archify finalize explainer / compare architecture 原子编译，注入极薄 OSMP Decision Dock（单行顶栏、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流、划词/节点原位批注、Stage-B 三态裁决与 Architecture Delta 抽屉）并同步更新视图单测

## What Changes

- `02.1`：重构 scripts/logical_view.py 为 Archify 一页式证据控制台与 Architecture Delta 原子编译器并同步升级三套视图测试

## 边界与依赖

- 依赖：01-truth-projection#01.1
- 被依赖方：04-docs-checkcov-e2e
- 接口面：logical_view.resolve_archify_cli() -> tuple / logical_view.render_html(change_dir, output_path=None) -> tuple / logical_view.check_view_drift(change_dir) -> tuple
- 禁止：禁止保留 6-Tab 孤岛、_wrap_pan_viewport 滚轮劫持框或时间轴重型播放器，禁止在 archify 缺失或失败时静默回退手搓 HTML，禁止外部 CDN 引用或 emoji 字符，禁止把会话令牌落盘静态 HTML
