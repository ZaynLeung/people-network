---
name: people-network-extract
description: 把文章、聊天记录、笔记等自然语言资料抽取成人际网可入库 JSON（v2 支持人物+组织；格式见 support/docs/contracts/data-model.md §7），处理 org_type、组织别名、人物-组织/组织-组织关系方向、置信度与证据。用户说"把这段资料整理成人物关系""抽取组织和人物关系""生成能入库的 JSON""某人和某个机构是什么关系"时使用。
whenToUse: 用于从新资料产出抽取 JSON（v2 含组织，或 v1 纯人物）。已有数据库的查询、入库、统计用 people-network-db；改图形样式用 people-network-viz；需要先计划分工时先走 people-network-lead。
---

# 从自然语言资料抽取人际网 JSON

输入：一段文章、聊天记录或笔记。输出：符合 `support/docs/contracts/data-model.md` §7 的单个 JSON 文件（`version: 2` 可含组织；`version: 1` 纯人物仍被接受），能通过 `people_network validate`，再交给 `people-network-db` 入库。

## 步骤

1. **锁定输入与输出**：确认资料位置（文件或用户粘贴文本）和输出路径（用户指定，默认建议 `artifacts/out/<主题>_extract.json`）。不写 `support/docs/`、`support/examples/`、`README.md`，不覆盖已有文件除非用户同意。完成信号：输入可读、输出路径确定。
2. **建人物与组织清单**：每个出现的人物建一条 `persons`（name/aliases/gender/avatar/tags/notes）；每个机构建一条 `organizations`，`org_type` 取枚举 `company`（公司）/`school`（学校）/`government`（政府机构）/`lab`（实验室）/`department`（院系部门）/`team`（课题组团队）/`incubator`（孵化器基地）/`other`（其他），判断不了用 `other`（会触发 `W010`）。学校、学院、系、实验室、公司、孵化器分开建，用「包含」表达层级。完成信号：关系两端都能在 persons/organizations 或库里解析到。
3. **抽关系并定方向**：`source` 是主体、`target` 是对象；用 `source_type`/`target_type`（`person`/`organization`）显式标注。方向约定：**包含 = 父组织→子组织（org→org）**；**隶属/校友/入驻 = 人→组织**；**领导/校长/主任/创始人 = 人→组织**；**合作/产学研合作 = org→org，对称只录一条**；**资助/投资 = 人|组织→组织**；亲属/朋友/同事/师生/恋人/敌对仍为人→人。禁止用「包含」表达成员（成员用「隶属」）。完成信号：每条都能读成"source 对 target 是 relation"。
4. **补全字段**：`relation` ≤50 字符；`category` 用枚举（亲属/朋友/同事/师生/恋人/敌对/合作/包含/成员/领导/资助/其他），拿不准用「其他」；`confidence` 按证据强度 0.6–1.0（原文直述 ≥0.9，可推断 0.6–0.8）；`evidence` 是原文片段（≤500 字符），不改写。完成信号：每条关系都有 `evidence` 和 `confidence`。
5. **处理未知与矛盾**：只写资料支持的关系；推测写进 `notes` 并降 `confidence`；同一名称同时是人物与组织时**必须**显式 `*_type`，否则 `E033`；人物与组织的别名分别落在各自 `aliases`，不要混用。细则见 `references/extraction-rules.md`。
6. **写文件**：UTF-8 无 BOM；v2 顶层键 `version: 2`、`material`、`persons`、`organizations`、`relations`（persons 与 organizations 至少一个非空）；纯人物资料仍可写 `version: 1`。`material.content` 保留原文全文。完整可复制样例见 `assets/example_output.json`。
7. **校验并修正**：在项目根目录（本 skill 目录的 `../../..`）执行 `.venv\Scripts\python.exe -m people_network validate --input <输出文件>`。要求退出码 0、`ok=true`、`errors=[]`；E 码按码修正后重跑，W 码在汇报里逐条说明。
8. **交付**：汇报 persons/organizations/relations 计数、validate 输出、未决歧义。用户确认后才按 `people-network-db` 入库，不要擅自 `ingest`。

## 失败处理

- `E010`/`E011`（persons 空、name 空或超长）：补人物或改正式名；name ≤100 字符。
- `E030`/`E031`/`E032`（organizations 非数组、组织名空/超长、aliases 非法）：补组织或修字段。
- `E033`（实体类型无法判定或与显式 `*_type` 冲突）：同名人物/组织并存时补 `source_type`/`target_type`；名称找不到时补建实体。
- `E034`（包含关系成环）：检查层级方向，只保留父→子，删掉反向「包含」。
- `E035`（自环）：source 与 target 是同一实体，删掉该条或改用其他实体。
- `E022`（source/target 找不到）：先在本批 persons/organizations 解析，再查库；只有称呼就补 alias。
- `E024`（confidence 越界）：改成 `(0, 1]`，缺省写 `1.0`。
- W 码：W001 缺原文、W002 别名冲突、W003 关系重复、W004 未知 category、W010 未知 org_type、W011 对称关系反向重复、W012 方向与 category 约定不符——逐条修正或在汇报里说明。

## 验证

- `.venv\Scripts\python.exe -m people_network validate --input <输出文件>` → `ok=true`、`errors=[]`，`counts` 含 persons/organizations/relations。
- 抽查人物关系与组织关系各 3 条：方向能读通、`evidence` 能在原文逐字找到、`confidence` 与证据强度相符。
- 组织方向三查：包含是否是 org→org、隶属是否是 person→org、合作是否只录了一条（反向重复会 `W011`）。
- 文件能被 Python 解析：`.venv\Scripts\python.exe -c "import json;json.load(open(r'<输出文件>',encoding='utf-8'))"` 无报错。
