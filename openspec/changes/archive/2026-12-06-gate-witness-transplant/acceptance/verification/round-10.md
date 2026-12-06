verifier: 独立只读验证者（≠实施者）
scope: f verify 的切块解析、末轮包络指针与凭据、observations 判红；round-2 至 round-7 过 s5 结构（scripts/verify.py 38-66、133-217；tests/test_verify.py 77-150）
inputs: 点名行区间源码；/tmp/gwt-f 镜像与四个探针夹具；/tmp/gwt-f.log；变更目录文件名清单
not-given: 包络文件内容；round-8、round-9、round-11 报告；verify.py 点名区间外（FIELD 与 BASE、LATEST、LEGACY 定义，judge_envelope、evidence、envelope.parse、末轮选取逻辑）
commands:
- python3 -m unittest tests.test_verify -v → exit 0（Ran 6 tests，OK）
- 镜像 s5 校验（round-2 至 round-7 六份加 envelope-1 至 5，共 11 文件）→ exit 0（PASS 81，FAIL 0）
- /tmp 探针四夹具跑 s5 → exit 依次 0、1、1、1（round-7 字段倒序 PASS 81 FAIL 0 同镜像；删 observations 报缺字段；删 envelope 报缺字段；observations 含尖括号报占位符）
envelope: acceptance/verification/envelope-7.md
frontier: 空
observations: 题称七份，round-2 至 round-7 实为六份且全部入镜像，目录另有 round-8、round-9、round-11 未验；镜像内末轮是 round-7，真实末轮 round-11 的包络指针、凭据与 observations 未验；observations 占位符只查首值行，块内后续行含尖括号不查；convergence 在 s5 取首值行、在 f 阶段只取同行，值写在次行时两阶段结论不一；同名键重复时后者块内行并入首键块
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
f：证据——键行之后的行归该块，与字段顺序无关（倒序探针与单测 ignores_field_order 皆 exit 0）；末轮缺 envelope 判红；凭据以包络解析结果与报告 evidence 并传，包络缺凭据红、报告补凭据行转绿（单测三条）；observations 缺失或含尖括号判红（探针两条与单测）。未核查——judge_envelope 与 evidence 实现、FIELD 及键集定义、末轮选取逻辑均在点名区间外，仅凭单测行为取证；包络文件内容与 round-8 及以后报告未读；四值口径取自单测夹具，SETTLED 定义未读。
