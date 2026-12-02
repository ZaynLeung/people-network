# 可视化契约（v2）

## 1. 源码与产物

源码（提交到仓库，`people-network-viz` skill 的修改对象）：

```text
people_network/viz/
├── index.html          # 模板，含 __TITLE__ 与 __DATA_JSON__ 两个占位符
├── style.css
├── app.js              # D3 v7 力导向图，顶部 CONFIG 为可调参数
└── vendor/d3.v7.min.js # 已 vendored，离线可用
```

构建产物（`render` 生成，`web/<主题>/` 已被 .gitignore 忽略；默认图为 `web/people-network/`）：

```text
web/<主题>/
├── index.html    # 数据已内联，file:// 可直接打开
├── data.json     # 同一份数据，便于调试/被其他页面复用
├── style.css
├── app.js
├── vendor/d3.v7.min.js
└── img/          # 从项目内复制的头像/logo（若 avatar 为本地路径）
```

## 2. 模板占位符

`people_network/viz/index.html` 必须包含：

```html
<title>__TITLE__</title>
...
<script id="network-data" type="application/json">__DATA_JSON__</script>
```

- `__TITLE__`：HTML 转义后的标题文本。
- `__DATA_JSON__`：导出格式 JSON（见 data-model.md §9），必须把 `<` 转义为 `\u003c` 防止提前闭合 `</script>`。
- `app.js` 用 `JSON.parse(document.getElementById('network-data').textContent)` 读取，不依赖 fetch，因此 `file://` 可看。

## 3. 前端行为要求（v2）

- 力导向布局：`d3.forceSimulation` + link/charge/center/collide；可拖拽节点、滚轮缩放/平移（`d3.zoom`）、双击空白复位。
- 自动适配视口：力导向稳定后按节点包围盒把整图缩放到视口内居中（约 8% padding）；「重置视图」/双击空白 = 重新适配；resize 且未手动缩放时自动重适配。
- **节点分型**：
  - `type=person`：圆形头像（`<pattern>` + `<image>` 裁剪），无头像用姓名首字，节点下方显示姓名。
  - `type=organization`：圆角矩形/方框，显示 logo（`avatar`）或组织首字 + 名称 + 组织类型徽标；视觉上必须与人物明显区分。
- **连线**：有向箭头 + 关系文字标签（白底 rect，反向文字翻转）；`symmetric=true`（如 `合作`）不画箭头。
- **高亮**：hover 节点时，相邻节点与连线保持不透明，其余降到 ~0.12；移出恢复。
- **详情浮层**：点击人物显示性别/别名/标签/备注/所属组织；点击组织显示 `org_type`/标签/备注/成员数/子组织；点击连线显示 relation/category/置信度/证据。
- **工具栏**：搜索框（人物+组织）、图例（category 颜色 + 实体类型开关）、重置视图按钮。
- **层级/聚类（本期可选增强）**：`clusterByOrg` 开启时，同一组织成员向组织节点靠拢；不影响基本布局。
- 响应式：SVG `viewBox` + 容器自适应；空库显示「数据库里还没有人物或组织，先运行 ingest」。
- 不引入构建链（无 webpack/babel/npm），纯静态 HTML/CSS/JS + 本地 D3。

## 4. `CONFIG` 约定（v2）

`people_network/viz/app.js` 顶部导出一个可读的配置对象：

```js
const CONFIG = {
  // v1 键（保留）
  nodeRadius: 30,
  labelFontSize: 11,
  chargeStrength: -560,
  linkDistance: 200,
  collidePadding: 24,
  alphaDecay: 0.0228,
  highlightOpacity: 0.12,
  showTooltip: true,
  showLegend: true,
  showSearch: true,
  palette: { /* category -> '#hex' */ },
  // v2 新增键
  orgNodeWidth: 160,        // 组织节点宽
  orgNodeHeight: 60,       // 组织节点高
  orgCornerRadius: 14,     // 组织节点圆角
  showOrgShapes: true,      // 是否启用组织方框形状
  showTypeFilter: true,     // 是否显示实体类型过滤
  clusterByOrg: false       // 同组织成员向组织靠拢（可选增强）
};
```

> 契约键 = v1 的 11 个 + v2 新增 6 个；另有 5 个内部扩展键（`nodePalette`/`nodeFallbackColor`/`linkColor`/`arrowSize`/`labelLineHeight`）不属于契约、可随实现调整。具体数值允许调参；键名与数值以 `people_network/viz/app.js` 为唯一事实来源。

## 5. 本地查看

- 直接打开 `web/people-network/index.html`（`file://`，数据已内联）。
- 或 `.venv\Scripts\python.exe -m people_network serve --port 8765`，访问 `http://127.0.0.1:8765/`。
- `render`/`serve` 的 JSON 输出里带 `file_url`，可直接交给用户点击。

## 6. 语法/产物校验

- `node --check people_network/viz/app.js`（D3 作为运行时全局，语法检查不执行代码）。
- 渲染后检查：`web/people-network/index.html` 存在且含内联数据；`web/people-network/data.json` 可被 `json.load`；节点/连线数与 `stats` 一致；含 `type=organization` 节点。
- 用 `python -m http.server` 之外的本地服务时，确保只监听 `127.0.0.1`。
