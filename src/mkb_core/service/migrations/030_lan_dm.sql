-- 局域网私聊：标记消息的收件设备。
-- 空串表示群聊；私聊会话 id 统一为 dm:<对方 device_id>。
ALTER TABLE lan_messages ADD COLUMN to_device_id TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_lan_messages_to
    ON lan_messages(to_device_id, created_at);
