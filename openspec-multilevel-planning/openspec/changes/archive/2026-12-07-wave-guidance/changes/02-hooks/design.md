# Design: 02-hooks

## 口径

- `cmd_done` 成功（已勾选）后：调 `wave.summary(change)`。就绪 ≥1 → 输出 `HINT wave:就绪 N 叶：a ∥ b（派发前核 touch 面）`；无就绪 → 不输出；解析不可用 → `WARN wave:<原因>`（warn 级，不改变退出码与凭据）。
- `cmd_status` 末尾附 `WAVE:` 一行（同 summary 的摘要行）。
- 提示只在 done 成功路径追加；done 失败路径不追加（避免噪声与误导）。

## 测试写法约束

- 用例直接调 `leaf.main()`（mock argv），夹具用临时目录造变更与 D2/叶行；断言 HINT/WARN/WAVE 行的出现与缺席，不改既有完成判定断言。
