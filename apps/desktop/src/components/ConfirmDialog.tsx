import { type ReactNode } from "react";

/**
 * 删除等危险操作的二次确认弹窗。
 * 点遮罩/取消关闭，点确认按钮才执行；不点遮罩关闭，防止误触。
 */
export function ConfirmDialog({
  title,
  message,
  confirmLabel = "确认删除",
  onConfirm,
  onCancel,
}: {
  title: string;
  message: string;
  confirmLabel?: string;
  onConfirm: () => void;
  onCancel: () => void;
}): ReactNode {
  return (
    <div className="dialog-backdrop" role="presentation">
      <section aria-label={title} className="dialog-card" role="dialog">
        <h2>{title}</h2>
        <p>{message}</p>
        <div className="dialog-actions">
          <button className="secondary-button" onClick={onCancel} type="button">
            取消
          </button>
          <button className="danger-filled-button" onClick={onConfirm} type="button">
            {confirmLabel}
          </button>
        </div>
      </section>
    </div>
  );
}
