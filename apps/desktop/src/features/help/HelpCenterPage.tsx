import { Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { HELP_GROUP_ORDER, HELP_TOPICS, type HelpBlock, type HelpTopic } from "./helpContent";

interface HelpCenterPageProps {
  /** 深链定位：来自问号提示「查看帮助」等入口，打开后滚动到该主题并短暂高亮。 */
  initialTopic?: string;
}

function topicSearchText(topic: HelpTopic): string {
  const blockText = topic.blocks
    .map((block) => {
      if (block.kind === "shortcuts") return block.items.map((item) => `${item.keys} ${item.label}`).join(" ");
      if (block.kind === "p") return block.text;
      return block.items.join(" ");
    })
    .join(" ");
  return `${topic.title} ${topic.keywords.join(" ")} ${blockText}`;
}

function renderBlock(block: HelpBlock, key: number) {
  switch (block.kind) {
    case "p":
      return <p key={key} className="help-paragraph">{block.text}</p>;
    case "steps":
      return (
        <ol key={key} className="help-steps">
          {block.items.map((item, index) => <li key={index}>{item}</li>)}
        </ol>
      );
    case "list":
      return (
        <ul key={key} className="help-list">
          {block.items.map((item, index) => <li key={index}>{item}</li>)}
        </ul>
      );
    case "shortcuts":
      return (
        <ul key={key} className="help-shortcuts">
          {block.items.map((item, index) => (
            <li key={index}>
              <span className="kbd">{item.keys}</span>
              <span>{item.label}</span>
            </li>
          ))}
        </ul>
      );
  }
}

export function HelpCenterPage({ initialTopic }: HelpCenterPageProps) {
  const [query, setQuery] = useState("");
  const [activeTopic, setActiveTopic] = useState(initialTopic ?? HELP_TOPICS[0]?.id ?? "");
  // 锚点跳转后的短暂高亮，帮助用户确认落点。
  const [flashTopic, setFlashTopic] = useState<string | null>(null);

  const topics = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return HELP_TOPICS;
    return HELP_TOPICS.filter((topic) => topicSearchText(topic).toLowerCase().includes(keyword));
  }, [query]);

  function scrollToTopic(id: string, flash: boolean) {
    setActiveTopic(id);
    // jsdom 等环境没有 scrollIntoView，锚点降级为仅高亮。
    document.getElementById(`help-topic-${id}`)?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    if (flash) {
      setFlashTopic(id);
      window.setTimeout(() => setFlashTopic((current) => (current === id ? null : current)), 1800);
    }
  }

  // 深链：initialTopic 变化（问号提示「查看帮助」）时定位。
  useEffect(() => {
    if (initialTopic && HELP_TOPICS.some((topic) => topic.id === initialTopic)) {
      scrollToTopic(initialTopic, true);
    }
    // 仅在主题 id 变化时触发，无需把 scrollToTopic 列进依赖。
  }, [initialTopic]);

  return (
    <div className="help-page page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">帮助中心</p>
          <h1>帮助与使用指南</h1>
        </div>
        <span className="status-pill">{topics.length} 个主题</span>
      </header>
      <div className="help-center-layout">
        <aside aria-label="帮助目录" className="help-nav">
          <div className="help-search">
            <Search aria-hidden="true" size={15} />
            <input
              aria-label="搜索帮助主题"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索帮助主题"
              type="search"
              value={query}
            />
          </div>
          {HELP_GROUP_ORDER.map((group) => {
            const groupTopics = topics.filter((topic) => topic.group === group);
            if (groupTopics.length === 0) return null;
            return (
              <div className="help-nav-group" key={group}>
                <p className="help-nav-label">{group}</p>
                {groupTopics.map((topic) => (
                  <button
                    className="help-nav-item"
                    data-active={topic.id === activeTopic}
                    key={topic.id}
                    onClick={() => scrollToTopic(topic.id, true)}
                    type="button"
                  >
                    {topic.title}
                  </button>
                ))}
              </div>
            );
          })}
          {topics.length === 0 && <p className="help-nav-empty">换个关键词试试</p>}
        </aside>
        <div className="help-content">
          {topics.map((topic) => (
            <section
              aria-labelledby={`help-topic-${topic.id}-title`}
              className={`help-topic-card${topic.id === flashTopic ? " help-topic-flash" : ""}`}
              id={`help-topic-${topic.id}`}
              key={topic.id}
            >
              <h2 id={`help-topic-${topic.id}-title`}>{topic.title}</h2>
              {topic.blocks.map((block, index) => renderBlock(block, index))}
            </section>
          ))}
          {topics.length === 0 && (
            <section aria-label="没有匹配的主题" className="help-topic-card help-topic-empty">
              <h2>没有找到相关主题</h2>
              <p className="help-paragraph">换个关键词试试，或清空搜索浏览全部主题。</p>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
