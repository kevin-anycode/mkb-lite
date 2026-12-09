import {
  ClipboardCopy,
  Copy,
  CreditCard,
  LoaderCircle,
  Mail,
  MessageCircle,
  Phone,
  ShoppingBag,
  Wallet,
} from "lucide-react";
import { useState } from "react";

import { PRICE_PLANS, PURCHASE_INFO } from "./purchaseInfo";

export type PurchaseState = "idle" | "starting" | "waiting";

export interface PurchaseCardProps {
  machineCode: string;
  paid: boolean;
  /** 后端已配置授权商店，可用「购买并自动激活」 */
  canAutoActivate?: boolean;
  purchaseState?: PurchaseState;
  /** 正在付款的档位 id */
  purchasePlan?: string | null;
  checkoutUrl?: string;
  purchaseError?: string;
  onPurchase?: (plan: string) => void;
}

/**
 * 「购买与续费」：价格表 + 「购买并自动激活」+ 人工收款兜底。
 * 渠道配置在 purchaseInfo.ts，改那一个文件即可，不碰这里。
 */
export function PurchaseCard({
  machineCode,
  paid,
  canAutoActivate = false,
  purchaseState = "idle",
  purchasePlan = null,
  checkoutUrl = "",
  purchaseError = "",
  onPurchase,
}: PurchaseCardProps) {
  const [notice, setNotice] = useState("");
  const [hiddenQr, setHiddenQr] = useState<Record<string, boolean>>({});
  const info = PURCHASE_INFO;
  const busy = purchaseState !== "idle";
  const hasChannel = Boolean(
    info.purchaseUrl ||
      info.wechatId ||
      info.email ||
      info.phone ||
      info.wechatQr ||
      info.alipayQr ||
      info.bankAccount,
  );

  async function copy(text: string, message: string) {
    try {
      await navigator.clipboard.writeText(text);
      setNotice(message);
    } catch {
      setNotice("复制失败，请手动选中复制。");
    }
  }

  const mailto =
    `mailto:${info.email}` +
    `?subject=${encodeURIComponent("购买 MKB 专业版")}` +
    `&body=${encodeURIComponent(
      `机器码：${machineCode}\n想购买：专业版（年费 / 终身）\n备注：`,
    )}`;

  const manual = (
    <div className="buy-manual-body">
      <ol className="buy-steps">
        <li>复制上方的「本机机器码」（绑定本机的授权需要它）。</li>
        {hasChannel ? (
          <>
            <li>扫码付款，或按下方联系方式转账；转账请备注你的名字。</li>
            <li>把「机器码 + 付款截图」发给服务商，{info.replyWithin}回传授权码。</li>
          </>
        ) : (
          <li>把机器码和你想要的版本发给服务商，{info.replyWithin}回传授权码。</li>
        )}
      </ol>

      {(info.wechatQr || info.alipayQr) && (
        <div className="buy-qrs">
          {info.wechatQr && !hiddenQr.wechat && (
            <figure className="buy-qr">
              <img
                alt="微信收款码"
                onError={() => setHiddenQr((current) => ({ ...current, wechat: true }))}
                src={info.wechatQr}
              />
              <figcaption>微信扫码付款</figcaption>
            </figure>
          )}
          {info.alipayQr && !hiddenQr.alipay && (
            <figure className="buy-qr">
              <img
                alt="支付宝收款码"
                onError={() => setHiddenQr((current) => ({ ...current, alipay: true }))}
                src={info.alipayQr}
              />
              <figcaption>支付宝扫码付款</figcaption>
            </figure>
          )}
        </div>
      )}

      {info.bankAccount && <pre className="buy-bank">{info.bankAccount}</pre>}

      {hasChannel ? (
        <div className="buy-actions">
          <button
            className="secondary-button"
            onClick={() => void copy(machineCode, "机器码已复制，付款后连同截图一起发给我们。")}
            type="button"
          >
            <ClipboardCopy aria-hidden="true" size={15} /> 复制机器码
          </button>
          {info.purchaseUrl && (
            <a className="secondary-button" href={info.purchaseUrl} rel="noreferrer" target="_blank">
              <ShoppingBag aria-hidden="true" size={15} /> 打开购买页
            </a>
          )}
          {info.email && (
            <a className="secondary-button" href={mailto}>
              <Mail aria-hidden="true" size={15} /> 邮件购买
            </a>
          )}
          {info.wechatId && (
            <button
              className="secondary-button"
              onClick={() => void copy(info.wechatId, "微信号已复制，去微信添加好友即可。")}
              type="button"
            >
              <MessageCircle aria-hidden="true" size={15} /> 微信：{info.wechatId}
            </button>
          )}
          {info.phone && (
            <a className="secondary-button" href={`tel:${info.phone}`}>
              <Phone aria-hidden="true" size={15} /> {info.phone}
            </a>
          )}
        </div>
      ) : (
        <p className="muted-text">
          <Wallet aria-hidden="true" size={14} /> 暂未配置人工收款渠道，请联系服务商获取授权。
        </p>
      )}
    </div>
  );

  return (
    <section aria-label={paid ? "续费与增购" : "购买与续费"} className="license-buy">
      <h3>{paid ? "续费 / 增购席位" : "购买专业版"}</h3>

      <div className="price-grid">
        {PRICE_PLANS.map((plan) => (
          <article className="price-card" data-highlight={plan.highlight ? "true" : undefined} key={plan.id}>
            <header>
              <strong>{plan.name}</strong>
              <span className="price">
                {plan.price}
                <small> {plan.unit}</small>
              </span>
            </header>
            <ul>
              {plan.perks.map((perk) => (
                <li key={perk}>{perk}</li>
              ))}
            </ul>
            {canAutoActivate && plan.id !== "free" && (
              <button
                className={plan.highlight ? "primary-button plan-buy" : "secondary-button plan-buy"}
                disabled={busy}
                onClick={() => onPurchase?.(plan.id)}
                type="button"
              >
                {busy && purchasePlan === plan.id ? (
                  <LoaderCircle aria-hidden="true" className="spin" size={15} />
                ) : (
                  <CreditCard aria-hidden="true" size={15} />
                )}
                {busy && purchasePlan === plan.id
                  ? purchaseState === "starting"
                    ? "正在打开付款页…"
                    : "等待付款…"
                  : "购买并自动激活"}
              </button>
            )}
          </article>
        ))}
      </div>

      {canAutoActivate && (
        <div className="buy-auto" role="status">
          {purchaseState === "waiting" ? (
            <p className="buy-auto-status">
              <LoaderCircle aria-hidden="true" className="spin" size={15} />
              已在浏览器打开付款页，付款完成后会自动激活；这个窗口不用关，授权好了会直接提示。
            </p>
          ) : (
            <p className="muted-text">
              <CreditCard aria-hidden="true" size={14} />
              点价格下方的按钮，在浏览器完成付款后自动激活，不需要手动抄授权码。
            </p>
          )}
          {checkoutUrl && purchaseState === "waiting" && (
            <button
              className="text-button"
              onClick={() => void copy(checkoutUrl, "付款链接已复制，粘贴到浏览器打开即可。")}
              type="button"
            >
              <Copy aria-hidden="true" size={14} /> 浏览器没弹出？复制付款链接
            </button>
          )}
          {purchaseError && (
            <p className="inline-message error-message" role="alert">
              {purchaseError}
            </p>
          )}
        </div>
      )}

      {canAutoActivate ? (
        <details className="buy-manual">
          <summary>用收款码人工付款（备用方式）</summary>
          {manual}
        </details>
      ) : (
        manual
      )}

      {notice && (
        <p className="inline-message" role="status">
          {notice}
        </p>
      )}
    </section>
  );
}
