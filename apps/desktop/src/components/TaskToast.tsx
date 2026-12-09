import { AlertTriangle, CheckCircle2, CircleAlert, Info, X } from "lucide-react";
import { useEffect } from "react";

import type { TaskNotification } from "../api/types";

const ICONS = {
  success: CheckCircle2,
  warning: AlertTriangle,
  error: CircleAlert,
  info: Info,
} as const;

interface TaskToastProps {
  notification: TaskNotification;
  onDismiss(): void;
  onOpen(notification: TaskNotification): void;
}

/**
 * 后台任务完成/失败提示：右下角浮层，15 秒后自动收起，
 * 点「查看」跳到对应页面（导入→任务中心、扫描→文件库、模型→设置）。
 */
export function TaskToast({ notification, onDismiss, onOpen }: TaskToastProps) {
  const Icon = ICONS[notification.level];

  useEffect(() => {
    const timer = window.setTimeout(onDismiss, 15_000);
    return () => window.clearTimeout(timer);
  }, [onDismiss]);

  return (
    <div className="task-toast" data-level={notification.level} role="status">
      <span aria-hidden="true" className="task-toast-icon">
        <Icon size={18} />
      </span>
      <div className="task-toast-body">
        <strong>{notification.title}</strong>
        <p>{notification.message}</p>
        <div className="task-toast-actions">
          <button className="text-button" onClick={() => onOpen(notification)} type="button">
            查看
          </button>
        </div>
      </div>
      <button
        aria-label="关闭提示"
        className="icon-button task-toast-close"
        onClick={onDismiss}
        type="button"
      >
        <X size={15} />
      </button>
    </div>
  );
}
