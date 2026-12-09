/**
 * 购买渠道配置：只改这一个文件就能换价格、收款码和联系方式，不用动界面组件。
 *
 * 收款码图片放在 apps/desktop/public/purchase/ 目录下（例如 wechat.png、alipay.png），
 * 这里写 /purchase/wechat.png；文件不存在时界面会自动隐藏那张图，不会出现裂图。
 *
 * 收款方式三选一（也可以都填）：
 * 1. storeUrl：已在商店后台配置，客户端走 `MKB_STORE_URL`，不用改这里。
 * 2. purchaseUrl：微店 / 闲鱼 / 发卡平台等下单页，填了会显示「打开购买页」。
 * 3. wechatId / email / phone / wechatQr / alipayQr：人工收款兜底。
 *
 * 价格档位必须和商店服务端 `apps/store/server/plans.py` 保持一致：
 * 自动激活时按 `id` 向商店下单，前端不参与定价。
 */
export interface PricePlan {
  /** 商店档位 id，必须与 apps/store/server/plans.py 一致；免费版为 free。 */
  id: "free" | "pro-year" | "pro-lifetime" | "team-5";
  name: string;
  price: string;
  unit: string;
  highlight?: boolean;
  perks: string[];
}

export interface PurchaseInfo {
  /** 下单页 / 微店链接，留空则不显示「打开购买页」 */
  purchaseUrl: string;
  /** 微信号，用户扫码或搜索添加 */
  wechatId: string;
  /** 收授权码申请的邮箱，留空则不显示「邮件购买」 */
  email: string;
  /** 手机号 / 客服电话，留空则不显示 */
  phone: string;
  /** 微信收款码 public 路径，例如 /purchase/wechat.png */
  wechatQr: string;
  /** 支付宝收款码 public 路径 */
  alipayQr: string;
  /** 对公账户信息，多行文本（户名 / 开户行 / 账号），留空则不显示 */
  bankAccount: string;
  /** 发码承诺，显示在第三步 */
  replyWithin: string;
}

export const PURCHASE_INFO: PurchaseInfo = {
  purchaseUrl: "",
  wechatId: "",
  email: "",
  phone: "",
  wechatQr: "",
  alipayQr: "",
  bankAccount: "",
  replyWithin: "工作日 24 小时内",
};

export const PRICE_PLANS: PricePlan[] = [
  {
    id: "free",
    name: "免费版",
    price: "¥0",
    unit: "长期可用",
    perks: ["AI 问答 30 次/天", "文件工具箱 5 次/天", "1 个文件库"],
  },
  {
    id: "pro-year",
    name: "专业版",
    price: "¥249",
    unit: "/ 年",
    highlight: true,
    perks: [
      "不限次 AI 问答与工具箱",
      "5 个文件库、跨库检索",
      "会议纪要 / 邮件待办 / 每日简报",
      "1 台电脑（绑定机器码）",
      "¥599 可升级终身（含 1 年更新）",
    ],
  },
  {
    id: "pro-lifetime",
    name: "专业版 · 终身",
    price: "¥599",
    unit: "一次付费",
    perks: ["长期可用，无需续费", "含 1 年更新", "专业版全部功能", "1 台电脑（绑定机器码）"],
  },
  {
    id: "team-5",
    name: "团队版",
    price: "¥499",
    unit: "/ 席位 / 年",
    perks: ["5 席起，不绑机器", "文件库不限", "专业版全部功能", "统一签发与续费"],
  },
];
