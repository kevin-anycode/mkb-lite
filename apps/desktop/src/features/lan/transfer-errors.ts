/** 传输失败码 → 用户可读文案；未知码原样展示（后端可能新增码位）。 */
const TRANSFER_ERROR_TEXT: Record<string, string> = {
  CANCELLED: "已取消",
  DECLINED: "已拒绝",
  NO_SPACE: "磁盘空间不足",
  HASH_MISMATCH: "文件校验失败，请让对方重新发送",
  SENDER_STALLED: "对方未开始发送（可能已退出或重启），请让对方重新发一次",
};

export function transferErrorText(code: string): string {
  return TRANSFER_ERROR_TEXT[code] ?? code;
}
