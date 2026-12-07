# 审核包络 r2（wave-guidance 末轮，冻结于派发前；覆盖最终实现态）

- changed: 三叶全部落地（01.1 wave 核心：严格语法、就绪集/宽度/DISPATCH、四条规则入表；02.1 done/status 接入：HINT/WARN/WAVE，只写 stdout；03.1 文档接线与接线测试）；validate.sh 的 wave 分派（Ω 单写）；claims f 三条承诺取证（变异补丁与红日志，来源=变异应用后的捕获）。
- invariants:
  - a 三症状各有原话/探针与落点叶，三叶已勾（台账在案）
  - b 契约场景与实现一致；严格语法在 design/spec/叶行/测试四处同名；[C24]–[C26] 均 green 且有变异击杀
  - c 依赖与写面无越界；wave↔leaf 以延迟导入解循环；F1 写面零越界
  - d 三域逐叶锚与 closure 均 exit 0；提示为 warn 级、不改完成判定与凭据
  - e 无削弱：不可解析即具名判红不静默；done 失败路径无提示；红线直译锚 W1–W4 全绿
  - f F2 自测与全量测试全绿（selftest exit 0、discover OK）；claims f exit 0；round-2 的 envelope 指针带 sha256 内容绑定
- exclusions: 主仓变更；重型构建
- probe-budget: 命令总数至多 10 条
- stop: 六条不变量均有带 exit 的凭据；frontier 空
