---
name: people-network-viz
description: 修改人际网可视化源码 people_network/viz/（CONFIG v2、组织方框节点、实体类型过滤、组织详情、symmetric 合作不画箭头、配色、布局、标签、搜索、图例、交互），并 render/serve 本地预览、用 node --check 与 HTTP 冒烟验证。用户说"图太挤/颜色不好看/加个搜索/组织显示成方框/隐藏某类节点/怎么本地看关系图"时使用。
whenToUse: 用于改 people_network/viz/ 前端代码与本地预览（人物+组织混合图，兼容旧纯人物图）。数据抽取用 people-network-extract，入库与查询用 people-network-db，多步骤编排用 people-network-lead。
---

# 人际网可视化改造与本地预览（v2）

源码在 `people_network/viz/`，产物在 `web/<主题>/`（gitignore，默认 `web/people-network/`）。契约以 `support/docs/contracts/viz.md` 为准；不引入任何构建链。v2 在旧纯人物图上增加组织节点、类型过滤与对称连线。

## 边界（先确认再动手）

- 只改 `people_network/viz/index.html`、`people_network/viz/style.css`、`people_network/viz/app.js`；`people_network/viz/vendor/d3.v7.min.js` 只读，不换版本。
- 不改 `people_network/` 下 Python 文件（`render`/`serve` 属 Python 侧）、不加 npm/webpack/babel、不引 CDN 或 ES module（`file://` 必须能看）。
- 需要改 Python 渲染逻辑时停下来报告用户/Lead，由对应作用域处理。

## 步骤

1. **定位改动点**：先读 `people_network/viz/app.js` 顶部 `CONFIG`（v2 含 `orgNodeWidth`/`orgNodeHeight`/`orgCornerRadius`/`showOrgShapes`/`showTypeFilter`/`clusterByOrg`，键名以实际代码为准）；能靠 CONFIG 解决就只改 CONFIG。需要知道「哪个文件/函数管什么」时读 `references/code-map.md`；常见改法直接照 `references/customization-recipes.md`。
2. **改代码**：一次只改一类（配色 / 布局 / 节点分型 / 标签 / 交互）。组织节点用圆角矩形 + logo 或首字 + 类型徽标；`type=organization` 与人物圆节点视觉上必须明显区分；`symmetric=true`（如「合作」）不画箭头。保持纯 ES + 全局 `d3`；改完记录改动点与 CONFIG 前后值。
3. **语法检查**：在项目根执行 `node --check people_network\viz\app.js`（改到别的 .js 也一并检查）。若 `node` 不在 PATH，先加入 PATH 再重试，不要写死本机绝对路径。完成信号：无输出、退出码 0。
4. **渲染预览**：项目根（本 skill 目录的 `../../..`）执行 `.venv\Scripts\python.exe -m people_network render --db web-databases/people_network.db --out-dir web/people-network --title "人际网"`，把输出 JSON 的 `file_url` 给用户（或 `start web\people-network\index.html`）。需要 HTTP 时 `.venv\Scripts\python.exe -m people_network serve --db web-databases/people_network.db --out-dir web/people-network --port 8765`，只监听 `127.0.0.1`。
5. **验证产物**：`web\people-network\index.html` 含 `id="network-data"` 的内联 JSON；`web\people-network\data.json` 能被 `json.load`；render 输出的 `nodes`/`links` 与 `stats` 一致；`nodes` 含 `type=organization`、`links` 含 `symmetric` 字段；空库时显示空库提示而不报错。
6. **兼容旧图**：再用旧纯人物数据渲染一次（如 `--db web-databases/arknights.db --out-dir artifacts/tmp/viz-legacy`），确认无组织节点时布局、搜索、图例、高亮都正常。
7. **HTTP 冒烟**（用了 serve 时）：另开终端或后台跑 serve，`Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8765/` 状态码 200 且页面含 `network-data`；`/data.json` 返回 200 且是合法 JSON。验证完停掉 serve，不要留后台进程。
8. **汇报**：改动文件清单 + 关键 CONFIG 前后值 + `node --check` 结果 + 渲染/HTTP 验证摘要 + 预览 URL/`file_url`。

## 失败处理

- 组织节点没出现或画成圆形：检查导出数据 `nodes[].type`/`org_type` 是否存在（缺失是数据侧问题，报告 Lead）；再查节点渲染分支是否按 `type` 分派。
- 对称关系仍画箭头：确认 `links[].symmetric` 为 `true`，且箭头 marker 按 `symmetric` 条件添加。
- 类型过滤后图空白：过滤逻辑同时作用于节点与连线两端；补「全部」复位入口。
- 旧纯人物图回归（布局/图例异常）：确认无 `type` 字段时按 `person` 兜底，不要强依赖 `org_type`。
- `node --check` 语法错：按行号修；常见是模板字符串里的反引号、正则转义。不要用"浏览器里能跑"跳过。
- `No module named people_network`：不在项目根；`cd` 回项目根重试。
- 页面空白：看浏览器控制台；确认 `network-data` 的 JSON 合法（`<` 必须转成 `\u003c`）；确认没有引入 fetch/module。
- `file://` 下不显示：只允许内联数据与相对路径资源；`d3` 必须是 `vendor/` 本地文件。
- serve 端口占用：换 `--port 8766`；不要 kill 未知进程。
- 改动与契约冲突（如引入构建链、改 vendor）：回退，以 `support/docs/contracts/viz.md` 为准。

## 验证

- `node --check people_network\viz\app.js` → 退出码 0。
- `.venv\Scripts\python.exe -m people_network render ...` → 退出码 0、`ok=true`，`nodes`/`links` 与 `stats` 一致。
- 打开 `file_url`：人物圆节点、组织方框节点、搜索（人物+组织）、图例（category + 类型开关）、hover 高亮、拖拽、缩放、双击复位都能操作；组织详情显示 `org_type`/成员数/子组织；合作连线无箭头。
- 旧纯人物图（如 `web-databases/arknights.db`）渲染正常，无组织时不报错。
- `git status` 只出现 `people_network/viz/` 下预期文件，无新增依赖/构建产物。

## 最小示例

用户："组织也太多了，先把公司隐藏掉。" → 只改 `CONFIG`/类型过滤逻辑（配方见 `references/customization-recipes.md`），保留全部类型可复位 → `node --check` → `render` → 把 `file_url` 给用户确认。
