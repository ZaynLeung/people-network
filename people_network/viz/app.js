/* 人际网 · D3 v7 力导向可视化
 *
 * 数据来源：内联 <script id="network-data" type="application/json">，
 * 因此 file:// 直接打开也能看，不依赖 fetch。
 *
 * 结构：
 *   1. CONFIG    —— 可调参数（people-network-viz skill 的修改入口）
 *   2. 数据读取与规整
 *   3. D3 渲染（力导向 / 头像 / 标签 / 箭头 / 交互）
 *   4. 详情浮层 / 搜索 / 图例 / 重置 / 响应式
 */

/* global d3 */

const CONFIG = {
  nodeRadius: 30,          // 节点半径
  labelFontSize: 11,       // 姓名/关系字号
  chargeStrength: -560,    // 斥力
  linkDistance: 200,       // 理想边长
  collidePadding: 24,      // 碰撞间距
  alphaDecay: 0.0228,
  highlightOpacity: 0.12,  // 非邻居淡化透明度
  showTooltip: true,       // 点击节点/连线显示详情浮层
  showLegend: true,        // 显示关系类别图例
  showSearch: true,        // 显示搜索框
  palette: {               // category -> '#hex'（与 data-model.md §5 一致）
    亲属: '#e07a5f',
    朋友: '#6a994e',
    同事: '#4a7fb5',
    师生: '#9b5de5',
    恋人: '#d64f8a',
    敌对: '#c0392b',
    合作: '#2a9d8f',
    其他: '#8d99ae'
  },
  nodePalette: ['#4a7fb5', '#e07a5f', '#6a994e', '#9b5de5', '#2a9d8f', '#d64f8a', '#c0392b', '#8d99ae'],
  nodeFallbackColor: '#8d99ae',
  linkColor: '#98a2ad',
  arrowSize: 10,
  labelLineHeight: 15
};

/* 非 CONFIG 的内部常量（CONFIG 键集合保持不变，verifier 按契约逐键校验） */
const FIT_PADDING = 0.08;        // 自动适配时视口四周留白比例
const FIT_PAD_NODES = 30;        // 包围盒外扩（节点半径 + 姓名/关系标签所需余量）
const MIN_FIT_SCALE = 0.25;      // 与 zoom.scaleExtent 下限一致
const MAX_FIT_SCALE = 1.8;       // 小图不要被放得过大
const SETTLE_TICKS = 320;        // 首屏同步预跑力导向的迭代次数
/* 标签避让候选：优先沿连线滑动（歧义小），再小幅法向偏移（量：行高倍数） */
const LABEL_ALONG_FRACTIONS = [0, 0.18, -0.18, 0.34, -0.34, 0.46, -0.46];
const LABEL_PERP_STEPS = [0, 0.8, -0.8, 1.6, -1.6, 2.4, -2.4, 3.2, -3.2];

(function () {
  'use strict';

  /* ------------------------------------------------------------------ */
  /* 通用小工具                                                          */
  /* ------------------------------------------------------------------ */

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function firstChar(name) {
    const chars = Array.from(String(name || '').trim());
    return chars.length ? chars[0] : '?';
  }

  function debounce(fn, wait) {
    let timer = null;
    return function () {
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () { timer = null; fn(); }, wait);
    };
  }

  function nodeIndex(value) {
    return (value && typeof value === 'object') ? value.idx : Number(value);
  }

  function hasAvatar(d) {
    return Boolean(d.avatar) && !d.avatarBroken;
  }

  /* ------------------------------------------------------------------ */
  /* 数据读取与规整                                                      */
  /* ------------------------------------------------------------------ */

  function readNetworkData() {
    // 契约（support/docs/contracts/viz.md §2）：JSON.parse(document.getElementById('network-data').textContent)
    const holder = document.getElementById('network-data');
    if (!holder) return { raw: null, nodes: [], links: [], placeholder: false };
    const rawText = (holder.textContent || '').trim();
    if (!rawText) return { raw: null, nodes: [], links: [], placeholder: false };
    if (rawText.indexOf('__DATA_JSON__') !== -1) {
      return { raw: null, nodes: [], links: [], placeholder: true };
    }
    try {
      return { raw: JSON.parse(rawText), nodes: [], links: [], placeholder: false };
    } catch (err) {
      console.error('[people-network] network-data JSON 解析失败：', err);
      return { raw: null, nodes: [], links: [], placeholder: false };
    }
  }

  function asString(value) {
    return typeof value === 'string' ? value : (value == null ? '' : String(value));
  }

  function prepareData(raw) {
    const sourceNodes = raw && Array.isArray(raw.nodes) ? raw.nodes : [];
    const sourceLinks = raw && Array.isArray(raw.links) ? raw.links : [];

    const nodes = [];
    const indexMap = new Map();
    sourceNodes.forEach(function (item, i) {
      if (!item || typeof item !== 'object') return;
      const name = asString(item.name).trim();
      if (!name) return;
      const node = {
        id: item.id != null ? item.id : i,
        role_id: item.role_id != null ? item.role_id : (item.id != null ? item.id : i),
        name: name,
        avatar: asString(item.avatar).trim(),
        group: item.group != null ? item.group : 0,
        tags: Array.isArray(item.tags) ? item.tags.filter(function (t) { return t != null && String(t).trim(); }).map(String) : [],
        gender: asString(item.gender),
        notes: asString(item.notes),
        aliases: Array.isArray(item.aliases)
          ? item.aliases.map(String).filter(function (alias) { return alias && alias !== name; })
          : [],
        idx: nodes.length,
        avatarBroken: false
      };
      indexMap.set(i, node.idx);
      nodes.push(node);
    });

    const links = [];
    const seen = new Set();
    sourceLinks.forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      const si = indexMap.get(Number(item.source));
      const ti = indexMap.get(Number(item.target));
      if (si === undefined || ti === undefined) return;
      const relation = asString(item.relation).trim() || '关系';
      const key = si + '|' + ti + '|' + relation;
      if (seen.has(key)) return;
      seen.add(key);
      const category = asString(item.category).trim() || '其他';
      let color = asString(item.color).trim().replace(/^#/, '');
      if (!/^[0-9a-fA-F]{6}$/.test(color)) color = '';
      let confidence = Number(item.confidence);
      if (!isFinite(confidence) || confidence <= 0) confidence = 1;
      confidence = Math.min(1, Math.max(0.01, confidence));
      links.push({
        source: si,
        target: ti,
        relation: relation,
        category: category,
        color: color,
        confidence: confidence,
        evidence: asString(item.evidence),
        idx: links.length,
        lane: 0
      });
    });

    assignLanes(links);
    return { nodes: nodes, links: links };
  }

  // 同两人之间可能有多条关系（甚至正反两向），分配给不同的“轨道”避免标签重叠
  function assignLanes(links) {
    const groups = new Map();
    links.forEach(function (link) {
      const a = Math.min(nodeIndex(link.source), nodeIndex(link.target));
      const b = Math.max(nodeIndex(link.source), nodeIndex(link.target));
      const key = a + '~' + b;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(link);
    });
    groups.forEach(function (groupLinks) {
      groupLinks.forEach(function (link, i) {
        link.lane = i - (groupLinks.length - 1) / 2;
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* 启动                                                                */
  /* ------------------------------------------------------------------ */

  const dom = {
    svg: $('graph'),
    stage: $('stage'),
    legend: $('legend'),
    detail: $('detail'),
    detailBody: $('detail-body'),
    detailClose: $('detail-close'),
    empty: $('empty'),
    hint: $('hint'),
    stat: $('stat'),
    searchWrap: $('search-wrap'),
    search: $('search'),
    searchCount: $('search-count'),
    reset: $('reset'),
    pageTitle: $('page-title')
  };

  if (dom.pageTitle) {
    const title = (document.title || '').trim();
    if (title) dom.pageTitle.textContent = title;
  }

  const read = readNetworkData();
  const prepared = prepareData(read.raw);
  let nodes = prepared.nodes;
  let links = prepared.links;

  if (typeof d3 === 'undefined') {
    console.error('[people-network] 未找到 D3，请确认 vendor/d3.v7.min.js 存在。');
    if (dom.empty) dom.empty.hidden = false;
    return;
  }

  /* 空库 / 模板未替换 → 只显示提示，不报错 */
  if (!nodes.length) {
    if (dom.empty) dom.empty.hidden = false;
    const tips = dom.empty ? dom.empty.querySelectorAll('.empty-tip') : [];
    tips.forEach(function (tip) { tip.hidden = !read.placeholder; });
    if (dom.hint) dom.hint.hidden = true;
    if (dom.stat) dom.stat.hidden = true;
    if (dom.legend) dom.legend.hidden = true;
    if (dom.searchWrap && CONFIG.showSearch) dom.searchWrap.hidden = true;
    if (dom.reset) dom.reset.hidden = true;
    return;
  }

  if (dom.empty) dom.empty.hidden = true;
  if (dom.hint) dom.hint.hidden = false;
  if (dom.stat) {
    dom.stat.textContent = nodes.length + ' 位人物 · ' + links.length + ' 条关系';
    dom.stat.hidden = false;
  }
  if (dom.searchWrap && !CONFIG.showSearch) dom.searchWrap.hidden = true;

  /* ------------------------------------------------------------------ */
  /* 尺寸 / 缩放 / 力导向                                                */
  /* ------------------------------------------------------------------ */

  let width = 960;
  let height = 640;

  function measure() {
    if (!dom.stage) return;
    const rect = dom.stage.getBoundingClientRect();
    if (rect.width > 0) width = rect.width;
    if (rect.height > 0) height = rect.height;
    // 注意：measure() 在 d3.select 之前调用，这里操作原生 DOM 元素
    if (dom.svg) dom.svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
  }

  measure();

  const svg = d3.select(dom.svg);
  const defs = svg.append('defs');
  const viewport = svg.append('g').attr('class', 'viewport');
  const layerLinks = viewport.append('g').attr('class', 'links');
  const layerLinkLabels = viewport.append('g').attr('class', 'link-labels');
  const layerNodes = viewport.append('g').attr('class', 'nodes');

  // 用户是否手动缩放/平移过：未手动操作时 resize 才自动重新适配
  let userZoomed = false;

  const zoom = d3.zoom()
    .scaleExtent([MIN_FIT_SCALE, 3])
    .on('zoom', function (event) {
      viewport.attr('transform', event.transform);
      if (event.sourceEvent) userZoomed = true;
    });

  svg.call(zoom);
  svg.on('dblclick.zoom', null);          // 关闭默认双击缩放，双击空白改为重新适配
  svg.on('dblclick', function () { resetView(); });

  const simulation = d3.forceSimulation(nodes)
    .force('link', d3.forceLink(links)
      .distance(CONFIG.linkDistance)
      .strength(0.55))
    .force('charge', d3.forceManyBody().strength(CONFIG.chargeStrength).distanceMax(1200))
    .force('center', d3.forceCenter(width / 2, height / 2))
    .force('x', d3.forceX(width / 2).strength(0.02))
    .force('y', d3.forceY(height / 2).strength(0.02))
    .force('collide', d3.forceCollide().radius(CONFIG.nodeRadius + CONFIG.collidePadding).strength(0.9))
    .alphaDecay(CONFIG.alphaDecay)
    .stop();   // 首屏由下方同步预跑，避免动画抖动/截图不稳定

  /* ------------------------------------------------------------------ */
  /* 颜色                                                                */
  /* ------------------------------------------------------------------ */

  function categoryColor(category) {
    return CONFIG.palette[category] || CONFIG.palette['其他'];
  }

  function linkColor(link) {
    if (link.color) return '#' + link.color;
    return categoryColor(link.category);
  }

  function nodeColor(d) {
    const idx = Math.abs(Number(d.group) || 0) % CONFIG.nodePalette.length;
    return CONFIG.nodePalette[idx] || CONFIG.nodeFallbackColor;
  }

  function markerData() {
    const colors = [];
    links.forEach(function (link) {
      const color = linkColor(link);
      if (colors.indexOf(color) === -1) colors.push(color);
    });
    return colors.map(function (color, i) {
      return { id: 'arrow-' + i, color: color };
    });
  }

  const markers = markerData();
  const markerByColor = new Map();
  markers.forEach(function (m) { markerByColor.set(m.color, m.id); });

  defs.selectAll('marker.arrow')
    .data(markers)
    .join('marker')
    .attr('id', function (d) { return d.id; })
    .attr('class', 'arrow')
    .attr('viewBox', '0 0 10 10')
    .attr('refX', 9.5)
    .attr('refY', 5)
    .attr('markerWidth', CONFIG.arrowSize)
    .attr('markerHeight', CONFIG.arrowSize)
    .attr('markerUnits', 'userSpaceOnUse')
    .attr('orient', 'auto')
    .append('path')
    .attr('d', 'M 0 0 L 10 5 L 0 10 Z')
    .attr('fill', function (d) { return d.color; });

  function markerUrl(link) {
    const id = markerByColor.get(linkColor(link));
    return id ? 'url(#' + id + ')' : null;
  }

  /* ------------------------------------------------------------------ */
  /* 连线（含透明加宽热区，便于点击）                                    */
  /* ------------------------------------------------------------------ */

  const linkSel = layerLinks.selectAll('g.link')
    .data(links)
    .join('g')
    .attr('class', 'link');

  linkSel.append('line')
    .attr('class', 'link-hit')
    .attr('stroke', 'transparent')
    .attr('stroke-width', 16)
    .attr('stroke-linecap', 'round')
    .attr('fill', 'none');

  const linkLine = linkSel.append('line')
    .attr('class', 'link-line')
    .attr('stroke', function (d) { return linkColor(d); })
    .attr('marker-end', function (d) { return markerUrl(d); });

  /* 关系文字标签 */
  const linkLabel = layerLinkLabels.selectAll('g.link-label')
    .data(links)
    .join('g')
    .attr('class', 'link-label');

  linkLabel.append('rect').attr('class', 'label-bg');
  const linkText = linkLabel.append('text')
    .attr('class', 'link-text')
    .style('font-size', Math.max(9, CONFIG.labelFontSize - 1) + 'px')
    .text(function (d) { return d.relation; });

  // 量一次文字尺寸，供白底 rect 与标签间距使用
  linkLabel.each(function (d) {
    const textNode = this.querySelector('text');
    let bbox = { width: 0, height: 0 };
    try { bbox = textNode.getBBox(); } catch (err) { bbox = { width: 0, height: 0 }; }
    if (!bbox.width) bbox.width = String(d.relation).length * (CONFIG.labelFontSize + 1);
    if (!bbox.height) bbox.height = CONFIG.labelFontSize + 5;
    d.labelWidth = bbox.width + 10;
    d.labelHeight = bbox.height + 4;
    d3.select(this).select('rect')
      .attr('x', -d.labelWidth / 2)
      .attr('y', -d.labelHeight / 2)
      .attr('width', d.labelWidth)
      .attr('height', d.labelHeight)
      .attr('rx', 3)
      .attr('ry', 3);
  });

  /* ------------------------------------------------------------------ */
  /* 节点（头像 pattern + 首字兜底）                                     */
  /* ------------------------------------------------------------------ */

  const nodeJoin = layerNodes.selectAll('g.node')
    .data(nodes, function (d) { return d.role_id + ':' + d.idx; });

  const nodeEnter = nodeJoin.enter()
    .append('g')
    .attr('class', 'node');
  nodeEnter.append('circle').attr('class', 'node-ring');
  nodeEnter.append('circle').attr('class', 'node-avatar');
  nodeEnter.append('text').attr('class', 'node-initial');
  nodeEnter.append('text').attr('class', 'node-name');

  const nodeSel = nodeEnter.merge(nodeJoin);

  const nodeName = nodeSel.select('.node-name')
    .style('font-size', CONFIG.labelFontSize + 'px')
    .attr('y', CONFIG.nodeRadius + 16)
    .text(function (d) { return d.name; });

  // 记录姓名文本框，供关系标签避让时使用（局部坐标，不含 transform）
  nodeName.each(function (d) {
    let bbox = null;
    try { bbox = this.getBBox(); } catch (err) { bbox = null; }
    d._nameW = bbox && bbox.width ? bbox.width : String(d.name).length * CONFIG.labelFontSize;
    d._nameH = bbox && bbox.height ? bbox.height : CONFIG.labelFontSize + 4;
  });

  nodeSel.select('.node-ring')
    .attr('r', CONFIG.nodeRadius + 3)
    .attr('stroke', function (d) { return nodeColor(d); });

  nodeSel.select('.node-avatar')
    .attr('r', CONFIG.nodeRadius)
    .attr('fill', function (d) { return hasAvatar(d) ? 'url(#avatar-pattern-' + d.role_id + ')' : nodeColor(d); })
    .attr('fill-opacity', function (d) { return hasAvatar(d) ? 1 : 0.16; });

  nodeSel.select('.node-initial')
    .style('font-size', Math.round(CONFIG.nodeRadius * 0.8) + 'px')
    .attr('fill', function (d) { return nodeColor(d); })
    .text(function (d) { return hasAvatar(d) ? '' : firstChar(d.name); })
    .attr('display', function (d) { return hasAvatar(d) ? 'none' : null; });

  // 头像 pattern：objectBoundingBox + preserveAspectRatio=slice，实现圆形裁剪
  // 注意 patternContentUnits 也必须用 objectBoundingBox，否则 <image> 的
  // width/height="1" 会被当成 1 个用户单位（1px），头像只剩一个小点。
  const avatarNodes = nodes.filter(function (d) { return hasAvatar(d); });
  defs.selectAll('pattern.avatar-pattern')
    .data(avatarNodes, function (d) { return d.role_id; })
    .join('pattern')
    .attr('class', 'avatar-pattern')
    .attr('id', function (d) { return 'avatar-pattern-' + d.role_id; })
    .attr('patternUnits', 'objectBoundingBox')
    .attr('patternContentUnits', 'objectBoundingBox')
    .attr('width', 1)
    .attr('height', 1)
    .each(function (d) {
      const pattern = d3.select(this);
      pattern.selectAll('*').remove();
      pattern.append('image')
        .attr('href', d.avatar)
        .attr('x', 0)
        .attr('y', 0)
        .attr('width', 1)
        .attr('height', 1)
        .attr('preserveAspectRatio', 'xMidYMid slice')
        .on('error', function () { markAvatarBroken(d); });
    });

  function markAvatarBroken(d) {
    d.avatarBroken = true;
    if (!nodeSel) return;
    const group = nodeSel.filter(function (n) { return n.idx === d.idx; });
    group.select('.node-avatar')
      .attr('fill', nodeColor(d))
      .attr('fill-opacity', 0.16);
    group.select('.node-initial')
      .text(firstChar(d.name))
      .attr('display', null);
  }

  /* ------------------------------------------------------------------ */
  /* 拖动 / 缩放 / 复位                                                  */
  /* ------------------------------------------------------------------ */

  const drag = d3.drag()
    .on('start', function (event, d) {
      if (!event.active) simulation.alphaTarget(0.25).restart();
      d.fx = d.x;
      d.fy = d.y;
    })
    .on('drag', function (event, d) {
      d.fx = event.x;
      d.fy = event.y;
    })
    .on('end', function (event, d) {
      if (!event.active) simulation.alphaTarget(0);
      d.fx = null;
      d.fy = null;
    });

  nodeSel.call(drag);
  nodeSel.on('dblclick', function (event) { event.stopPropagation(); });

  /* ------------------------------------------------------------------ */
  /* 视图适配（自动 zoom 到视口）                                        */
  /* ------------------------------------------------------------------ */

  function computeFitTransform() {
    if (!nodes.length) return null;
    const pad = CONFIG.nodeRadius + FIT_PAD_NODES;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    nodes.forEach(function (d) {
      if (typeof d.x !== 'number' || !isFinite(d.x) || typeof d.y !== 'number' || !isFinite(d.y)) return;
      if (d.x - pad < minX) minX = d.x - pad;
      if (d.y - pad < minY) minY = d.y - pad;
      if (d.x + pad > maxX) maxX = d.x + pad;
      if (d.y + pad > maxY) maxY = d.y + pad;
    });
    if (!isFinite(minX)) return null;

    const bboxW = Math.max(1, maxX - minX);
    const bboxH = Math.max(1, maxY - minY);
    const availW = Math.max(1, width * (1 - FIT_PADDING * 2));
    const availH = Math.max(1, height * (1 - FIT_PADDING * 2));
    let k = Math.min(availW / bboxW, availH / bboxH);
    k = Math.min(MAX_FIT_SCALE, Math.max(MIN_FIT_SCALE, k));

    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    return d3.zoomIdentity
      .translate(width / 2 - k * cx, height / 2 - k * cy)
      .scale(k);
  }

  // 把整张图缩放到视口内（留 FIT_PADDING 白边并居中）；空图/单节点安全
  function fitView(animate) {
    const transform = computeFitTransform();
    if (!transform) return false;
    userZoomed = false;
    if (animate) {
      svg.transition().duration(480).call(zoom.transform, transform);
    } else {
      svg.call(zoom.transform, transform);
    }
    return true;
  }

  // 「重置视图」= 重新适配视口
  function resetView() {
    clearSelection();
    fitView(true);
  }

  function zoomToNode(d) {
    if (!d || typeof d.x !== 'number' || typeof d.y !== 'number') return;
    const k = 1.35;
    userZoomed = true;   // 主动聚焦到某个人物后，resize 不再自动重适配
    const transform = d3.zoomIdentity
      .translate(width / 2 - d.x * k, height / 2 - d.y * k)
      .scale(k);
    svg.transition().duration(450).call(zoom.transform, transform);
  }

  /* ------------------------------------------------------------------ */
  /* 高亮（hover / 搜索 / 图例过滤）                                     */
  /* ------------------------------------------------------------------ */

  let hover = null;            // { type: 'node' | 'link', idx: number } | null
  let searchQuery = '';        // 已 trim + 小写
  let legendFilter = null;     // category | null
  let searchMatches = [];

  function nodeMatches(d, query) {
    if (!query) return false;
    if (d.name.toLowerCase().indexOf(query) !== -1) return true;
    if (d.aliases.some(function (a) { return a.toLowerCase().indexOf(query) !== -1; })) return true;
    if (d.tags.some(function (t) { return t.toLowerCase().indexOf(query) !== -1; })) return true;
    return false;
  }

  function emphasize() {
    const dim = CONFIG.highlightOpacity;
    let focusNodes = null;
    let focusLinks = null;

    if (hover) {
      focusNodes = new Set();
      focusLinks = new Set();
      if (hover.type === 'node') {
        focusNodes.add(hover.idx);
        links.forEach(function (link, i) {
          const s = nodeIndex(link.source);
          const t = nodeIndex(link.target);
          if (s === hover.idx || t === hover.idx) {
            focusNodes.add(s);
            focusNodes.add(t);
            focusLinks.add(i);
          }
        });
      } else {
        const link = links[hover.idx];
        if (link) {
          focusLinks.add(hover.idx);
          focusNodes.add(nodeIndex(link.source));
          focusNodes.add(nodeIndex(link.target));
        }
      }
    } else if (searchQuery) {
      focusNodes = new Set();
      focusLinks = new Set();
      searchMatches.forEach(function (node) { focusNodes.add(node.idx); });
      links.forEach(function (link, i) {
        const s = nodeIndex(link.source);
        const t = nodeIndex(link.target);
        if (focusNodes.has(s) || focusNodes.has(t)) focusLinks.add(i);
      });
    } else if (legendFilter) {
      focusNodes = new Set();
      focusLinks = new Set();
      links.forEach(function (link, i) {
        if (link.category !== legendFilter) return;
        focusLinks.add(i);
        focusNodes.add(nodeIndex(link.source));
        focusNodes.add(nodeIndex(link.target));
      });
    }

    nodeSel.style('opacity', function (d) {
      return (focusNodes === null || focusNodes.has(d.idx)) ? null : dim;
    });
    linkSel.style('opacity', function (d, i) {
      return (focusLinks === null || focusLinks.has(i)) ? null : Math.max(0.04, dim * 0.7);
    });
    linkLabel.style('opacity', function (d, i) {
      return (focusLinks === null || focusLinks.has(i)) ? null : Math.max(0.03, dim * 0.5);
    });
  }

  function clearHover() {
    hover = null;
    emphasize();
  }

  /* ------------------------------------------------------------------ */
  /* 选中 + 详情浮层                                                     */
  /* ------------------------------------------------------------------ */

  let selectedNodeIdx = null;
  let selectedLinkIdx = null;

  function updateSelectionClasses() {
    nodeSel.classed('selected', function (d) { return d.idx === selectedNodeIdx; });
    linkLine.classed('selected', function (d, i) { return i === selectedLinkIdx; });
  }

  function hideDetail() {
    if (dom.detail) dom.detail.hidden = true;
  }

  function clearSelection() {
    selectedNodeIdx = null;
    selectedLinkIdx = null;
    updateSelectionClasses();
    hideDetail();
  }

  function selectNode(d) {
    selectedNodeIdx = d.idx;
    selectedLinkIdx = null;
    updateSelectionClasses();
    if (CONFIG.showTooltip) renderNodeDetail(d);
  }

  function selectLink(link) {
    selectedLinkIdx = link.idx;
    selectedNodeIdx = null;
    updateSelectionClasses();
    if (CONFIG.showTooltip) renderLinkDetail(link);
  }

  function detailHead(avatarNode, title, subtitle) {
    const head = el('div', 'detail-head');
    const avatar = el('div', 'detail-avatar');
    if (avatarNode && hasAvatar(avatarNode)) {
      const img = el('img');
      img.src = avatarNode.avatar;
      img.alt = avatarNode.name;
      img.addEventListener('error', function () {
        clearNode(avatar);
        avatar.textContent = firstChar(avatarNode.name);
      });
      avatar.appendChild(img);
    } else if (avatarNode) {
      avatar.textContent = firstChar(avatarNode.name);
    } else {
      avatar.textContent = '关';
    }
    const textWrap = el('div');
    textWrap.appendChild(el('h2', 'detail-title', title));
    if (subtitle) textWrap.appendChild(el('p', 'detail-sub', subtitle));
    head.appendChild(avatar);
    head.appendChild(textWrap);
    return head;
  }

  function relationsOf(node) {
    const rows = [];
    links.forEach(function (link) {
      const s = nodeIndex(link.source);
      const t = nodeIndex(link.target);
      if (s === node.idx) rows.push({ link: link, outgoing: true, other: nodes[t] });
      else if (t === node.idx) rows.push({ link: link, outgoing: false, other: nodes[s] });
    });
    return rows;
  }

  function renderNodeDetail(d) {
    if (!dom.detail || !dom.detailBody) return;
    clearNode(dom.detailBody);

    const subtitleBits = [];
    if (d.gender) subtitleBits.push(d.gender);
    if (d.aliases.length) subtitleBits.push('别名：' + d.aliases.join('、'));
    dom.detailBody.appendChild(detailHead(d, d.name, subtitleBits.join(' · ') || '人物'));

    if (d.tags.length) {
      dom.detailBody.appendChild(el('p', 'detail-section-title', '标签'));
      const chips = el('div', 'chips');
      d.tags.forEach(function (tag) { chips.appendChild(el('span', 'chip', tag)); });
      dom.detailBody.appendChild(chips);
    }

    if (d.notes) {
      dom.detailBody.appendChild(el('p', 'detail-section-title', '备注'));
      dom.detailBody.appendChild(el('p', 'detail-text', d.notes));
    }

    const rows = relationsOf(d);
    dom.detailBody.appendChild(el('p', 'detail-section-title', '关联关系（' + rows.length + '）'));
    if (!rows.length) {
      dom.detailBody.appendChild(el('p', 'detail-text', '暂无关联关系'));
    } else {
      const list = el('div', 'detail-relation');
      rows.forEach(function (row) {
        const item = el('div', 'detail-relation-row');
        item.appendChild(el('span', 'detail-relation-dir', row.outgoing ? '→' : '←'));
        item.appendChild(el('span', 'detail-relation-name', row.link.relation));
        item.appendChild(el('span', 'detail-relation-dir', row.other ? row.other.name : ''));
        item.appendChild(el('span', 'detail-relation-cat', row.link.category));
        item.title = row.outgoing
          ? (d.name + ' → ' + (row.other ? row.other.name : '') + '（' + row.link.relation + '）')
          : ((row.other ? row.other.name : '') + ' → ' + d.name + '（' + row.link.relation + '）');
        item.addEventListener('click', function () { selectLink(row.link); });
        list.appendChild(item);
      });
      dom.detailBody.appendChild(list);
    }

    dom.detail.hidden = false;
  }

  function renderLinkDetail(link) {
    if (!dom.detail || !dom.detailBody) return;
    clearNode(dom.detailBody);

    const source = nodes[nodeIndex(link.source)];
    const target = nodes[nodeIndex(link.target)];
    const sourceName = source ? source.name : '?';
    const targetName = target ? target.name : '?';

    dom.detailBody.appendChild(detailHead(null, link.relation, sourceName + ' → ' + targetName));

    const chips = el('div', 'chips');
    chips.appendChild(el('span', 'chip accent', link.category));
    dom.detailBody.appendChild(chips);

    const confidence = el('div', 'confidence');
    confidence.appendChild(el('span', '', '置信度'));
    const track = el('div', 'confidence-track');
    const fill = el('div', 'confidence-fill');
    fill.style.width = Math.round(link.confidence * 100) + '%';
    track.appendChild(fill);
    confidence.appendChild(track);
    confidence.appendChild(el('span', 'confidence-value', Math.round(link.confidence * 100) + '%'));
    dom.detailBody.appendChild(confidence);

    dom.detailBody.appendChild(el('p', 'detail-section-title', '证据片段'));
    if (link.evidence) {
      dom.detailBody.appendChild(el('p', 'evidence', link.evidence));
    } else {
      dom.detailBody.appendChild(el('p', 'detail-text', '这份数据没有留下证据片段。'));
    }

    dom.detail.hidden = false;
  }

  if (dom.detailClose) {
    dom.detailClose.addEventListener('click', clearSelection);
  }

  /* ------------------------------------------------------------------ */
  /* 图例                                                                */
  /* ------------------------------------------------------------------ */

  const legendItems = [];

  function buildLegend() {
    if (!dom.legend) return;
    if (!CONFIG.showLegend) {
      dom.legend.hidden = true;
      return;
    }
    const counts = new Map();
    links.forEach(function (link) {
      counts.set(link.category, (counts.get(link.category) || 0) + 1);
    });
    if (!counts.size) {
      dom.legend.hidden = true;
      return;
    }
    const ordered = [];
    Object.keys(CONFIG.palette).forEach(function (category) {
      if (counts.has(category)) ordered.push(category);
    });
    counts.forEach(function (_, category) {
      if (ordered.indexOf(category) === -1) ordered.push(category);
    });

    clearNode(dom.legend);
    dom.legend.appendChild(el('p', 'legend-title', '关系类别'));
    ordered.forEach(function (category) {
      const item = el('button', 'legend-item');
      item.type = 'button';
      item.dataset.category = category;
      const swatch = el('span', 'legend-swatch');
      swatch.style.background = categoryColor(category);
      item.appendChild(swatch);
      item.appendChild(el('span', '', category));
      item.appendChild(el('span', 'legend-count', String(counts.get(category))));
      item.title = '只看「' + category + '」关系（再次点击取消）';
      item.addEventListener('click', function () {
        legendFilter = legendFilter === category ? null : category;
        updateLegendStates();
        emphasize();
      });
      dom.legend.appendChild(item);
      legendItems.push(item);
    });
    dom.legend.hidden = false;
  }

  function updateLegendStates() {
    legendItems.forEach(function (item) {
      const active = item.dataset.category === legendFilter;
      item.classList.toggle('active', active);
      item.classList.toggle('dimmed', Boolean(legendFilter) && !active);
      item.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  buildLegend();

  /* ------------------------------------------------------------------ */
  /* 搜索                                                                */
  /* ------------------------------------------------------------------ */

  function applySearch(value) {
    searchQuery = String(value || '').trim().toLowerCase();
    searchMatches = searchQuery
      ? nodes.filter(function (d) { return nodeMatches(d, searchQuery); })
      : [];
    if (dom.searchCount) {
      if (!searchQuery) dom.searchCount.textContent = '';
      else if (!searchMatches.length) dom.searchCount.textContent = '无匹配';
      else dom.searchCount.textContent = searchMatches.length + ' 人';
    }
    emphasize();
  }

  if (CONFIG.showSearch && dom.search) {
    dom.search.addEventListener('input', function () { applySearch(dom.search.value); });
    dom.search.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        dom.search.value = '';
        applySearch('');
        dom.search.blur();
        return;
      }
      if (event.key === 'Enter' && searchMatches.length) {
        const first = searchMatches[0];
        selectNode(first);
        zoomToNode(first);
        event.preventDefault();
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* 空白处点击 / 键盘 / 窗口                                            */
  /* ------------------------------------------------------------------ */

  let pointerDown = null;
  svg.on('pointerdown', function (event) {
    pointerDown = { x: event.clientX, y: event.clientY };
  });
  svg.on('click', function (event) {
    if (pointerDown) {
      const dx = event.clientX - pointerDown.x;
      const dy = event.clientY - pointerDown.y;
      if (Math.sqrt(dx * dx + dy * dy) > 4) return; // 刚才是拖拽平移，不是点击
    }
    clearSelection();
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    if (dom.detail && !dom.detail.hidden) {
      clearSelection();
    } else if (dom.search && dom.search.value) {
      dom.search.value = '';
      applySearch('');
    }
  });

  if (dom.reset) {
    dom.reset.addEventListener('click', resetView);
  }

  const handleResize = debounce(function () {
    measure();
    simulation.force('center', d3.forceCenter(width / 2, height / 2));
    simulation.force('x', d3.forceX(width / 2).strength(0.02));
    simulation.force('y', d3.forceY(height / 2).strength(0.02));
    // 用户没有手动缩放/平移过 → 重新适配视口；否则保留用户当前视角
    if (!userZoomed) fitView(false);
  }, 150);

  window.addEventListener('resize', handleResize);

  /* ------------------------------------------------------------------ */
  /* 力导向渲染循环                                                      */
  /* ------------------------------------------------------------------ */

  function linkGeometry(d) {
    const s = d.source;
    const t = d.target;
    const dx = t.x - s.x;
    const dy = t.y - s.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const ux = dx / dist;
    const uy = dy / dist;
    const startPad = CONFIG.nodeRadius + 3;
    const endPad = CONFIG.nodeRadius + CONFIG.arrowSize + 2;
    let x1;
    let y1;
    let x2;
    let y2;
    if (dist > startPad + endPad + 4) {
      x1 = s.x + ux * startPad;
      y1 = s.y + uy * startPad;
      x2 = t.x - ux * endPad;
      y2 = t.y - uy * endPad;
    } else {
      x1 = s.x;
      y1 = s.y;
      x2 = t.x;
      y2 = t.y;
    }
    return { x1: x1, y1: y1, x2: x2, y2: y2, ux: ux, uy: uy, dist: dist, dx: dx, dy: dy };
  }

  /* ------------------------------------------------------------------ */
  /* 关系标签排布：法向偏移 + 冲突避让                                   */
  /* ------------------------------------------------------------------ */

  function rotHalfExtents(halfW, halfH, theta) {
    const ca = Math.abs(Math.cos(theta));
    const sa = Math.abs(Math.sin(theta));
    return { hw: halfW * ca + halfH * sa, hh: halfW * sa + halfH * ca };
  }

  // 冲突打分：压住节点最不可接受，其次压姓名，最后才是标签之间
  function labelCollisionScore(cx, cy, hw, hh, theta, placed) {
    let score = 0;
    // 1) 与已放置标签（旋转后的 AABB 近似）比较
    for (let i = 0; i < placed.length; i++) {
      const box = placed[i];
      if (Math.abs(cx - box.x) < hw + box.hw + 3 && Math.abs(cy - box.y) < hh + box.hh + 3) {
        score += 1;
      }
    }
    // 2) 与节点圆、姓名文本框比较
    const cos = Math.cos(-theta);
    const sin = Math.sin(-theta);
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      const dx = n.x - cx;
      const dy = n.y - cy;
      // 节点圆：转到标签局部坐标系，算“矩形到圆心”的最近距离
      const lx = dx * cos - dy * sin;
      const ly = dx * sin + dy * cos;
      const qx = Math.max(-hw, Math.min(hw, lx));
      const qy = Math.max(-hh, Math.min(hh, ly));
      const dist = Math.sqrt((lx - qx) * (lx - qx) + (ly - qy) * (ly - qy));
      if (dist < CONFIG.nodeRadius + 5) score += 8;
      // 姓名标签（节点下方，未旋转）：轴对齐包围盒近似
      const nameW = n._nameW || CONFIG.labelFontSize * 2;
      const nameH = n._nameH || CONFIG.labelFontSize + 4;
      const nameCy = n.y + CONFIG.nodeRadius + 16;
      if (Math.abs(cx - n.x) < hw + nameW / 2 + 2 &&
          Math.abs(cy - nameCy) < hh + nameH / 2 + 2) {
        score += 3;
      }
    }
    return score;
  }

  // 为每条关系计算标签位置：法向 + 沿线二维候选，优先无冲突位置，其次冲突最少
  function layoutLinkLabels() {
    const placed = [];
    const step = CONFIG.labelLineHeight + 3;
    for (let i = 0; i < links.length; i++) {
      const d = links[i];
      const s = d.source;
      const t = d.target;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const ux = dx / dist;
      const uy = dy / dist;

      // 法向取“编号小 → 编号大”的方向，同一对人物的多条关系自然分到两侧
      const a = nodes[Math.min(nodeIndex(s), nodeIndex(t))];
      const b = nodes[Math.max(nodeIndex(s), nodeIndex(t))];
      let px = 0;
      let py = 0;
      if (a && b) {
        const cdx = b.x - a.x;
        const cdy = b.y - a.y;
        const cdist = Math.sqrt(cdx * cdx + cdy * cdy) || 1;
        px = -cdy / cdist;
        py = cdx / cdist;
      }

      let theta = Math.atan2(dy, dx);
      if (theta > Math.PI / 2 || theta < -Math.PI / 2) theta += Math.PI; // 反向时翻转文字
      const halfW = d.labelWidth / 2;
      const halfH = d.labelHeight / 2;
      const ext = rotHalfExtents(halfW, halfH, theta);

      const midX = (s.x + t.x) / 2;
      const midY = (s.y + t.y) / 2;
      // lane 为 0 的标签轮流偏到连线两侧，避免压住箭头/连线本身
      const baseLane = (d.lane || 0) + ((d.lane || 0) === 0 ? (i % 2 === 0 ? 0.65 : -0.65) : 0);

      let chosenX = midX + px * baseLane * step;
      let chosenY = midY + py * baseLane * step;
      let foundFree = false;
      let bestX = chosenX;
      let bestY = chosenY;
      let bestScore = Infinity;

      for (let p = 0; p < LABEL_PERP_STEPS.length && !foundFree; p++) {
        for (let q = 0; q < LABEL_ALONG_FRACTIONS.length; q++) {
          const perp = (baseLane + LABEL_PERP_STEPS[p]) * step;
          const along = LABEL_ALONG_FRACTIONS[q] * dist;
          const cx = midX + ux * along + px * perp;
          const cy = midY + uy * along + py * perp;
          const score = labelCollisionScore(cx, cy, ext.hw, ext.hh, theta, placed);
          if (score === 0) {
            chosenX = cx;
            chosenY = cy;
            foundFree = true;
            break;
          }
          if (score < bestScore) {
            bestScore = score;
            bestX = cx;
            bestY = cy;
          }
        }
      }
      if (!foundFree) {
        chosenX = bestX;
        chosenY = bestY;
      }

      d._labelX = chosenX;
      d._labelY = chosenY;
      d._labelAngle = theta * 180 / Math.PI;
      placed.push({ x: chosenX, y: chosenY, hw: ext.hw, hh: ext.hh });
    }
  }

  function ticked() {
    linkSel.each(function (d) {
      const g = linkGeometry(d);
      const group = d3.select(this);
      group.selectAll('line')
        .attr('x1', g.x1)
        .attr('y1', g.y1)
        .attr('x2', g.x2)
        .attr('y2', g.y2);
    });

    layoutLinkLabels();
    linkLabel.attr('transform', function (d) {
      return 'translate(' + d._labelX + ',' + d._labelY + ') rotate(' + d._labelAngle + ')';
    });

    nodeSel.attr('transform', function (d) {
      return 'translate(' + d.x + ',' + d.y + ')';
    });
  }

  /* ------------------------------------------------------------------ */
  /* 节点 / 连线事件                                                     */
  /* ------------------------------------------------------------------ */

  nodeSel
    .on('mouseenter', function (event, d) {
      hover = { type: 'node', idx: d.idx };
      emphasize();
    })
    .on('mouseleave', function () {
      clearHover();
    })
    .on('click', function (event, d) {
      event.stopPropagation();
      selectNode(d);
    });

  linkSel
    .on('mouseenter', function (event, d) {
      hover = { type: 'link', idx: d.idx };
      emphasize();
    })
    .on('mouseleave', function () {
      clearHover();
    })
    .on('click', function (event, d) {
      event.stopPropagation();
      selectLink(d);
    });

  /* ------------------------------------------------------------------ */
  /* 首屏：同步跑完力导向 → 渲染 → 自动适配视口                          */
  /* ------------------------------------------------------------------ */

  // 同步预跑：不依赖 requestAnimationFrame，慢机器/无头截图也能立即得到稳定布局
  simulation.tick(SETTLE_TICKS);
  ticked();
  // 力导向稳定后自动 zoom 到视口（四周留 FIT_PADDING 白边并居中）
  fitView(false);

  // 之后拖拽节点时继续实时更新
  simulation.on('tick', ticked);

  // 字体/布局稳定后再兜底适配一次（例如页面加载过程中窗口尺寸发生变化）
  window.addEventListener('load', function () {
    measure();
    if (!userZoomed) fitView(false);
  });

  // 容器尺寸真正变化时（字体加载、工具栏换行等）重新适配；用户手动缩放后不再打扰
  if (typeof ResizeObserver !== 'undefined' && dom.stage) {
    const stageObserver = new ResizeObserver(debounce(function () {
      measure();
      if (!userZoomed) fitView(false);
    }, 120));
    stageObserver.observe(dom.stage);
  }

  // 暴露少量只读句柄，方便控制台调试；不影响页面行为
  window.peopleNetwork = {
    config: CONFIG,
    data: { nodes: nodes, links: links },
    simulation: simulation,
    resetView: resetView,
    selectNode: selectNode
  };
})();
