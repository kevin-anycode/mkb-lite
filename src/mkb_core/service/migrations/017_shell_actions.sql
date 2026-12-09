-- 资源管理器右键集成（功能 2）：shell 动作记录。
-- mkb-shell.ps1 把右键动作 POST 成这里的一行：import 直连 jobs 表入导入管线
-- （多选合并的锚点），search 由前端按 ?shell=<id> 深链消费后置为 consumed
-- （防窗口刷新重复触发）。动作是轻量临时记录，只存路径与派生查询，不存内容。
CREATE TABLE IF NOT EXISTS shell_actions (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('import', 'search')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'consumed')),
    job_id TEXT,
    query TEXT,
    paths_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 多选合并窗口查询：同 kind + pending + 最近创建优先。
CREATE INDEX IF NOT EXISTS idx_shell_actions_merge
    ON shell_actions(kind, status, created_at DESC);
