# skills

技能合集。每个顶层目录是一个技能，或一个以子模块引用的外部合集。

| 目录 | 说明 | 来源与许可 |
|---|---|---|
| `openspec-multilevel-planning/` | 多级变更的规划、执行与验收方法论，附可执行的验收检查器与自测；入口是其中的 `SKILL.md`。 | 本仓库自有，MIT |
| `mattpocock-skills/` | 以 git 子模块引用的上游合集 Skills for Real Engineers，钉住其主分支的一个提交。 | 上游 `mattpocock/skills`，MIT；内容不进入本仓库的历史 |

## 用法

克隆时连同子模块一起取：

    git clone --recurse-submodules https://github.com/SpellingDragon/skills.git

更新对上游的引用：进入 `mattpocock-skills/` 取新提交后，在仓库根提交新的指针。

本仓库自身的内容采用 MIT 许可，见 `LICENSE`。
