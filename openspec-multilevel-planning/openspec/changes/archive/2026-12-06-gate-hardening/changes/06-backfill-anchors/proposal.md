# Proposal: 06-backfill-anchors — 存量叶行补同行三锚

## 边界与依赖

- 依赖：脚本叶等 02-anchor-rules 与 04-ledger-freshness 入主干（脚本与测试导入 leaf、anchors）；七域叶等脚本叶入主干（补锚结果由 anchors 的规则判形）。
- 被依赖方：主仓在飞变更 `unsupported-engines` 的七个域。
- 接口面：`backfill.main`，子命令为 `backfill-anchors.py <域目录> --consumers <tsv> [--write]`。
- 禁止事项：编造消费者锚；改归档变更；改主仓叶行的验证命令；触碰主仓除该域 `tasks.md` 外的任何文件；用 `git checkout` 回退补锚，主仓这些文件随时可能有在途未提交改动（规划时实测该目录干净）。

## 症状

- T4 主仓在飞变更 7 个域共 69 个叶行全部缺同行三锚（207 条 FAIL）。正负锚有闭包账可取，消费者锚没有任何旧记录。

## 范围

`scripts/backfill-anchors.py`、`tests/test_backfill.py`、本域 `acceptance/` 下的消费者输入表，以及主仓七个域的 `tasks.md`。

## 执行顺序

06.1 等 02 与 04 入主干后开工；七域叶等 06.1 入主干后并行，先做 06.2 验证消费者锚的推导率，再铺开 06.3 至 06.8。七域叶写面互不相交，全部并行。
