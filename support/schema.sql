-- 人际网数据库 schema v2（SQLite）
-- 由 people_network.db.init_db() 执行；不要在代码里另写一份 DDL。
-- v2 变更：新增 organizations / organization_aliases；relations 改为多态（person|organization）。
-- v1 -> v2 由 db.init_db() 自动迁移（见 support/docs/contracts/data-model.md §9）。

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 原始资料：每批入库的文本留档，关系可回溯到出处
CREATE TABLE IF NOT EXISTS materials (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 人物：name 保留原始写法；查重按 person_aliases.alias（归一化后）精确匹配
CREATE TABLE IF NOT EXISTS persons (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    gender     TEXT NOT NULL DEFAULT '',
    avatar     TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '[]',   -- JSON array
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 归一化别名 -> 人物 id；新建人物时 name 也写入此表
-- alias 是归一化 key（匹配用），display 是首次录入的原始写法（展示用）
CREATE TABLE IF NOT EXISTS person_aliases (
    alias     TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    display   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_person_aliases_person ON person_aliases(person_id);

-- 组织：name 保留原始写法；查重按 organization_aliases.alias（归一化后）精确匹配
CREATE TABLE IF NOT EXISTS organizations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    org_type   TEXT NOT NULL DEFAULT 'other'
               CHECK (org_type IN ('company','school','government','lab','department','team','incubator','other')),
    avatar     TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '[]',   -- JSON array
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 归一化别名 -> 组织 id；新建组织时 name 也写入此表
CREATE TABLE IF NOT EXISTS organization_aliases (
    alias           TEXT PRIMARY KEY,
    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    display         TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_organization_aliases_org ON organization_aliases(organization_id);

-- 有向多态关系：source --relation--> target
-- source_type/target_type ∈ {person, organization}；跨表引用无法用 FK，由应用层校验。
CREATE TABLE IF NOT EXISTS relations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL CHECK (source_type IN ('person','organization')),
    source_id   INTEGER NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('person','organization')),
    target_id   INTEGER NOT NULL,
    relation    TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '',
    confidence  REAL NOT NULL DEFAULT 1.0,
    evidence    TEXT NOT NULL DEFAULT '',
    material_id INTEGER REFERENCES materials(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (source_type, source_id, target_type, target_id, relation)
);

CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_relations_category ON relations(category);
