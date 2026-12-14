# Proposal: 03-direct-sign-server

## Why

M3: 127.0.0.1 一次性令牌微服务端一键直签与绝对路径步进提示：在 scripts/osmp.py 新增 osmp review <change-dir> 回环微服务端（GET / 内存注入令牌、GET /api/status、POST /api/sign 校验令牌与 100% 图表单元确认后调用 cmd_sign 落锁），更新 cmd_step 输出绑定真实绝对路径的 osmp review 与掩码签字命令，并完成 osmp:审阅会话令牌非法 在 antipattern/registry.tsv/rules.tsv 的闭合登记

## What Changes

- `03.1`：升级 scripts/osmp.py 新增 osmp review 回环一键直签微服务端与绝对路径步进指引，完成令牌规则登记与单测闭合

## 边界与依赖

- 依赖：01-review-units-ir#01.1
- 被依赖方：04-docs-and-bootstrap
- 接口面：osmp.cmd_review_server(change_dir, repo_root=None, host='127.0.0.1', port=0, open_browser=True, once=False) / osmp.create_review_http_server(change_dir, repo_root=None, host='127.0.0.1', port=0, once=False) -> (server, token, url)
- 禁止：禁止监听非 127.0.0.1/localhost 外部网卡，禁止在 osmp step 终端输出中泄露 --ack 明文（✗R42），禁止创建 state.json 或在磁盘 HTML 残留会话令牌，禁止漏登记任何 verdict fail 规则号
