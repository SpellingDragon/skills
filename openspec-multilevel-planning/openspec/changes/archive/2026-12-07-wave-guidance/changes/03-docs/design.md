# Design: 03-docs

## 口径

- `SKILL.md` 的 ⚙ 列表新增一行：`scripts/validate.sh wave <change-dir>   # 就绪集/宽度/DISPATCH 建议；依赖不可解析即具名`。
- `apply-orchestration.md` §九 M' 的⑤后补一句：回收后先跑 `validate.sh wave`，就绪 ≥2 时按其 DISPATCH 建议并发派发，⊘ 逐叶串行。
- `tests/test_docs_wiring.py`：`check_docs(skill_text, apply_text)` 返回缺失项列表；正例读真实文件断言无缺失，负例传夹具文本断言点名缺失（拒绝路径）。

## 测试写法约束

- 用例直接读仓库根的两份文档；负例用内存字符串夹具，不改真实文件。
