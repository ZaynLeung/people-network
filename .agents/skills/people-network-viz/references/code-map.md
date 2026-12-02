# viz 代码地图（v2）

配合 `people-network-viz` 的 SKILL.md 使用。契约见 `support/docs/contracts/viz.md`；本文件帮你在 `people_network/viz/` 里"改哪里"。

> `people_network/viz/app.js` 由实现方持续演进（v1 纯人物 → v2 组织+人物）。下面的职责划分来自契约；动手前先用 grep 确认实际符号名，找不到时按"定位提示"搜同类写法，不要凭文件名猜。

## 1. 文件职责

| 文件 | 职责 | 可改 |
| --- | --- | --- |
| `people_network/viz/index.html` | 模板骨架；含 `__TITLE__` 与 `<script id="network-data" type="application/json">__DATA_JSON__</script>` 两个占位符；引 style.css / app.js / vendor/d3；v2 工具栏含类型过滤控件 | 改结构、加工具栏 DOM |
| `people_network/viz/style.css` | 页面布局、SVG 元素样式、工具栏/浮层/图例外观、组织方框与类型徽标样式 | 改视觉样式 |
| `people_network/viz/app.js` | 顶部 `CONFIG`；数据读取与规整；力导向仿真；人物/组织节点渲染；连线与箭头；缩放拖拽与自动适配；高亮；详情；搜索；图例与类型过滤；空库提示 | 改行为与参数 |
| `people_network/viz/vendor/d3.v7.min.js` | 本地 vendored D3 v7 | 只读，不升级不改 |

`web/<主题>/` 全是 `render` 产物（默认 `web/people-network/`）：`index.html`（数据已内联）、`data.json`、`style.css`、`app.js`、`vendor/`、`img/`。**改 `web/<主题>/` 下的文件会被下次 render 覆盖**，一律改 `people_network/viz/`。

## 2. 数据流（v2）

```text
SQLite → people_network/export.py::build_chart_data → {"nodes":[...],"links":[...]}
       → people_network/render.py::render_site 读 people_network/viz/ 模板，替换占位符
       → web/<主题>/index.html（内联 JSON）+ data.json
       → people_network/viz/app.js 用 JSON.parse(document.getElementById('network-data').textContent) 渲染
```

- 导出格式见 `support/docs/contracts/data-model.md` §9：
  - `nodes[]` 必填 `id/role_id/type/name/avatar/group`；`type` ∈ `person`/`organization`；组织节点额外必填 `org_type`；可选 `tags/gender/aliases/notes`。
  - `links[]` 必填 `source/target`（**nodes 数组下标**）/`relation/category/color/source_type/target_type`；`symmetric` 由 category 推导（`合作` → true），供前端不画箭头。
- `avatar` 本地路径由 render 复制到 `web/<主题>/img/` 并重写为 `img/<basename>`；http(s) 原样保留。
- 因为数据内联，`file://` 直接打开也能看；不要改成 fetch 或 ES module。
- 旧纯人物数据没有 `type`/`org_type`/`symmetric` 字段：前端必须按 `person` 与 `false` 兜底，保证旧图不回归。

## 3. CONFIG 键（契约 v2，实际以 app.js 为准）

| 键 | 契约默认 | 作用 |
| --- | --- | --- |
| `nodeRadius` | 30 | 人物节点半径（头像圆/首字圆） |
| `labelFontSize` | 11 | 姓名与关系标签字号 |
| `chargeStrength` | -560 | 斥力，越负越散 |
| `linkDistance` | 200 | 理想边长 |
| `collidePadding` | 24 | 碰撞间距 |
| `alphaDecay` | 0.0228 | 仿真冷却速度 |
| `highlightOpacity` | 0.12 | 非邻居淡化透明度 |
| `showTooltip` | true | 是否显示详情浮层 |
| `showLegend` | true | 是否显示图例 |
| `showSearch` | true | 是否显示搜索框 |
| `palette` | category→'#hex' | 图例与连线配色（v2 含 包含/成员/领导/资助） |
| `orgNodeWidth` | 120 | 组织节点宽 |
| `orgNodeHeight` | 56 | 组织节点高 |
| `orgCornerRadius` | 12 | 组织节点圆角 |
| `showOrgShapes` | true | 是否启用组织方框形状 |
| `showTypeFilter` | true | 是否显示实体类型过滤 |
| `clusterByOrg` | false | 同组织成员向组织靠拢（可选增强） |

定位命令：`Select-String -Path people_network\viz\app.js -Pattern "const CONFIG"`（POSIX：`grep -n "const CONFIG" people_network/viz/app.js`）。契约键集合固定，额外内部常量不要塞进 CONFIG。

## 4. 功能 → 定位提示

| 要改的功能 | 大致位置 | 定位提示 |
| --- | --- | --- |
| 力导向参数 | 仿真 setup | 搜 `forceSimulation` / `forceLink` / `forceManyBody` / `forceCollide` |
| 人物节点与头像 | 节点渲染 | 搜 `pattern`、`image`、`circle`、`nodeRadius` |
| 组织方框节点 | 节点渲染 | 搜 `rect`、`orgNodeWidth`、`orgCornerRadius`、`org_type` |
| 类型徽标 / 组织首字 | 组织节点组 | 搜 `org_type`、`badge`、`orgNodeHeight` |
| 姓名/组织名标签 | 节点标签 | 搜 `text`、`labelFontSize`、`dy` |
| 有向箭头 | marker 定义 | 搜 `marker`、`marker-end`、`arrowSize` |
| 对称连线（无箭头） | marker 赋值 | 搜 `symmetric`、`marker-end` |
| 关系文字标签 | 连线标签 | 搜 `linkLabel`、`relation`、白底 `rect` |
| hover 高亮 | 事件绑定 | 搜 `mouseover`、`mouseout`、`highlightOpacity`、`opacity` |
| 节点/连线详情 | 详情浮层 | 搜 `tooltip`、`showTooltip`、`renderNodeDetail`、`renderLinkDetail`、`confidence`、`evidence` |
| 组织详情 | 详情浮层 | 搜 `org_type`、成员数、子组织、`member_count` |
| 拖拽 / 缩放 / 复位 | 交互 | 搜 `drag`、`zoom`、`dblclick`、`viewBox` |
| 自动适配视口 | 渲染收尾 | 搜 `FIT_PADDING`、`fit`、`zoom.transform`、`getBBox` |
| 搜索框 | 工具栏 | 模板已有 `#search-wrap` / `#search` / `#search-count`；逻辑搜 `showSearch`、`input`、别名 `aliases`、`type` |
| 类型过滤 | 工具栏/图例 | 搜 `showTypeFilter`、`person`、`organization`、`filter` |
| 图例 | 工具栏 | 模板已有 `#legend`；逻辑搜 `showLegend`、`palette`、`legend` |
| 空库提示 | 初始化 | 模板已有 `#empty`（默认 `hidden`）；搜 `nodes.length`、`empty` |
| 详情面板 | 右侧浮层 | 模板已有 `#detail` / `#detail-body` / `#detail-close`；搜 `detail` |
| 重置按钮 | 工具栏 | 模板已有 `#reset`；搜 `reset`、`zoom.transform` |
| 标题 / 页面骨架 | index.html | 搜 `__TITLE__`、`__DATA_JSON__` |

## 5. 布局与交互约定

- SVG 用 `viewBox` + 容器自适应；力导向稳定后按节点包围盒缩放到视口（约 8% padding）；「重置视图」/双击空白 = 重新适配；resize 且未手动缩放时自动重适配。
- 工具栏（搜索、类型过滤、图例、重置按钮）一般绝对定位在左上/右上，改样式在 `style.css`；新增控件要同时处理 DOM、显隐与「全部」复位。
- 组织节点是圆角矩形，视觉上必须与人物圆节点明显区分（形状 + 徽标 + 颜色均可）；不要只改颜色区分。
- 类型过滤作用于节点与连线两端：隐藏组织时，跨类型连线也不能悬空。

## 6. 改之前/之后

- 改前：`git diff --stat people_network/viz/` 记下基线；需要回滚时 `git checkout -- people_network/viz/<file>`（只回退 viz 文件）。
- 改后：`node --check people_network\viz\app.js` → `render --db web-databases/people_network.db --out-dir web/people-network` → 检查 `web/people-network/index.html` 的 `network-data` 与 `data.json` → 打开 `file_url` 目测；再用旧纯人物库渲染一次做兼容回归。
- 若实现方仍在改 `people_network/viz/app.js`：先读最新内容再改，避免基于旧版本覆盖别人的改动（文件被更新时重新读）。
