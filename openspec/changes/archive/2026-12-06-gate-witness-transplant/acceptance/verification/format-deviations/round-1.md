verifier: 獨立只讀驗證者（≠實施者）
scope: 契約源十份（頂層 proposal/design/tasks/specs/orchestration/spec.md、acceptance/claims.tsv；changes/01-gates 的 proposal/design/tasks/specs/gates/spec.md、acceptance/closure.tsv）；包絡 envelope-1.md；切片寫面 scripts/claims.py、scripts/validate.sh（全文與對 c371c66 的 diff）、scripts/runner.py、tests/test_symptom.py；為明探針所量而讀的 scripts/verify.py、scripts/closure.py；證據檔 acceptance/red/symptom-day1.log、acceptance/slice-s1.log、ORCHESTRATION.md、.openspec.yaml、changes/01-gates/acceptance/derived.tsv
inputs: 上述契約源、包絡、切片寫面、檢查器源與證據檔；基線 c371c66 的 scripts/claims.py（經 git show 取出，僅落 /tmp）
not-given: acceptance/verification/ 下其他文件（實際亦無）；round-*.md、acceptance/ledger.tsv、acceptance/notes.md（皆不存在）；六葉測試檔與 checkcov/exempt/constants/anchors/envelope 五模組（未落盤）；首日日誌與 slice-s1.log 的生成時刻（未入 git）；規劃者未落盤的意圖
commands:
- git log --oneline -3；status --short；diff --stat；ls-files → exit 0（HEAD=c371c66；M claims.py、M validate.sh、?? openspec/、?? runner.py、?? tests/；兩檔 +16/−45；變更目錄、runner.py、tests/ 皆未追蹤）
- git diff -- scripts/claims.py scripts/validate.sh → exit 0（claims.py 刪 parse_counts、run 與兩條舊判定，接入 run_claim，加聲明檢查；validate.sh 刪「claims反例(缺变异)」與舊正例自測，補一條 Python 正例，未補負例）
- validate.sh review 頂層變更 → exit 0（32 PASS、0 FAIL）
- validate.sh sub changes/01-gates → exit 0（14 PASS；三錨項為全文件字樣綠）
- validate.sh closure changes/01-gates → exit 1（「产品叶覆盖 5」；22 條 FAIL 全屬缺失類）
- CLAIMS_SRC=scripts validate.sh claims 頂層變更 s5 → exit 0（七條 pending→葉：01.3、01.3、01.1、01.2、01.4、01.5、01.6；登記覆蓋、無懸空 id）
- validate.sh verify 頂層變更 s5 → exit 0（僅「s5 阶段无报告亦可」，無 round-*.md，空轉）
- python3 -m unittest tests.test_symptom -v → exit 1（S1 ok；S2 FAIL；S3 FAIL；Ran 3，failures=2）
- validate.sh selftest → exit 0（56 PASS；claims 一節僅一條正例，無負例）
- /tmp 夾具跑 claims.py f：有變異、缺變異 → good exit 0（变异击杀 failed=1）；nomut exit 1（「缺变异记录」）
- grep 頂層 tasks.md 任務行 → exit 0（5 行：1 條 changes/ 引用、F1–F4；點分葉號行數 0；ORCHESTRATION.md 無任務行）
- python 解析域 tasks.md 六葉行 → exit 0（命令皆非空；正錨、負錨短名逐字在命令段並對應全限定名；三錨同行）
- 核各模組 def 與接口面 → exit 0（verify.py 有 main、runner.py 有 run_claim；餘四模組不存在；D2、域 proposal 行 7、closure.tsv 三處皆六項）
- /tmp 刪 closure 行跑 closure（首跑，zsh 無 PIPESTATUS 中斷） → exit 1（未取得讀數）
- 同上重跑 → 刪 01.2 行：closure exit 1 但無缺賬，仍「产品叶覆盖 5」；刪 01.1 行：exit 1，「产品叶缺账 01.1」
- python 並列 design [Cn] 與 claims.tsv → exit 0（集合相等，各 7；七行 MUST、pending、spec=s；七葉皆存在；兩個 spec 檔 3 與 6 場景，皆無 [Cn]）
- /tmp 基線 claims.py 配當前 test_symptom.py → exit 1（三條皆 FAIL，failures=3；S1 輸出含「点名用例在场」「变异击杀 (failed=1)」，與首日日誌逐字一致）
- 查 scripts/__pycache__ → exit 0（.gitignore:1 忽略；runner.cpython-312.pyc mtime 01:42:50，另有 11/23 至 12/5 舊 .pyc）
- /tmp 頂層 tasks.md 追加葉行跑 review → 含 changes/ 者 exit 0（「PASS orch:一级纯编排」）；不含者 exit 1（FAIL）
- /tmp 葉行三錨同行、分行跑 claims f → 同行 exit 1（「命令与叶验证命令不一致」，餘皆 PASS）；分行 exit 0（「命令与叶一致」）
- 收尾自查 status --short、diff --stat、ls /tmp/gwt-* → exit 0（與起始一致；本次夾具皆清；/tmp 另有非本次產生的 gwt-*.log 13 個，未讀未動）

逐條不變量：
- a：成立。依據為第 11 條逐行實證（五行皆 F 行或 changes/ 引用，葉號行 0）。review 的綠不足以證 a：第 19 條顯示「一級純編排」僅憑 F[0-9]|changes/ 字樣，含該字樣的葉行可混入。
- b：字面成立。依據為第 12 條（命令非空、正負錨逐字在命令段、三錨同行）。sub 的綠是字樣綠，不足以證。第 20 條顯示此形態與 claims.py 既有解析互斥，見 observations 第 1 條。
- c：字面成立。closure exit 1 全屬缺失類；第 13 條證 entry_file#entry_symbol 六項與 design D2、域 proposal 三處一致。verify.py#main、runner.py#run_claim 已宣告；餘四葉只能核「與接口面一致」，未能核宣告本身。第 15 條顯示 01.2 不在 closure 的產品葉集合，見 observations 第 3 條。
- d：成立。第 6 條七條 pending 皆指向域內既存葉；第 16 條 [Cn] 集合與 design 相等，C1、C2→01.3，C3→01.1，C4→01.2，C5→01.4，C6→01.5，C7→01.6，職責對應無誤。verify s5 的綠為空轉，不構成證據。
- e：成立。selftest exit 0；第 10 條缺變異負例仍被攔；第 2 條 diff 顯示三條舊判定皆有等價或更嚴替代（運行器正則→kind_of，用例名在場→事件流歸屬）。selftest 負例覆蓋縮減見 observations 第 2 條。
- f：成立。第 8 條當前 S1 ok、S2 與 S3 FAIL；首日日誌三條 FAIL；第 17 條以基線 claims.py 配當前測試檔重現三紅，S1 轉綠歸因於 claims.py，測試未被遷就。「首日」時序無版本史可證，以可重現性代證。
- 未核查：SKILL.md、apply-orchestration.md、review-checklist.md、references/ 的內容；leaf.py、after-write.sh、runtime-evidence.sh 源碼；cargo/vitest/pytest/go 四種運行器的事件適配（切片未做）；六葉將來測試檔內容；leaf done 與 leaf status 的實際行為；verify 對 envelope-1.md 的校驗（01.1 未實作）；排除項（歸檔變更、unsupported-engines）；/tmp 的 gwt-*.log。

audit-envelope: changed=規劃四件套與域四件套、賬目、scripts/runner.py、scripts/claims.py 的 runner 接入、scripts/validate.sh 自測樣例、tests/test_symptom.py;invariants=a 一級 tasks 只編排｜b 葉行驗證命令逐字點名正負錨且三錨同行｜c closure 賬行六葉齊全且 entry_symbol 為將宣告入口｜d claims 七條 pending 指向域內葉且與 C1–C7 一一對應｜e runner 接入後自測全綠且未削弱既有判定｜f 症狀測試首日三紅、當前 S1 綠而 S2 S3 紅；exclusions=歸檔變更；在飛變更 unsupported-engines；其他項目對這些腳本的用法；Lauren Tan 資料的準確性;probe-budget=每條不變量至多 3 探針、命令總數至多 25（實用每條 3，總 21）;stop=六條不變量各有帶 exit 的憑據；blocker 逐條掛不變量與最小反例；observations 逐條列明
frontier: 空
observations:
1. 葉行三錨同行與 claims.py「命令與葉一致」解析互斥。claims.py 取「驗證：」之後整段（含三錨註記）要求為 command 欄子串。第 20 條：同行 exit 1 報「命令与叶验证命令不一致」，分行 exit 0。該解析基線即有、切片未動，D4 六葉觸碰集皆不含它。後果：C1–C7 由 pending 轉 green 或 red 時 claims f 七條皆紅，F3 不可達，且無葉承載修復。
2. selftest 對 claims 的負例覆蓋被清空。第 2 條 diff 刪去「claims反例(缺变异)」，第 9 條清單無 claims 負例。判定本身仍在（第 10 條），但日後誤刪 mutation 檢查時 selftest 不會紅；checkcov 落地前此路徑無守護。
3. closure.py 的產品葉判定繫於葉行是否含反引號裸 .py 名。第 5 條「产品叶覆盖 5」，第 15 條刪 01.2 賬行不報缺賬而刪 01.1 報缺賬。01.2 行文獨缺反引號 .py。closure.py 不在本變更寫面，但此判定屬字樣判定，與本變更要淘汰的同類。
4. review 的「一級純編排」是字樣判定（第 19 條）。01.6 只取代 sub 的錨判定，不觸及 orch。
5. verify s5 對本變更空轉（第 7 條）：envelope-1.md 對現有 verify 不可見，01.1 落地前 verify 的綠不構成憑據。
6. claims 的 Cn 閉合只對 design.md，兩個 spec 檔皆無 Cn 標記（第 16 條）；claims.tsv 的 spec 欄七條皆填 s，claims.py 不消費此欄。D5 所稱 spec 場景到具名測試的映射無顯式機檢。
7. gates spec 部分分支未被葉行錨覆蓋：「豁免到期」三個拒絕條件，01.4 只點名過期負例；「契約常數唯一」兩個拒絕條件，01.5 只點名兩定義點負例。
8. 消費者錨是散文而非具名用例，runner 不解析，closure 的 e2e 引用檢查針對 entry_symbol。三錨中唯它仍屬作者舉證檔；01.6 葉行未說明其如何機檢。
9. W0 範圍兩處表述不一：design D3 稱僅 unittest，ORCHESTRATION.md 行 6 稱 cargo 與 go 事件適配須在 W0 先驗。切片未驗二者，runner.py 對非 unittest 一律判 problem；01.3 補齊前 claims 對這四種命令一律紅。
10. 推斷：closure 要求 e2e 測試函數體字面含 entry_symbol（closure.py 行 817 至 820）。01.1、01.2、01.5、01.6 的 entry_symbol 皆為 main，其 e2e 須直接呼叫；test_symptom.py 現有 subprocess 風格若沿用將報「e2e 未引用 entry_symbol」。規劃未明示此約束。
11. 執行許可命令會刷新倉內 scripts/__pycache__/runner.cpython-312.pyc 與 tests/__pycache__/，由 .gitignore 忽略，不入 git 狀態；未刪除。
12. 首日日誌與 slice-s1.log 未入 git，時序無版本史可證；內容真實性由第 17 條的重現支撐。
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=open
verdict: 部分
