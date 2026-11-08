-- 人际网数据库 schema v1（SQLite）
-- 由 people_network.db.init_db() 执行；不要在代码里另写一份 DDL。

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

-- 有向关系：source --relation--> target
CREATE TABLE IF NOT EXISTS relations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    relation    TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '',
    confidence  REAL NOT NULL DEFAULT 1.0,
    evidence    TEXT NOT NULL DEFAULT '',
    material_id INTEGER REFERENCES materials(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (source_id, target_id, relation)
);

CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id);
