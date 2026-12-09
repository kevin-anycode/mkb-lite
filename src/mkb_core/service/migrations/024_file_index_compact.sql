-- 文件索引紧凑化：代码/构建产物/缓存不再入库，升级后清空旧索引并重建。
ALTER TABLE file_index_state ADD COLUMN index_version INTEGER NOT NULL DEFAULT 1;
