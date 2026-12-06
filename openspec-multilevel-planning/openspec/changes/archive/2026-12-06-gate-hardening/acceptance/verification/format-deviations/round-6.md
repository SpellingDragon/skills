verifier: 独立只读验证者（≠规划者）
scope: 不变量 f——域 06-backfill-anchors 跨仓写面的边界、白名单与回退方式，及其是否触碰主仓其余文件
inputs: /tmp/gh-evidence-f.md；06 域 proposal.md 边界与依赖节；06 域 design.md 口径节；ORCHESTRATION.md 二、编排四问
not-given: 主仓在飞变更的 tasks.md 原文、七域目录名清单、anchors.py 与 sub 的实现、acceptance/verification/envelope-1.md 正文
commands:
- /tmp/gh-evidence-f.md → 读到，三节引文与两份原文及编排授权、释放两行逐字一致
- 06 域 proposal.md 与 design.md → 读到，禁用 git checkout 并存原文副本回退，主仓侧跑 sub 记读数
- ORCHESTRATION.md 编排四问 → 读到，七域叶白名单只含主仓该域 tasks.md 与本域消费者输入表
- git -C 主仓 status --short -- openspec/changes/unsupported-engines → exit 0（零行输出）
envelope: acceptance/verification/envelope-1.md
frontier: 空
observations: 实测零行与两处“在途未提交改动”断言不符，或路径不含改动，禁令仍属更稳做法故不阻；tasks.before.md 备份落在本域 acceptance 而未列入白名单文，属本仓库写面不违 f；sub 命令名在读得文本内未定义
convergence: envelope-covered=yes;prior-root-causes=closed;frontier=empty;observations=disposed
verdict: 放行
f：白名单在授权行精确到两类文件且与 proposal 范围节一致；回退用写前存副本替代 git checkout 且明文禁用；主仓侧验证由编排者收单时在该域跑 sub；七域叶各写一域 tasks.md 与本域输入表，写面互不相交
