# Design: 01-antipattern-engine

01.1 与 01.2 写面完全正交，W1 并行实施。

- `01.1` 触碰集：`scripts/witness.py`, `scripts/comments.py`, `scripts/claims.py`, `tests/test_witness.py`, `tests/test_constraint_comments.py`
- `01.2` 触碰集：`scripts/antipattern.py`, `references/anti-patterns/registry.tsv`, `scripts/verify.py`, `tests/test_antipattern.py`
