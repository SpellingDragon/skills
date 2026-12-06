# Design: 01-verify-parsing

## 口径

- 切块：遇 markdown 标题行（`^#{1,6}\s`）结束当前字段块，该行及其后内容不归任何块，直到下一个键行。
- 包络指针：基准依次为变更目录、报告文件所在目录、绝对路径；取第一个存在的文件；三个基准都找不到才判“包络不可读”。
- 错误消息点名实际尝试过的基准数，便于作者自查。

## 测试写法约束

- 用例直接调用 `verify.main()`，用例体字面出现入口名 `main`。
- `test_verify_resolves_envelope_next_to_report`：包络与报告同目录，指针写作 `envelope-1.md`，期望 exit 0。
- `test_verify_stops_commands_at_heading`：命令块后紧跟 `## 备注` 与一行无 exit 的正文，期望 exit 0。
- `test_verify_rejects_missing_envelope`：指针在三个基准下都不存在，期望 exit 1 且输出含“包络不可读”。
