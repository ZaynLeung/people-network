# 可视化契约（v1）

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
└── img/          # 从项目内复制的头像（若 avatar 为本地路径）
```

## 2. 模板占位符

`people_network/viz/index.html` 必须包含：

```html
<title>__TITLE__</title>
...
<script id="network-data" type="application/json">__DATA_JSON__</script>
```

- `__TITLE__`：HTML 转义后的标题文本。
- `__DATA_JSON__`：导出格式 JSON（见 data-model.md §6），必须把 `<` 转义为 `\u003c` 防止提前闭合 `</script>`。
- `app.js` 用 `JSON.parse(document.getElementById('network-data').textContent)` 读取，不依赖 fetch，因此 `file://` 可看。

## 3. 前端行为要求

- 力导向布局：`d3.forceSimulation` + link/charge/center/collide；可拖拽节点、滚轮缩放/平移（`d3.zoom`）、双击空白复位。
- 自动适配视口：力导向稳定后按节点包围盒把整图缩放到视口内居中（四周约 8% padding）；「重置视图」/双击空白 = 重新适配；窗口 resize 且用户未手动缩放/平移时自动重适配。
- 关系标签避让：标签优先沿连线滑动取位，并做二维冲突打分，避免压住节点/姓名/其他标签。
- 节点：圆形头像（D3 `<pattern>` + `<image>` 裁剪），无头像时显示姓名首字/末字圆形；节点下方显示姓名。
- 连线：有向箭头 + 关系文字标签（文字带白底 rect，反向时文字翻转避免倒置）。
- 高亮：hover 节点时，相邻节点与连线保持不透明，其余降到 ~0.12 透明度；移出恢复。
- 点击节点/连线：浮层展示详情（人物标签、关系证据、置信度）。
- 工具栏：搜索框（输入时高亮命中节点并淡化其余）、图例（category 颜色）、重置视图按钮。
- 响应式：SVG `viewBox` + 容器自适应；窗口 resize 重新居中。
- 空库：显示「数据库里还没有人物，先运行 ingest」提示，不报错。
- 不引入构建链（无 webpack/babel/npm），纯静态 HTML/CSS/JS + 本地 D3。

## 4. `CONFIG` 约定

`people_network/viz/app.js` 顶部导出一个可读的配置对象，方便 `people-network-viz` skill 按用户要求改样式：

```js
const CONFIG = {
  nodeRadius: 30,          // 节点半径
  labelFontSize: 11,       // 姓名/关系字号
  chargeStrength: -560,    // 斥力
  linkDistance: 200,       // 理想边长
  collidePadding: 24,      // 碰撞间距
  alphaDecay: 0.0228,
  highlightOpacity: 0.12,  // 非邻居淡化透明度
  showTooltip: true,
  showLegend: true,
  showSearch: true,
  palette: { /* category -> '#hex' */ }
};
```

> 键集合是契约；具体数值允许调参（以上为当前实现值，`people_network/viz/app.js` 为唯一事实来源）。

## 5. 本地查看

- 直接打开 `web/people-network/index.html`（`file://`，数据已内联）。
- 或 `.venv\Scripts\python.exe -m people_network serve --port 8765`，访问 `http://127.0.0.1:8765/`。
- `render`/`serve` 的 JSON 输出里带 `file_url`，可直接交给用户点击。

## 6. 语法/产物校验

- `node --check people_network/viz/app.js`（D3 作为运行时全局，语法检查不执行代码）。
- 渲染后检查：`web/people-network/index.html` 存在且含内联数据；`web/people-network/data.json` 可被 `json.load`；节点/连线数与 `stats` 一致。
- 用 `python -m http.server` 之外的本地服务时，确保只监听 `127.0.0.1`。
