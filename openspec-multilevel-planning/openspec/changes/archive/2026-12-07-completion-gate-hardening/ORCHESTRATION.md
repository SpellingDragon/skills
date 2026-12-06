# ORCHESTRATION: completion-gate-hardening

## 一、结论

沿用 gate-hardening 的机制与门禁，修用户 2026-12-06 实测复核指出的五条差距：叶完成门复用运行器、工具链前缀放宽、多模块声明遍历、包络内容哈希、正例回放集。四条全做，种子缺陷实验与第三方变异留待再议。

## 二、编排四问

- 谁在生产调用？`leaf done/guard` 是全部叶的唯一完成路径；`runner.run_claim` 是 claims 与本轮叶门的判定核心；`verify f` 是收尾机判。
- 失败后磁盘/内存/重试分别是什么？均为只读判定与文本记账：失败即非零退出、不改叶行、不带凭据；重跑判据不变（确定性）。
- 重开与后续写是否一致？叶台账沿用 tree 哈希与复跑；新规则入 rules.tsv，负例击杀维持 checkcov 全绿。
- 用户原话与探针是否一一对应？五条症状各有一条探针读数（proposal 表）与一条落点叶（design D1）。

## 三、明细

见 design.md（D1 症状、D2 域表、D3 波次、D4 合并规则、D5 三级验收）与 tasks.md（mermaid 与清单行）。

## 四、台账

- S1 澄清（2026-12-06）：用户复核报告给出五条症状与修复顺序；四问取「四条全做（不含种子/第三方）、叶行显式标注两门同认、单变更多域、严格按技能」。
- S2 一级：本变更立案；[C19] 至 [C23] 续主规格编号。
- S5 round-1（2026-12-06，独立语义审查，不放行）：六条 frontier 全部成立并即修——①[C17] 的「前置 PATH 拒绝照旧」被本变更翻转未点名 → 02 spec 增 C17 修改场景、proposal Capabilities 补列；②claims 未登记被 spec 引用的 C3/C9/C12/C15/C17 → 五行补登（pending 绑定叶），claims s5 复绿；③run_all 把空事件折算为 problem 与「leaf:空转」相抵 → 02 design 改为 problem 仅表不可核、空事件照实返回，02 spec 批量场景去标签；④P1 直译锚读归档一级 tasks（无 unittest 命令）无转绿路径 → 扩扫域 tasks 并刷新首日红档（仍六红）；⑤D4 导入清单与 grep 不符（leaf.py 实导入 verdict）+ tests/test_completion.py 依赖共享 REPORT → D4 按实证修正、03 design 增「不得改共享 REPORT 常量」约束；⑥「验证（非测试）」标记可把测试类命令洗成自由通道 → 01 立「分类冲突」自封（design/spec/叶行/负例名）。包络 r2 已冻结并派复审。
- S5 round-2（2026-12-06，不放行）：五闭一开——C17/claims/run_all/P1 路径/D4 与 REPORT 约束/分类冲突均闭环；残余 04 design 仍指归档一级 tasks（P1 已改扫域 tasks，design 未同步），另两条措辞观察（proposal 未列 C3、03 的 C3 场景丢「缺一判红」）。Ω 即修三处。
- S5 round-3（2026-12-06，放行）：六条不变量有据、frontier 空、verify s5 exit 0（45 PASS）。S5 收口：⚙review ✓、独立审查三轮（1 不放行→2 五闭一开→3 放行）、必答一问→「不会」（直译锚修复前不存在；首日六红档在案）、四域 closure 判红属实施后 F3 收口（已在派发与轮次中如实记录）。
- S6 开波：按导入闭包串行——02.1（runner 兼容）先行；其落地后依次 01.1 → 03.1 → 04.1。W1 的「01.1 ∥ 02.1」按 tasks.md 头部口径为汇报分组，实际派发以依赖为准。
- 02.1 收单（2026-12-06）：Ω 复核三条叶锚 10 次全绿、test_hardening+test_runner 全绿、R1/R2/P1 转绿、全量红仅剩 L1/L2/V1；经 leaf done 勾选入台账。Ω 即修（D4 单写面）：test_hardening h5 由旧契约断言（整条拒绝、passed/failed=(0,0)）改为新契约（命令照跑、身份绑原始 PATH、假运行器未执行且伪造事件不采信、真实结果 (1,0)），断言强度不降反升；02 域行已勾。
- 01.1 收单（2026-12-06）：Ω 复核叶行五条用例 10 次全绿、checkcov 123 条全击杀、L1/L2 转绿（V1 留待 03）、全量红仅剩 V1；经 leaf done 勾选入台账，01 域行已勾。Ω 即修两处写面外夹具（断言一字未动）：test_registry_flow 的 leaf 失败夹具与 validate.sh 的 selftest_leaf 四行改标「验证（非测试）：」——两者在旧语义下以「无运行器段」充当测试类，新口径下按分类归属显式化。
- 03.1 收单（2026-12-06）：Ω 复核两条用例 10 次全绿、checkcov 124 条全击杀、V1 转绿（六条直译锚全绿）、claims s5 exit 0；经 leaf done 勾选，03 域行已勾。Ω 即修五处写面外：test_hardening 报告模板、test_symptom 报告夹具、validate.sh 的 selftest verify 双夹具各补 `sha256=` 绑定（哈希取代理实算值），round-3 的 envelope 指针补哈希（envelope-3 内容未动，实算一致），apply-orchestration 的派发令格式行改为「指向包络文件并带 sha256=<hex> 内容绑定」；selftest 与 verify s5 复绿。
- 04.1 收单（2026-12-06）：Ω 复核四用例 10 次全绿（全量 254 OK、selftest 全绿、六条直译锚全绿）；经 leaf done 勾选，04 域行已勾。四叶齐（01.1/02.1/03.1/04.1），进入 F 波段。
- F 波段开工（2026-12-06）：F1 待跑（基线 HEAD 为上一提交 8bd49ac，写面限 openspec/scripts/tests 与 SKILL/apply 文档）；F2 已绿（selftest exit 0、全量 254 OK）；F3 的 claims f 取证已派（十条承诺各配变异与红日志，来源=变异应用后的捕获）；F4 归档须用户明示。
- F3 round-4（2026-12-06/07，不放行）：claims f exit 0（62 PASS、十条变异击杀）与 F1/F2 均绿；三处 closure 真红——01.1 的 e2e 用例体不提 cmd_done、03.1 不提 judge_latest、04.1 的 entry_file 指了测试文件。Ω 即修：01.1 entry_symbol=command_of（e2e 换直调该符号的解析用例）、03.1 entry_symbol=main（e2e 经 verify.main）、04.1 entry→scripts/runner.py#run_claim（e2e 用例体直调），D4 补 leaf.py→runner；四域 closure 复绿。
- F 收口（2026-12-07）：round-5 放行——verify s5 exit 0（70 PASS）、verify f exit 0（73 PASS，包络哈希相符 75cab2d1、frontier 空、verdict 放行、收敛满足）；selftest 59/0、全量 254 OK、checkcov 124、claims f 62 PASS、四域 sub/anchors/closure 全绿。F1、F2、F3 已勾；F4 归档待用户明示。
- F4 归档（2026-12-07）：用户经 /openspec-archive-change 明示授权。同步面——主 gates spec 修改 [C3]/[C12]/[C15]/[C17] 四场景、追加 [C19]（3 场景）/[C21]/[C22]/[C23] 与批量接口场景；主 orchestration 三场景按本变更替换。run-id = 2026-12-07-completion-gate-hardening。
