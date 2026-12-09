import { KeyRound, LockKeyhole, ShieldCheck } from "lucide-react";

const FEATURE_COPY: Record<string, string> = {
  meetings: "会议纪要",
  mail: "邮件待办",
  briefing: "每日简报",
};

/** 免费版点进专业版模块时的说明页，避免直接报错。 */
export function LicenseGate({ feature, onOpenSettings }: { feature: string; onOpenSettings: () => void }) {
  const label = FEATURE_COPY[feature] ?? feature;
  return (
    <div className="page-stack license-gate">
      <section className="license-gate-card">
        <span className="license-gate-icon">
          <LockKeyhole aria-hidden="true" size={26} />
        </span>
        <h2>「{label}」是专业版功能</h2>
        <p>
          14 天试用期内可以完整体验；试用结束后，AI 问答每天 30 次、工具箱每天 5 次、1 个文件库仍然免费用，
          已有文件和笔记都会保留。
        </p>
        <p className="license-gate-price">
          专业版 ¥249 / 年 · ¥599 终身；团队版 ¥499 / 席位 / 年（5 席起）
        </p>
        <ul>
          <li>不限次 AI 问答与文件工具箱</li>
          <li>会议纪要、邮件待办、每日简报</li>
          <li>多个文件库与跨库检索</li>
        </ul>
        <button className="primary-button" onClick={onOpenSettings} type="button">
          <KeyRound aria-hidden="true" size={16} /> 查看价格并购买
        </button>
        <small>
          <ShieldCheck aria-hidden="true" size={13} /> 授权码在本机离线校验；只有购买与激活这一步联网。付款后也可以把机器码发给服务商人工发码。
        </small>
      </section>
    </div>
  );
}
