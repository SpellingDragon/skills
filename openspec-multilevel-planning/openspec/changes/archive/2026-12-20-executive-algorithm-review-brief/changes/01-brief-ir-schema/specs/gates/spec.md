# gates：01-brief-ir-schema

#### Scenario: design_brief 高层设计简报字数预算、核心算法三要素与反编码噪音静态硬门及历史计划自动去噪投影 [C50]
- 当 校验包含或省略 design_brief 的 Plan IR 并构建 CanonicalReviewProjection
- 则 对显式声明的 design_brief 强制校验背景目标、概念架构与核心算法字数上限（违例报 plan:高层简报失格）、核心算法三要素输入前提+核心判据/状态分支+边界与不变量共 3~6 步及叶映射闭合（违例报 plan:核心算法披露缺失）、拦截源码路径后缀/函数参数返回值签名/机器 key=value/domain#leaf 叶号混入（违例报 plan:高层混入编码噪音）并纳入 semantic_hash 与 review_ack_digest；对历史未声明 design_brief 的计划经 strip_coding_noise 自动合成纯净四幕 executive_brief 投影且保持既有语义哈希零漂移
