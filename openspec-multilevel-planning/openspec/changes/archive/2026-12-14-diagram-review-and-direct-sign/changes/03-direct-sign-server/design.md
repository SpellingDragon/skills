# Design: 03-direct-sign-server

与 02.1 写面完全不相交，在 W2 并发执行；create_review_http_server(change_dir, repo_root=None, host='127.0.0.1', port=0, once=False) 返回 (ThreadingHTTPServer, token, url)：GET / 在 HTTP 响应内存注入 window.__OSMP_LIVE_REVIEW__（绝不改写磁盘 HTML），GET /api/status 返回锁状态 JSON，POST /api/sign 校验令牌失配返回 HTTP 403（含 [osmp:审阅会话令牌非法]）、approved_units 未全覆盖 derive_review_units 返回 HTTP 400（含 [osmp:审阅焦点未确认] 与 R42）、全通过调用 cmd_sign 返回 HTTP 200 {ok:true, status:'SIGNED'}。

- `03.1` 触碰集：`scripts/osmp.py`, `scripts/antipattern.py`, `scripts/rules.tsv`, `references/anti-patterns/registry.tsv`, `tests/test_osmp_stepper.py`, `tests/test_antipattern.py`
