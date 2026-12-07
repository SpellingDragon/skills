# R26 index 污染（R15 变体）

- 挂点：apply §一（闭包准入）与 §八
- 关联：R15（变体）

## 危害

仓内自证工具（注释棘轮类零容忍门）会执行 `git add -A -N`（intent-to-add）把代理临时件声明进 index——事后卫生门报 tracked-path-missing，且污染后续提交面。

## 正例

代理过程件只落仓库外；波后编排者必跑 `git reset` 清 index 并核对 status 形态（应只剩 `??`/`M`，不出现 `A`）；已进 index 则 `git reset -- <path>` 后再删文件。

## 原教训（留档，只增不改）

- **R26 index 污染（R15 变体）**：仓内自证工具（注释棘轮类零容忍门）会执行 `git add -A -N`（intent-to-add）把代理临时件声明进 index——事后卫生门报 tracked-path-missing，且污染后续提交面。→ 代理过程件只落仓库外；波后编排者必跑 `git reset` 清 index 并核对 status 形态（应只剩 `??`/`M`，不出现 `A`）；已进 index 则 `git reset -- <path>` 后再删文件。
