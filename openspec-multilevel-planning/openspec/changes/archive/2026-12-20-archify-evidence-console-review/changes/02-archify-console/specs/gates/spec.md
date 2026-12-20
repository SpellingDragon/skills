# gates：02-archify-console

#### Scenario: 基于 Archify 硬依赖的一页式 Explainer 证据控制台、Architecture Delta 三态图与零孤岛双向交互 [C47]
- 当 调用 logical_view.render_html 编译 Stage-A 与 Stage-B 离线审阅台
- 则 硬校验 archify CLI 就绪（缺失报 view:archify依赖缺失），单向编译并通过 archify finalize explainer 与 compare architecture 校验（失败报 view:archify编译失败 且不污染目标文件），原子输出零外部 CDN、零 emoji、零 6-Tab 孤岛、零重型播放器、零截断的单轴证据控制台（含 #answer 结论先行、左 Steps/Diff 右 1-Hop 超集图、Architecture Delta 模态抽屉、6-Hash 信封、内容寻址 localStorage、J/K/Space/C 键盘流及划词/节点原位批注），并落盘 .osmp/archify/view-manifest.json 支持 check_view_drift
