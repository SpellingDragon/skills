# Design: 01-plan-ir

与 02.1、02.2、03.1 共享 tests/test_osmp_direct.py 基础夹具及 v1->v2 锁格式切流边界，在 W1 由 osmp 按 touches 连通分量自动合并为单张原子引擎升级工单，彻底消除半升级态自举死锁。

- `01.1` 触碰集：`scripts/plan_ir.py`, `scripts/rules.tsv`, `tests/test_plan_ir.py`, `tests/test_osmp_direct.py`
