# 审核包络 r7（处置复核，冻结于派发前）

承接 envelope-6 的九条不变量并逐条追记处置，本轮新增 j。处置波及的受验面在 round-8、round-10、round-12、round-13 之后仍有改动（01-gates 的叶行与规格、豁免回归、checkcov 判定范围的表述、技能用法串），故 a、b、c、d、e、g、h、i、j 均在 round-11、round-14、round-15 重取证；f 的核心面由 round-10 核过，其点名区间外的实现在 round-15 补核。凭据行审后逐条追加于本文件末尾。

- changed: `scripts/runner.py` 的点名匹配（matches 与 hits 的说明）；`tests/test_runner.py` 新增两条、`tests/test_wiring.py` 新增两条、`tests/test_exempt.py` 新增两条；`acceptance/red/` 下 `symptom-day1.log` 的追加段、`wiring-mutation.log`、`runner-name-matching.log`；`acceptance/verification/` 下 round-8 至 round-15；`changes/01-gates/specs/gates/spec.md` 新增场景并写准未登记判定的范围；`changes/01-gates/tasks.md` 的 01.3 行扩入两条新用例；`acceptance/claims.tsv` 由七行增至八行并同步 C1、C2 的命令；新增 `acceptance/mutations/C8.diff`；`acceptance/ledger.tsv` 追加 01.3 的凭据行；一级 `design.md` 的约束清单（[C4] 与 [C5] 写准，新增 [C8]）；`changes/01-gates/design.md` 的 01.2 口径；`SKILL.md` 的 checkcov 用法串
- invariants:
  - a 三条症状测试全绿，且现行文本在基线脚本上三条全红（S3 的首日红凭据对应旧夹具，现行文本的红另取证）
  - b 八条 [Cn] 在收尾阶段过 claims 门：非空转、用例在测试文件中声明、变异击杀（登记表由七条增至八条；点名匹配收窄后重取证）
  - c closure 对 01-gates 返回 0；逐叶锚六叶全绿
  - d claims 的叶行一致性为逐字相等，四个分支各有回归钉住：相等放行、前加内容判红、后加内容判红、叶行无验证命令判红
  - e runner 的用例结果只取运行器进程的事件；PATH=<目录>:$PATH 形式的赋值可用；完整点分路径可点名（点名匹配收窄后重取证）
  - f verify 的解析与字段顺序无关；末轮须有包络指针且每条不变量有凭据；缺 observations 判红；本变更既有的六份轮次报告（round-2 至 round-7）过 s5 结构
  - g 豁免：过期、期限超过 30 天、签发人即作者均判红（签发人写作者姓名或邮箱皆然），到期日当天仍有效；claims 的 pending 行凭有效豁免放行
  - h checkcov：登记的规则被降级时对应负例变红；登记表所列模块里有带规则号的判决而未登记判红；规格、设计与用法串对该范围的表述与实现一致
  - i 文档随代码：`SKILL.md` 与 `apply-orchestration.md` 不再要求内联包络字段，三锚由逐叶锚判定；一级 design 的约束清单与规格场景、登记表的 [Cn] 一一对应
  - j 点名匹配只认完整点分路径或末段用例名：点名与模块名同名时同模块的其他用例不计入，点名类名不计入
- exclusions: 同 envelope-6；类名与“类.用例”形态不再可作点名，属有意收紧，不验；checkcov 对未登记判决的判定范围限于登记表所列模块，未入表模块不在范围，属既有设计边界而非本轮修复，方案外事项（既有模块接入登记）照旧立案；round-10 至 round-14 入档后全目录 verify 读数处于中间态，末轮闭合前不作为判据
- probe-budget: 每条不变量至多 2 个探针，每名审者命令至多 6 条
- stop: 十条不变量各有带 exit 的凭据；frontier 空；上轮观察逐条有处置

以下六条凭据由编排者转录自各轮报告，读数为独立审者所取，编排者未改其数值。

- a：round-11 独立复核——tests.test_symptom 与 tests.test_wiring 共 9 条 exit 0；现行 tests/test_symptom.py（sha1 8292058fab3a01f8d44eb18402819b6a552322e7）在基线 c371c66 脚本树上三条全 FAIL，traceback 指第 38、61、74 行；凭据段在 acceptance/red/symptom-day1.log 第 110 至 185 行
- b：round-14 独立取证——claims 收尾门 exit 0，PASS 52、FAIL 0、变异击杀 8，C8 六项全 PASS 且击杀 failed=1；scripts 哈希前后同为 960489e052514886a62c8d305d178ccefe5bcbde，无 .orig 与 .rej
- c：round-14 独立取证——anchors 逐叶 exit 0，六叶 PASS；closure 对 01-gates exit 0，PASS 3、FAIL 0
- d：round-11 独立复核——claims.py 第 111 至 116 行四个分支齐备；前缀比较与空命令沿用登记命令两种退化在 /tmp 复制树上各只杀新增那条，均 exit 1、failures=1
- e：round-14 独立取证——tests.test_runner 12 条 exit 0；run_chain 逐进程捕获、只留运行器进程的输出；PATH 前缀与完整点分路径探针均 passed=1 failed=0
- j：round-14 独立取证——matches 第 459 行只认完整路径或末段；C8.diff 打到 /tmp 复制树后两条新回归 FAIL、其余三条 ok；撞名夹具下 passed 与 failed 均 0

以下四条凭据由编排者转录自 round-15 与 round-16，读数为独立审者所取。

- f：round-15 与 round-16 独立取证——凭据提取以编号为键，包络判定对每条不变量查包络与报告两边凭据（verify.py 第 68 至 76、110 至 130 行）；第 243 行取编号最大的轮次为末轮，预建夹具 two（完整报告编号较大）exit 0 共 33 条 PASS，two-rev（完整报告编号较小）exit 1 且 FAIL 落在 r2 缺 envelope、observations、convergence；缺某条凭据的夹具 exit 1，报告补凭据行后 exit 0
- g：round-16 独立取证——tests.test_exempt 8 条 exit 0；exempt.py 第 127 行到期日当天 days 为 0 不判过期，第 133 行签发人按作者集合比对，姓名与邮箱同一路径；两条新用例分别以作者邮箱签发、到期日取当天
- h：round-16 独立取证——checkcov.py 第 142 行只扫登记表行中出现过的模块；SKILL.md 第 84 行、规格场景、一级 design 第 40 行、域 design 第 10 行四处均为登记表所列模块，与实现一致；五个文件里旧字样零匹配
- i：round-16 独立取证——[C1] 至 [C8] 在规格场景、约束清单、登记表 id 三方一一对应，拒绝条件无缺项；两份技能文档里内联包络与三锚字样的旧字样零匹配，相关段落的通读核对见 round-8
