import { type ReactNode, useRef } from "react";

/**
 * 点遮罩空白可关闭的对话框容器。
 * 从卡片内部开始的鼠标交互（拖拽右下角缩放柄、选中文本）即使松手落在
 * 遮罩上，也不会误关窗口——只有直接点遮罩空白才关闭。
 */
export function DialogBackdrop({
  onClose,
  children,
  label,
  cardClassName = "dialog-card",
}: {
  onClose: () => void;
  children: ReactNode;
  label?: string;
  cardClassName?: string;
}) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const pressStartedInside = useRef(false);
  return (
    <div
      className="dialog-backdrop"
      role="presentation"
      onMouseDownCapture={(event) => {
        pressStartedInside.current = cardRef.current?.contains(event.target as Node) ?? false;
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget && !pressStartedInside.current) onClose();
      }}
    >
      <div
        ref={cardRef}
        aria-label={label}
        className={cardClassName}
        role="dialog"
        onClick={(event) => event.stopPropagation()}
      >
        {children}
      </div>
    </div>
  );
}
