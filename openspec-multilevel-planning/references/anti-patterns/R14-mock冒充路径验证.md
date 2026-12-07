# R14 mock 冒充路径验证

- 挂点：t5 自审卫；checklist c1–c5
- 关联：R24、R38

## 危害

monkeypatch 通过 ≠ 远端/真实路径可用（corpus 远端直到执行期才首验）。

## 正例

review 加“真实路径验证”单列任务检查。

## 原教训（留档，只增不改）

- **R14 mock 冒充路径验证**：monkeypatch 通过 ≠ 远端/真实路径可用（corpus 远端直到执行期才首验）。→ review 加“真实路径验证”单列任务检查。
