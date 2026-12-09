ALTER TABLE favorites ADD COLUMN content TEXT NOT NULL DEFAULT '';
ALTER TABLE favorites ADD COLUMN snapshot_json TEXT NOT NULL DEFAULT '{}';
CREATE UNIQUE INDEX IF NOT EXISTS idx_favorites_target ON favorites(kind, target_id);
CREATE INDEX IF NOT EXISTS idx_favorites_created ON favorites(created_at DESC);
