# 《执行计划确认单》模板（v0.2）

用途：`people-network-lead` 在只读探索之后、任何写操作或派发之前，用本模板输出确认单。用户明确确认后才能继续。

## 填写规则

- 八项字段全部要有内容；没有就写"无"，不要留空。
- 写作用域必须写到目录或文件级，且**两两不重叠**；以 `support/docs/contracts/ownership.md` 为准。
- 验收标准必须是可执行判定：一条命令 + 预期输出/退出码，或一个明确的可检条件。
- 涉及数据库时写清 `--db`，涉及站点时写清 `--out-dir`（一图一库一站点）。
- 不确定的地方写进"风险与回滚"，不要用模糊措辞掩盖。
- 确认单用中文、可直接贴给用户，不要夹内部推理。

## 模板（复制后逐项填）

```markdown
## 执行计划确认单

**目标**：<一句话，用户可见的最终效果>

**任务清单**
1. <任务> → 验收：`<命令>` 退出码 0 / <可检条件>
2. ...

**分工**
| 角色 | 负责 | 写作用域 | 依赖 |
| --- | --- | --- | --- |
| <成员/单 agent> | <任务> | `<目录或文件>` | <依赖谁或无> |

**写作用域**
- <路径前缀>：<谁写>
- 检查：无两两重叠（列出重叠项则重新切分）

**验收标准**
- `<命令>` → 预期：<退出码/关键字段>
- 产物检查：<文件存在 + 内容条件>

**预计产物**
- <文件/页面/报告路径>

**实体范围**
- 纯人物（JSON version 1）/ 组织+人物（version 2，schema v2）
- 若涉及 v1 库迁移：<备份路径 + 迁移前后计数对比方法>

**编排方式**
- 选择：单 agent / 多智能体 / workflow
- 理由：<改动文件数、是否可并行、是否需要扇出>

**风险与回滚**
- <风险> → <规避或回滚动作>

**需要用户确认**
确认后我再开始执行（回复"确认/开始/可以"即视为授权；在此之前我只做只读探索）。
```

## 已填示例（v0.2 组织+人物）

```markdown
## 执行计划确认单

**目标**：把港科大资料抽成 v2 JSON，入默认库并渲染出组织+人物混合关系图。

**任务清单**
1. 抽取 support/examples/hkust_li_material.md → artifacts/out/hkust_extract.json → 验收：validate ok=true
2. 入库 artifacts/out/hkust_extract.json → 验收：ingest 退出码 0，persons/organizations/relations 计数合理
3. 渲染并预览 → 验收：render 退出码 0，nodes 含 type=organization
4. 旧图回归 → 验收：三体/明日方舟库 render 正常

**分工**
| 角色 | 负责 | 写作用域 | 依赖 |
| --- | --- | --- | --- |
| 单 agent | 任务 1–4 串行 | `artifacts/out/`、`web-databases/people_network.db`、`web/people-network/` | 无 |

**写作用域**
- `artifacts/out/`、`web-databases/`、`web/people-network/`：单 agent
- 检查：无重叠

**验收标准**
- `.venv\Scripts\python.exe -m people_network validate --db web-databases/people_network.db --input artifacts\out\hkust_extract.json` → ok=true、counts.organizations>0
- `.venv\Scripts\python.exe -m people_network stats --db web-databases/people_network.db` → persons>0 且 organizations>0
- `.venv\Scripts\python.exe -m people_network render --db web-databases/people_network.db --out-dir web/people-network` → ok=true、nodes/links 与 stats 一致

**预计产物**
- artifacts/out/hkust_extract.json、web-databases/people_network.db、web/people-network/index.html

**实体范围**
- 组织+人物（version 2，schema v2）
- 库已存在则 init 自动迁移；迁移前备份到 artifacts/tmp/people_network.backup.db，迁移后用 stats 对比

**编排方式**
- 选择：单 agent（步骤串行，同一数据库写操作）
- 理由：无并行收益，涉及同一库与站点目录

**风险与回滚**
- 抽取实体类型歧义 → 显式 *_type，先 validate 再入库；失败删 artifacts/out/ 重做
- 迁移异常/误覆盖 → 先备份，异常时停写恢复备份
- 旧图回归 → 单独渲染三体/明日方舟库对比，有问题只回退 viz 改动

**需要用户确认**
确认后我再开始执行。
```

## 常见错误

- 先干了 80% 再补确认单：门禁失效，用户没有真正的决定权。
- 写作用域写"项目根"：等于没切分，必然冲突。
- 验收标准写"效果良好"：不可执行，收尾时无法判定。
- 没写实体范围/库路径：v1 与 v2 混用、覆盖别的主题库。
- 把迁移当"顺手做"：迁移是写库风险操作，必须单列并备份。
- 确认单里出现未确认的第三方文件改动：先说明为什么要动、由谁动，再确认。
