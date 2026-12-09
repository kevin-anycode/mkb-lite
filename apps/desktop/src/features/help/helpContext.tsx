import { createContext, useContext, type ReactNode } from "react";

/**
 * 打开帮助中心；带 topicId 时定位到对应主题（找不到则停在帮助中心顶部）。
 * 页面里的 InfoHint / 空状态链接通过 useHelp() 消费，不必层层传回调。
 */
export interface HelpContextValue {
  openHelp: (topicId?: string) => void;
}

const HelpContext = createContext<HelpContextValue>({ openHelp: () => {} });

export function HelpProvider({ value, children }: { value: HelpContextValue; children: ReactNode }) {
  return <HelpContext.Provider value={value}>{children}</HelpContext.Provider>;
}

export function useHelp(): HelpContextValue {
  return useContext(HelpContext);
}
