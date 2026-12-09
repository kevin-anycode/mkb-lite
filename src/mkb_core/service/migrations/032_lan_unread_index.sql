-- 聊天窗口每 2 秒轮询一次消息与会话列表。未读数统计
-- （direction='in' AND read_at IS NULL）之前没有任何索引可用，
-- 每次轮询都对 lan_messages 全表扫描，消息攒多后整个聊天页
-- 首屏被拖慢（用户实测「聊天页打开了，历史要等一会儿才出来」）。
-- 复合索引同时覆盖：单会话未读 COUNT（完美前缀匹配）、
-- 全会话未读聚合与全局未读总数（covering 扫描，不回表）。
CREATE INDEX IF NOT EXISTS idx_lan_messages_unread
    ON lan_messages(conversation_id, direction, read_at);
