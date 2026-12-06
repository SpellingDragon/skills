verifier: 独立只读验证者（≠实施者）
scope: g 豁免：过期、期限超过 30 天、签发人即作者均判红；claims 的 pending 行凭有效豁免放行
inputs: scripts/exempt.py 56-72、100-135、170 至末；scripts/claims.py 82-97；tests/test_exempt.py 80 至末；tests/test_wiring.py 88 至末；/tmp 夹具探针读数
not-given: acceptance/verification/envelope-7.md 内容（禁读）；exempt.py 73-99 与 136-169 行；test_wiring.py 的 build_pending 夹具构造；test_exempt.py 第 80 行前的助手定义；变更目录 openspec/changes/gate-witness-transplant 内容
commands:
- python3 -m unittest tests.test_exempt tests.test_wiring -v（取末 5 行）→ exit 0（Ran 12 tests，OK，1.761s）
- python3 内联 stdin 脚本（cd 技能仓，/tmp 建仓，复用 tests.test_exempt 夹具助手）→ exit 0（HORIZON 得 30；到期日 -1 天 exit 1、valid 假；0 天与 30 天 exit 0、valid 真；31 天 exit 1、valid 假；有效 7 天 exit 0、valid 真；签发人为作者名或作者邮箱均 exit 1、valid 假并印“即作者”；作者不可核对印“签发人无法核对”；空签发人 find 得 None，判格式不合 exit 1）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 签发人比对用 in 作用于（作者名，邮箱）元组，测试仅覆盖作者名，邮箱路径由本次探针补验；到期日等于今天（days 为 0）不判红，测试未显式覆盖该边界；claims.py 调 valid 未传 today，按墙钟当日判定；check 入口内 survey 的逐行遍历（exempt.py 136-169 行）与 test_wiring 夹具构造未读，仅由端到端读数间接佐证
convergence: envelope-covered=g;prior-root-causes=未给；frontier=空；observations=4
verdict: 放行
g：exempt.py 126-134 行三项比较对象核实——到期日减 today 得 days，小于 0 判过期、大于 HORIZON（实测 30）判超期、by 命中 git blame 该行的作者名或邮箱判即作者，作者不可核对亦判红；claims.py 89 行调的是 exempt.valid 且 rule 为 claims-pending；三组判红用例与两条 wiring 用例的退出码与关键字断言均成立，探针独立复现一致；未核查：exempt.py 73-99 与 136-169 行、test_wiring 夹具构造、变更目录本身。
