import { CircleHelp } from "lucide-react";
import { useId } from "react";

import { useHelp } from "../features/help/helpContext";

interface InfoHintProps {
  /** 悬停提示正文：一句话说清「这是什么 / 怎么操作」。 */
  text: string;
  /** 提供后提示气泡里多一条「查看帮助」，点击跳帮助中心对应主题。 */
  topic?: string;
}

/** 行内问号提示：hover / 聚焦显示说明气泡，带 topic 时可一键跳帮助中心。 */
export function InfoHint({ text, topic }: InfoHintProps) {
  const { openHelp } = useHelp();
  const tipId = useId();
  return (
    <span className="info-hint">
      <button
        aria-describedby={tipId}
        aria-label="帮助提示"
        className="info-hint-button"
        onClick={topic ? () => openHelp(topic) : undefined}
        type="button"
      >
        <CircleHelp aria-hidden="true" size={14} />
      </button>
      <span className="info-hint-tip" id={tipId} role="tooltip">
        <span className="info-hint-text">{text}</span>
        {topic && (
          <button className="info-hint-link" onClick={() => openHelp(topic)} type="button">
            查看帮助 →
          </button>
        )}
      </span>
    </span>
  );
}

/** 空状态等处的「查看使用指南」入口：点击打开帮助中心并定位主题。 */
export function HelpLink({ topic, label = "查看使用指南" }: { topic?: string; label?: string }) {
  const { openHelp } = useHelp();
  return (
    <button className="empty-help-link" onClick={() => openHelp(topic)} type="button">
      {label}
    </button>
  );
}
