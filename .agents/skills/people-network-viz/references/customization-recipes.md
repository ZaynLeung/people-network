# 常见改造配方（v2：人物 + 组织）

配合 `people-network-viz` 的 SKILL.md 使用。先确认 `people_network/viz/app.js` 顶部的键名存在；键名以实际代码为准，契约见 `support/docs/contracts/viz.md` §4。每条配方改完都要 `node --check people_network\viz\app.js` + `render` + 打开 `file_url` 目测；涉及组织分型的再用旧纯人物库回归一次。

## 1. 调整松紧（图太挤 / 太空）

```js
// CONFIG 中
chargeStrength: -700,   // 更负 = 斥力更大 = 更散；-400 更紧凑
linkDistance: 230,      // 边长
collidePadding: 30,     // 防重叠（组织方框更大，通常要加大）
```

组织节点比人物节点大，`collidePadding` 建议 ≥ 人物时代 +6；一次只动 1–2 个值，重新 render 对比。

## 2. 换配色（v2 新增类别）

```js
palette: {
  亲属: '#e07a5f', 朋友: '#6a994e', 同事: '#4a7fb5', 师生: '#9b5de5',
  恋人: '#d64f8a', 敌对: '#c0392b', 合作: '#2a9d8f', 其他: '#8d99ae',
  包含: '#e9c46a', 成员: '#0b7285', 领导: '#f4a261', 资助: '#5c6b73'
}
```

- 只改 `palette` 就同时影响连线颜色与图例；不要在两处硬编码颜色。
- v2 新增 4 个 category 必须补齐，否则未知类别回落「其他」色，图例会缺项。
- 导出层（Python）也有 category→hex 映射；只改前端时 `web/people-network/data.json` 里的 `color` 仍来自后端，若连线颜色不变，检查 app.js 是否优先用了 `link.color`。改导出配色属 Python 侧，报告 Lead。

## 3. 组织方框大小 / 圆角 / 形状

```js
orgNodeWidth: 140,
orgNodeHeight: 64,
orgCornerRadius: 16,
showOrgShapes: true,     // false 时组织退回圆形（不推荐，会削弱分型）
```

- 改宽高后检查组织名与类型徽标是否溢出：名称长时截断（前 N 字 + `…`）或换行，徽标固定在角落。
- `showOrgShapes:false` 只用于排查渲染问题，不要当默认配置交付。

## 4. 类型过滤

- 契约键：`showTypeFilter:true` 控制是否显示过滤控件；过滤逻辑按 `nodes[].type`（缺省 `person`）执行。
- 常见需求"先只看人物 / 只看组织 / 只看某类组织"：过滤控件至少提供 `全部 / 人物 / 组织`，组织可再按 `org_type` 细分。
- 过滤时同步隐藏两端被藏的连线，避免悬空线；始终保留「全部」复位入口。
- 旧纯人物数据没有 `type` 字段，过滤应把无 type 的节点当 `person`。

## 5. 对称关系不画箭头

- 数据侧 `links[].symmetric` 由后端按 category 推导（`合作` → true）。
- 前端在画箭头处按条件设置：`if (d.symmetric) 不设置 marker-end`，不要只靠隐藏 marker 定义。
- 反向文字翻转逻辑要保留：对称关系仍显示文字标签，但不显示方向箭头。

## 6. 组织详情内容

点击组织时显示：`org_type`（中文类型名 + 徽标）、tags、notes、成员数、子组织（`包含` 关系中的子节点）。

```js
// 示意：实际变量名以 app.js 为准
const html = `<b>${d.name}</b><br>类型：${ORG_TYPE_LABELS[d.org_type] || d.org_type}`;
```

- 插入用户文本前做转义（至少替换 `& < >`），避免 HTML 注入。
- 成员数/子组织若数据里没有，可从前端图数据现算（`relations` 中 category 为成员/包含的相邻节点），不要新增后端字段。

## 7. 旧纯人物图兼容

- 无 `type` 字段 → 按 `person`；无 `org_type` → 不渲染组织徽标；无 `symmetric` → 按 `false` 画箭头。
- 回归检查：用三体库（`web-databases/people_network.db`）渲染到 `artifacts/tmp/viz-legacy`，确认布局、搜索、图例、高亮、详情都正常。
- 不要在 app.js 里假设 `organizations` 一定存在。

## 8. 按组织聚类（可选增强）

```js
clusterByOrg: true,
```

- 真实现：给同组织成员在仿真里加弱的向心/吸引（如对组织节点加 link 力或自定义 force），不要破坏基本力导向。
- 关闭时必须完全回到默认布局；该键默认 `false`。

## 9. 加深搜索（v2）

- 节点数据已含 `aliases`（导出格式 §9），搜索匹配：`name` + `aliases` + `tags` + 组织 `org_type`。
- 命中时高亮并淡化其余；同时支持按 `type` 过滤后再搜索（组合条件）。
- 搜索框占位文案应更新为「搜索姓名 / 别名 / 组织」。

## 10. 反模式

- 改 `people_network/viz/vendor/d3.v7.min.js` 或升级 D3：破坏离线与稳定性。
- 引入 npm/webpack/babel/CDN/ES module：违反"无构建链、`file://` 可看"契约。
- 改 `web/<主题>/` 下的产物：下次 render 会被覆盖。
- 在 app.js 里硬编码数据或把组织当人物圆节点处理：破坏分型与图例。
- 用 `innerHTML` 直接拼接未转义的用户文本：XSS 风险。
