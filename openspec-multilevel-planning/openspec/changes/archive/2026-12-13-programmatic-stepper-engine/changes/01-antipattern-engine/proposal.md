# Proposal: 01-antipattern-engine

## Why

M1: 见证分类、约束注释门与 R01-R41 诊断引擎：见证三分类、约束注释门、R01-R41 全覆盖注册表、四要素处方诊断与完成期生命周期

## What Changes

- `01.1`：实现承诺见证三分类与约束性注释门禁
- `01.2`：实现 R01-R41 全覆盖反模式注册表、四要素诊断富化与完成期生命周期

## 边界与依赖

- 依赖：无
- 被依赖方：04-stepper-feeder
- 接口面：witness.check_change / comments.check_change / antipattern.diagnose_lines / antipattern.report
- 禁止：禁止破坏存量 11 列 claims.tsv 或无报告存量 verify f 夹具，禁止反向导入 osmp
