import { BadgeCheck, ClipboardCopy, KeyRound, LoaderCircle, ShieldCheck, Undo2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { LicensePurchasePoll, LicensePurchaseStart, LicenseStatus } from "../../api/types";
import { PurchaseCard, type PurchaseState } from "./PurchaseCard";

export interface LicenseApi {
  getLicense?(): Promise<LicenseStatus>;
  activateLicense?(key: string): Promise<LicenseStatus>;
  clearLicense?(): Promise<LicenseStatus>;
  startPurchase?(plan: string, email: string): Promise<LicensePurchaseStart>;
  pollPurchase?(claimId: string): Promise<LicensePurchasePoll>;
}

/**
 * 「授权与版本」：展示试用/授权状态、机器码，并支持离线授权文件的粘贴激活。
 * 所有校验都在本机完成，不联网。
 */
export function LicensePanel({ api, onChange }: { api: LicenseApi; onChange?: (status: LicenseStatus) => void }) {
  const [status, setStatus] = useState<LicenseStatus | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [purchase, setPurchase] = useState<{ claimId: string; checkoutUrl: string; plan: string } | null>(null);
  const [purchaseState, setPurchaseState] = useState<PurchaseState>("idle");
  const [purchaseError, setPurchaseError] = useState("");
  const [purchasePlan, setPurchasePlan] = useState<string | null>(null);

  const apply = useCallback((next: LicenseStatus) => {
    setStatus(next);
    onChange?.(next);
  }, [onChange]);

  const refresh = useCallback(async () => {
    if (!api.getLicense) return;
    try {
      apply(await api.getLicense());
    } catch (caught) {
      setError(errorText(caught, "读取授权状态失败。"));
    }
  }, [api, apply]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const startPurchase = useCallback(
    async (plan: string) => {
      if (!api.startPurchase) return;
      setPurchaseState("starting");
      setPurchasePlan(plan);
      setPurchaseError("");
      setError("");
      setNotice("");
      try {
        const started = await api.startPurchase(plan, "");
        setPurchase({ claimId: started.claim_id, checkoutUrl: started.checkout_url, plan: started.plan });
        setPurchaseState("waiting");
        setNotice(
          started.opened
            ? "已在浏览器打开付款页，付款完成后会自动激活。"
            : "浏览器没有自动弹出，点「复制付款链接」在浏览器里打开付款页。",
        );
      } catch (caught) {
        setPurchaseState("idle");
        setPurchasePlan(null);
        setPurchaseError(errorText(caught, "无法连接授权商店，请检查网络后重试。"));
      }
    },
    [api],
  );

  // 轮询商店的领取会话：付款成功时后端会顺手完成本机激活，这里只负责刷新界面。
  useEffect(() => {
    if (!purchase || !api.pollPurchase) return;
    const poll = api.pollPurchase;
    let cancelled = false;
    let timer: number | undefined;

    const tick = async () => {
      try {
        const result = await poll(purchase.claimId);
        if (cancelled) return;
        if (result.status === "paid" && result.license_status) {
          apply(result.license_status);
          setPurchase(null);
          setPurchaseState("idle");
          setPurchasePlan(null);
          setNotice(`已自动激活${result.plan_name ? `「${result.plan_name}」` : "专业版"}，功能已解锁。`);
          return;
        }
        if (result.status === "expired") {
          setPurchase(null);
          setPurchaseState("idle");
          setPurchasePlan(null);
          setPurchaseError("付款链接已过期，请重新发起购买。");
          return;
        }
        timer = window.setTimeout(() => void tick(), 3000);
      } catch (caught) {
        if (cancelled) return;
        setPurchase(null);
        setPurchaseState("idle");
        setPurchasePlan(null);
        setPurchaseError(errorText(caught, "查询付款状态失败，可稍后重试或手动粘贴授权码。"));
      }
    };

    timer = window.setTimeout(() => void tick(), 1500);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [purchase, api, apply]);

  async function activate() {
    if (!api.activateLicense || !key.trim()) {
      setError("请先粘贴授权码。");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api.activateLicense(key.trim());
      apply(next);
      setKey("");
      setNotice(`已激活${next.edition_label}${next.licensed_to ? ` · ${next.licensed_to}` : ""}。`);
    } catch (caught) {
      setError(errorText(caught, "激活失败，请检查授权码是否完整。"));
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    if (!api.clearLicense) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      apply(await api.clearLicense());
      setNotice("已移除本机授权，切换回试用/免费版。");
    } catch (caught) {
      setError(errorText(caught, "移除授权失败。"));
    } finally {
      setBusy(false);
    }
  }

  async function copyMachineCode() {
    if (!status) return;
    try {
      await navigator.clipboard.writeText(status.machine_code);
      setNotice("机器码已复制。");
    } catch {
      setNotice("复制失败，请手动选中机器码复制。");
    }
  }

  const paid = status?.paid === true;
  return (
    <section className="settings-section license-panel" aria-label="授权与版本">
      <div className="settings-heading">
        <KeyRound aria-hidden="true" />
        <div>
          <h2>授权与版本</h2>
          <p>授权码在本机离线校验；只有购买与激活这一步会联网，文档内容不出本机。</p>
        </div>
      </div>

      {!status ? (
        <p className="muted-text">正在读取授权状态…</p>
      ) : (
        <>
          <div className="license-card" data-edition={status.edition}>
            <span className="license-badge">
              {paid ? <BadgeCheck aria-hidden="true" size={18} /> : <ShieldCheck aria-hidden="true" size={18} />}
              {status.edition_label}
            </span>
            <div className="license-card-text">
              <strong>{statusHeadline(status)}</strong>
              <small>{statusDetail(status)}</small>
            </div>
            {paid ? (
              <button className="secondary-button compact-button" disabled={busy} onClick={() => void clear()} type="button">
                <Undo2 aria-hidden="true" size={14} /> 移除授权
              </button>
            ) : null}
          </div>

          {status.note && <p className="inline-message warning-message">{status.note}</p>}
          {status.seat_usage?.over && (
            <p className="inline-message warning-message" role="status">
              这份授权已在 {status.seat_usage.machines} 台电脑激活，超过 {status.seat_usage.seats} 个席位；
              如需继续扩容，请追加席位。
            </p>
          )}

          <div className="license-machine">
            <span>
              <strong>本机机器码</strong>
              <small>自动激活会带上这串码；人工购买时把它发给服务商。</small>
            </span>
            <code>{status.machine_code}</code>
            <button className="text-button" onClick={() => void copyMachineCode()} type="button">
              <ClipboardCopy aria-hidden="true" size={14} /> 复制
            </button>
          </div>

          {!paid && (
            <div className="license-activate">
              <label>
                授权码
                <textarea
                  aria-label="授权码"
                  onChange={(event) => setKey(event.target.value)}
                  placeholder="粘贴以 MKB1. 开头的授权文件内容"
                  rows={3}
                  value={key}
                />
              </label>
              <div className="license-actions">
                <button className="primary-button compact-button" disabled={busy || !key.trim()} onClick={() => void activate()} type="button">
                  {busy ? <LoaderCircle aria-hidden="true" className="spin" size={15} /> : <KeyRound aria-hidden="true" size={15} />}
                  {busy ? "正在激活…" : "激活授权"}
                </button>
                <small className="muted-text">激活后立即解锁，无需重启应用。</small>
              </div>
            </div>
          )}

          {notice && <p className="inline-message" role="status">{notice}</p>}
          {error && <p className="inline-message error-message" role="alert">{error}</p>}

          <ul className="license-limits">
            <li>AI 问答：{limitText(status.limits.ask_per_day, status.usage.ask_today, "次/天")}</li>
            <li>文件工具箱：{limitText(status.limits.tools_per_day, status.usage.tools_today, "次/天")}</li>
            <li>文件库：{status.limits.knowledge_bases === null ? "不限" : `${status.limits.knowledge_bases} 个`}</li>
            {paid ? <li>授权电脑：{machineText(status)}</li> : null}
            {status.seat_usage ? (
              <li>
                已激活电脑：{status.seat_usage.machines} / {status.seat_usage.seats} 台
                {status.seat_usage.over ? "（已超席位）" : ""}
              </li>
            ) : null}
            <li>会议纪要 / 邮件待办 / 每日简报：{status.features.includes("meetings") ? "已解锁" : "专业版功能"}</li>
          </ul>

          <PurchaseCard
            canAutoActivate={Boolean(api.startPurchase && api.pollPurchase)}
            checkoutUrl={purchase?.checkoutUrl ?? ""}
            machineCode={status.machine_code}
            onPurchase={(plan) => void startPurchase(plan)}
            paid={paid}
            purchaseError={purchaseError}
            purchasePlan={purchasePlan}
            purchaseState={purchaseState}
          />
        </>
      )}
    </section>
  );
}

function statusHeadline(status: LicenseStatus): string {
  if (status.paid) {
    return status.licensed_to ? `${status.edition_label} · ${status.licensed_to}` : status.edition_label;
  }
  if (status.edition === "trial") {
    return `全功能试用中，还剩 ${status.trial_days_left ?? 0} 天`;
  }
  return "免费版可继续用";
}

function machineText(status: LicenseStatus): string {
  if (status.edition === "enterprise") return "不限台数（不绑机器）";
  if (status.edition === "team") return `${status.seats} 台（不绑机器，按席位）`;
  return "1 台（绑定机器码）";
}

function statusDetail(status: LicenseStatus): string {
  if (status.paid) {
    if (status.perpetual) return `终身授权 · ${machineText(status)} · 含 1 年更新`;
    const expires = status.expires_at ? new Date(status.expires_at).toLocaleDateString("zh-CN") : "未设置";
    return `授权到 ${expires} · ${machineText(status)}`;
  }
  if (status.edition === "trial") {
    return "试用期内不限次数，最多 5 个文件库；会议、邮件、简报全部可用。到期后自动切回免费版。";
  }
  return "AI 问答每天 30 次、工具箱每天 5 次、1 个文件库；升级专业版解锁全部功能。";
}

function limitText(limit: number | null, used: number, unit: string): string {
  if (limit === null) return "不限";
  return `${used} / ${limit} ${unit}`;
}

function errorText(error: unknown, fallback: string): string {
  if (typeof error === "object" && error && "message" in error) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return fallback;
}
