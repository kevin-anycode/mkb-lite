import { useEffect, useState } from "react";
import { ArrowRight, Radio } from "lucide-react";

import type { BriefingTodayItem } from "../../api/types";

export interface BriefingBannerApi {
  getBriefingToday(): Promise<{ items: BriefingTodayItem[] }>;
}

/** 首页顶部横幅：滚动展示今日各研究主题的简报头条，点击进入简报页。 */
export function BriefingBanner({
  api,
  onOpenBriefing,
}: {
  api: BriefingBannerApi;
  onOpenBriefing: () => void;
}) {
  const [items, setItems] = useState<BriefingTodayItem[]>([]);
  const [index, setIndex] = useState(0);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const page = await api.getBriefingToday();
        if (active) {
          setItems(page.items);
          setIndex(0);
        }
      } catch {
        // 简报不可用时不显示横幅
      }
    };
    void load();
    const timer = window.setInterval(load, 5 * 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [api]);

  useEffect(() => {
    if (items.length <= 1) {
      return;
    }
    const timer = window.setInterval(() => {
      setIndex((current) => (current + 1) % items.length);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [items.length]);

  if (items.length === 0) {
    return null;
  }
  const current = items[index % items.length];
  return (
    <button
      aria-label={`每日简报：${current.question}，点击查看报告`}
      className="briefing-banner"
      onClick={onOpenBriefing}
      type="button"
    >
      <span className="briefing-banner-badge">
        <Radio aria-hidden="true" size={14} />
        每日简报
      </span>
      <span className="briefing-banner-text" key={`${current.report_id}-${index}`}>
        <b>{current.question}</b>
        {current.headline && <span>{current.headline}</span>}
        {!current.headline && <span>今日报告已生成，共 {current.item_count} 条资讯</span>}
      </span>
      <span className="briefing-banner-more">
        查看报告 <ArrowRight aria-hidden="true" size={13} />
      </span>
    </button>
  );
}
