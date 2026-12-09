-- 邮件附件名单（仅文件名，用于预览提示；实际附件保存在邮箱服务器）
ALTER TABLE mail_messages ADD COLUMN attachments_json TEXT NOT NULL DEFAULT '[]';
