# ORCHESTRATION: wave-guidance

## 一、结论

按用户裁决新增 wave 工具：接到子代理回报后算就绪集与理论并发度、给出并发派发建议，并接入 `leaf done/status` 与文档调度闭环；仅引导、不过门；依赖数据用叶行 `⇥` 与 D2 依赖列的严格语法，单一真相。

## 二、编排四问

- 谁在生产调用？Ω 在每次回收后跑 `validate.sh wave`；`leaf done/status` 自动附提示；M' 循环按建议并发派发。
- 失败后磁盘/内存/重试？只读计算与文本指引：依赖不可解析具名报错，不静默当无前置；重跑确定性。
- 重开与后续写一致？wave 只读叶行与 D2，不写任何文件；提示为 warn 级，从不改变叶完成判定。
- 用户原话与探针一一对应？N1–N3 三症状各一条探针与落点叶（design D1）。

## 三、明细

见 design.md（D1–D5）与 tasks.md。

## 四、台账

- S1 澄清（2026-12-07）：四问取「报告+接入点仅引导、叶行 ⇥ + D2 严格语法、单变更多域、W1–W4 即验收面」。
- S2 一级：本变更立案；[C24]–[C26] 续主 gates 编号（现至 [C23]）。
- S5 round-1（2026-12-07，放行）：五条不变量有据、frontier 空、verify s5 exit 0（22 PASS，包络哈希 e531790e）；七条观察已处置，其中「wave↔leaf 模块互引需延迟导入」「02 的两条口径（done 失败路径、解析失败 WARN）暂缺具名锚」随派发传递。S6 开波：01.1 → 02.1 → 03.1 按导入闭包串行。
- 01.1 收单（2026-12-07）：Ω 复核三条叶锚 10 次全绿、checkcov 128 条全击杀、W1/W2 转绿、真实变更 wave 输出正确（01 就绪、02/03 按 D2 依赖被挡）；经 leaf done 勾选，01 域行已勾。Ω 认可两处偏离：W4 属 wave 零噪声（01 范围，已转绿）；叶行散文中的 ⇥ 不误判为前置（末段单 token 才声明，专项用例钉住）。
- 02.1 收单（2026-12-07）：Ω 复核叶锚三条 10 次全绿、W1–W4 四条直译锚全绿、全量 272 OK、selftest 全绿；经 leaf done 勾选，02 域行已勾。实现要点：wave 延迟导入、提示只写 stdout、WARN 不改退出码与凭据；另补两条观察负例（失败路径无提示、依赖不可解析仅 WARN 且仍成功）。
- 03.1 收单（2026-12-07）：Ω 复核两条接线用例 10 次全绿、W1–W4 全绿、全量 274 OK、selftest 59/0；经 leaf done 勾选，03 域行已勾。三叶齐，进入 F 波段。
- F3 round-2（2026-12-07，不放行）：claims f（22 PASS、三条变异击杀）与 F1/F2 绿；三域 closure 真红——01/02 的 e2e 用例体未直调入口符号、03 文档叶入口不在 closure 白名单。Ω 即修（集成）：补两个直调入口用例（wave.main / leaf.cmd_done，复用既有夹具），三域入口改 main/cmd_done、03 作机械入口引用（文档实质仍由 C26 接线测试钉住）；closure 复绿。
- F 收口（2026-12-07）：round-3 放行——verify s5 exit 0（46 PASS）、verify f exit 0（49 PASS，包络哈希相符 991613e7、frontier 空、verdict 放行、收敛满足）；selftest 59/0、全量 276 OK、checkcov 128、claims f 22 PASS。F1、F2、F3 已勾；F4 归档待用户明示。
- F4 归档（2026-12-07）：用户经 /openspec-archive-change 明示授权（同令 commit and merge main）。同步面——主 gates 追加 [C24]×3/[C25]×2/[C26] 六场景；主 orchestration 三场景按本变更替换。run-id = 2026-12-07-wave-guidance。
