# skills

技能合集，另附配套的子代理定义。每个顶层目录是一个技能，或一个以子模块引用的外部项目。本仓库只维护自己的技能；第三方项目一律以子模块引用，不再 fork。

| 目录 | 说明 | 来源与许可 |
|---|---|---|
| `openspec-multilevel-planning/` | 多级变更的规划、执行与验收方法论，附单一计划真源编译器（`plan.json` → `LOGICAL_PLAN.html` 与物理四件套）、无状态单按钮步进喂食器（`osmp`）、`R01–R41` 四要素处方诊断与可执行验收门禁自测；入口是其中的 `SKILL.md`。 | 本仓库自有，MIT |
| `mattpocock-skills/` | 以 git 子模块引用的上游合集 Skills for Real Engineers，钉住其主分支的一个提交。 | 上游 `mattpocock/skills`，MIT；内容不进入本仓库的历史 |
| `x-api-skill/` | 以 git 子模块引用的单技能仓库。 | 上游 `jarrodwatts/x-api-skill`，上游未声明许可证；内容不进入本仓库的历史 |
| `cursor-plugins/` | 以 git 子模块引用的 Cursor 官方插件合集，技能为主。 | 上游 `cursor/plugins`，上游未声明许可证；内容不进入本仓库的历史 |
| `agents/` | 子代理定义，与技能配套使用。 | 本仓库自有，MIT |

## 用法

克隆时连同子模块一起取：

    git clone --recurse-submodules https://github.com/SpellingDragon/skills.git

更新对上游的引用：进入对应子模块目录取新提交后，在仓库根提交新的指针。

## 子代理

`agents/` 下是与技能配套的子代理定义，目前只有 `implement.md`：通用实现者，按调用方给定的目标、范围与完成判据自主做到可验证完成，并以五段战报回报。它的 `model` 字段钉的是作者环境里的自定义模型，换环境使用时改成你自己的模型。

本仓库自身的内容采用 MIT 许可，见 `LICENSE`。
