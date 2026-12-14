# Design: 02-compile-and-view

按 [C37] 接口契约与 01.1、03.1 在 W1 共享 tests/test_osmp_direct.py 原子合单推进，确保 v2 IR、编译器与 HTML 锁状态视图同步切流。

- `02.1` 触碰集：`scripts/plan_compile.py`, `tests/test_plan_compile.py`, `tests/test_osmp_direct.py`
- `02.2` 触碰集：`scripts/logical_view.py`, `tests/test_logical_view.py`, `tests/test_osmp_direct.py`
