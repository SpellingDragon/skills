verifier: 独立只读验证者（≠规划者）
scope: 只核不变量 a（症状原话→修法→落点叶的溯源链），不核 b 至 f；全程只读，未改任何文件。
inputs: /tmp/gh-evidence-abc.md 第 1、2 节；proposal.md 症状段（第 7 至 16 行）；design.md D1 表（第 9 至 16 行）；六个域 tasks.md 的叶行；acceptance/verification/envelope-1.md。
not-given: 03.1、04.1 原文全文（仅证据表前 70 字）；design.md 全文与 ORCHESTRATION.md；各域 design 口径；主仓 unsupported-engines 的 69 个叶行实物；acceptance/red/hardening-day1.log。
commands:
- ls 两条仓库路径、gate-hardening 目录，并 wc -l 证据表 → 读到（两条路径均存在；六个域目录；证据表 104 行）
- Read /tmp/gh-evidence-abc.md → 读到（104 行；第 1 节八行症状落点表，第 2 节十五条叶任务摘录）
- Grep proposal.md 的标题行 → 读到（6 个标题，无独立“症状”标题；症状段在 Why 节内，起于第 7 行）
- Read changes/05-verdict-registry/tasks.md → 读到（3 条叶行：05.1、05.2、05.3）
- Read changes/06-backfill-anchors/tasks.md → 读到（8 条叶行：06.1 至 06.8）
- Read proposal.md 全文 → 读到（46 行；T1 至 T8 在第 9 至 16 行，第 18 行为必答一问）
- Grep proposal.md 的 T1 至 T8 → 读到（八个编号在第 9 至 16 行各出现一次，第 18 行复述）
- Grep design.md 的 D1 表行与 01.2、02.2 → 读到（第 9 至 16 行共八行；01.2 仅见于第 10 行，02.2 仅见于第 16 行）
- Grep 六个域 tasks.md 的叶行计数 → 读到（01=1、02=1、03=1、04=1、05=3、06=8，合计 15）
- Read acceptance/verification/envelope-1.md → 读到（14 行；不变量 a 至 f；探针预算每条至多 2 个、命令至多 8 条）
- Grep 01、02 两域 tasks.md 的修法关键词 → 读到（01.1 含“标题行结束字段块”“包络指针按变更目录”；02.1 含“带 changes/ 引用的行不算叶形行”“须存在测试运行器段”“空转判红”）
envelope: acceptance/verification/envelope-1.md
frontier: 非空
a 第二分句（八条症状各有落点叶）→ design.md 第 10 行 T2 落点列写 01.2，第 16 行 T8 落点列写 02.2；六个域 tasks.md 中 01、02 各只有 1 条叶行，现存叶号只有 01.1、02.1；01.1 原文含 T2 修法，02.1 原文含 T8 修法 → 最小反例：按 D1 表落点列取 T2 的叶 01.2，六个域无此叶号；登记链在表内断于不存在的叶号，只靠表外的“同文件必合单并为一叶”说明才接上，而证据表第 1 节把该表原样搬来且未在表内标注。
a 第一分句（子句级）→ 05.1 原文含“降级判定改为精确相等”；proposal 第 15 行的 T7 原话与 D1 表 T7 行的修法都没有“降级”一词 → 最小反例：若该子句不来自任何症状原话，则 05.1 带一条追不到症状的修法；本轮未读 05 的 design 口径，来源待确认。
a 第三分句（没有追不到症状的任务）→ 03.1、04.1 的原文未读，只有证据表前 70 字摘录 → 最小反例：若这两叶 70 字之后另有修法文字，本轮核不到。
observations: 证据表第 1 节八行与 design.md 第 9 至 16 行逐字一致，第 2 节十五条与叶行计数吻合，证据表这两节无失真；05 三叶与 06 八叶共十一条原文同证据表逐字一致；05.1、05.2、05.3 都追到 T7，06.1 至 06.8 都追到 T4，七个域叶与 T4 的“7 个域”数目吻合；叶级没有孤儿叶，01.1、02.1 各承载两条症状；T4、T7 的落点记为域号 06、05，经叶清单展开后可达；T1 至 T8 八条修法与八条症状原话一一对应。
convergence: envelope-covered=yes;prior-root-causes=open;frontier=open;observations=disposed
verdict: 部分
a：凭据——design.md 第 10、16 行的落点列（01.2、02.2）对六个域 tasks.md 的叶行计数（01=1、02=1）是第二分句的字面反例，本轮新发现且未处置；T2、T8 的修法实际写在 01.1、02.1 原文里（关键词已核），实质映射完整，故为部分而非不放行；把 D1 表两处落点对齐为 01.1、02.1 或在表内标注合叶，并确认 05.1“降级判定改为精确相等”的来源后可转放行。
