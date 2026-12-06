verifier: 独立只读验证者（≠规划者）
scope: 仅核 gate-hardening 的不变量 c（并行叶写面两两不相交、该等的依赖都等了、同文件簇串行），不核其余不变量；全程只读未改文件。
inputs: 证据表第 3 节（34 至 57 行）；design.md 的 D2、D3、D4（24 至 54 行）；六域 proposal.md 的“依赖”行各一条。
not-given: 05.1 的叶级写面（D4 只给 05 的域级触碰集）；W1 内 test_verify、test_freshness、test_backfill 的 import 关系；04.1 落地后 leaf done 对早先勾选凭据行的处理；envelope-1.md 未在读取范围内。
commands:
- ls /tmp/gh-evidence-abc.md 并 grep 其标题 → 读到（第 3 节位于 34 至 57 行）
- grep design.md 的二三级标题 → 读到（D2 在 24 行、D3 在 35 行、D4 在 47 行、D5 在 55 行）
- grep -n '^- 依赖' 六域 proposal.md → exit 0（6 行，01 至 06 各一）
- Read /tmp/gh-evidence-abc.md 第 34 至 57 行 → 读到（24 行）
- Read design.md 第 24 至 54 行 → 读到（31 行）
envelope: acceptance/verification/envelope-1.md
frontier: 非空
- 并行叶写面两两不相交 → D4 的 05 触碰集是域级并集，其中含 anchors.py，而 W2 把 02.1 与 05.1 并排，05.1 的叶级写面未给出 → 若 05.1 为统一出口改 anchors.py 内的出口调用点，则与 02.1 同改 anchors.py 并行。
- 该等的依赖都等了 → D4 对 02 等 03 采用“测试导入即传递闭包相交”口径，却未对 W1 内四叶的测试导入关系作同口径声明 → 若 test_verify 或 test_freshness 导入 runner，则 03.1 编辑期间 01.1 或 04.1 的测试导入失败，与 02 的情形同构却未等。
- 该等的依赖都等了 → W1 四叶并行期间各叶行完成都要经 04.1 正在修改的 leaf.py 写台账，D4 未列为依赖 → 若 04.1 落地后的树哈希校验判早先勾选的凭据行过期，则 01.1、03.1、06.1 须在 04.1 之后复跑。
observations: 摘录与 D2、D3、D4 逐字相符，唯 D4 触碰集在摘录第 52 行被截断，05 的后半与 06 的触碰集在摘录中缺失；依赖边全部由后波指向前波，无环；六域依赖行与 D2 一致；D3 对 05.1 与七域叶多等了 06.1，比 D2 与各 proposal 多列一项，属多等不违规。
convergence: envelope-covered=no;prior-root-causes=closed;frontier=open;observations=disposed
verdict: 部分
c：依赖有向图 02→03、05.1→01/03/04（波次表另含 06.1）、05.2→02 与 05.1、05.3→05.2、06.2 至 06.8→02 与 06.1，全部由后波指向前波，无环；05 三叶同文件簇按 05.2 后 05.3 串行；六域 proposal 依赖行与 D2 一致；未放行部分为 W2 的 05.1 与 02.1 不相交性缺叶级写面证据。
