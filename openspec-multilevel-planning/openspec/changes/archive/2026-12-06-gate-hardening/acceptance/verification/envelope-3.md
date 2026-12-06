# 审核包络 r3（末轮，冻结于派发前；承接 envelope-2，按实施后的最终态重述）

- changed: 实施后的最终态——01.1、02.1、02.2、03.1、03.2、03.3、04.1、05.1 至 05.3 全部落地；claims.tsv 全行取证（acceptance/mutations/C9–C18.patch、acceptance/red/C9–C18.log）；SKILL.md 两处口径（checkcov 扫描面、消费者锚跨根）与锚判定句；一级 design 的两次增补（02.2、03.3）与 D3 波次；06 域七域叶冻结（主仓应用面不属本轮）。
- invariants:
  - a 八条症状各有落点叶且落地：T1/T2→01.1、T3/T8→02.1、T4→06（技能侧 06.1 与七域证据表；应用面冻结）、T5→03.1、T6→04.1、T7→05.1 至 05.3
  - b 直译锚 h1 至 h8 全绿；每条修法被回滚时对应证据变红（claims 的 C9 至 C18 变异补丁为证）
  - c 依赖与实施无环：03.3 只补 runner.events 的文档串绑定；02.2 只补 judge_consumer 的跨根解析；W5 独占判决出口与规则表；各叶写面不交叉
  - d 技能侧全部叶行三锚成立（anchors.py domain 对 01 至 05 域全绿）；06 域七域应用叶冻结、不勾选
  - e 无削弱：规则号必填且消息尾回退已移除、降级精确相等、checkcov 扫全目录、leaf 台账行为零改动、claims 全行取证（含红日志与变异击杀）
  - f 执行引导一致：SKILL.md 与脚本行为一致（checkcov 扫描面、消费者锚跨根）；06 design/spec 的补锚输入表与未解决清单口径落地
  - g r10 三条观察项处置：D4 触碰集已含 backfill-anchors.py；两处替换字符伪影直读核销；05.1 与 06 消费者锚的调用点正文直读核销
- exclusions: 主仓 unsupported-engines 的锚状态与另一会话的裁定；06.2 至 06.8 的应用面；外部资料
- probe-budget: 每条不变量至多 3 个探针，命令总数至多 12 条
- stop: 七条不变量各有带 exit 的凭据或挂 blocker；frontier 空；observations 全部处置（disposed）方可收敛
