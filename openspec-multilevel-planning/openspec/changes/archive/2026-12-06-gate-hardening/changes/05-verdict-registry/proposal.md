# Proposal: 05-verdict-registry — 显式规则号与全量登记

## 边界与依赖

- 依赖：01 至 04 与 06 全部入主干。本域改判决出口，而 anchors、constants、exempt、checkcov、claims 与补锚脚本都导入它，须独占树；登记以它们落地后的源码为准。
- 被依赖方：`checkcov`（`selftest` 与 F3 都调它）。
- 接口面：`verdict.fail`、`verdict.ok`、`checkcov.main`。
- 禁止事项：改判决消息的语义；改各检查器的判定条件。

## 症状

- T7 仅 `claims.py` 就有 22 条未登记判决，经出口与自行打印的模块合计约 93 条；规则号靠消息尾部提取，对部分消息提取出无意义的串。

## 范围

`scripts/` 下的 `verdict.py`、`checkcov.py`、`rules.tsv`、`claims.py`、`closure.py`、`leaf.py`、`verify.py`、`anchors.py`、`constants.py`、`exempt.py`、`backfill-anchors.py`，以及 `tests/` 下的登记负例。补锚脚本在 W3 先于本域落地并经判决出口报“推不出的叶”，它的规则号由 05.3 补上，否则元门在 05.3 之后恢复不了全绿。

## 执行顺序

三叶改同一批文件，必须串行：05.1 → 05.2 → 05.3。
