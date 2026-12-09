import { ChevronDown, Fish, Lock } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import type { LicenseStatus, PetConfig, PetKind } from "../../api/types";

export interface PetApi {
  getPet?(): Promise<PetConfig>;
  updatePet?(input: { enabled?: boolean; scale?: number; kind?: PetKind }): Promise<PetConfig>;
  getLicense?(): Promise<LicenseStatus>;
  /** 当前宠物品牌图标 blob URL（侧边栏随宠物换；失败回退内置图）。 */
  petIconUrl?(): Promise<string | null>;
  /** 指定宠物图标 blob URL（下拉框每项前置图标；失败回退 null）。 */
  petIconUrl?(kind: PetKind): Promise<string | null>;
}

export type { PetKind } from "../../api/types";

const PET_SIZES: Array<{ value: number; label: string }> = [
  { value: 0.8, label: "小" },
  { value: 1, label: "标准" },
  { value: 1.2, label: "大" },
  { value: 1.45, label: "特大" },
];

const PET_KINDS: Array<{ value: PetKind; label: string; pro: boolean }> = [
  { value: "dolphin", label: "海豚", pro: false },
  { value: "capybara", label: "卡皮巴拉", pro: true },
  { value: "puffer", label: "河豚", pro: true },
  { value: "seal", label: "小海豹", pro: true },
  { value: "simba", label: "辛巴", pro: true },
  { value: "marmot", label: "土拨鼠", pro: true },
  { value: "penguin", label: "小企鹅", pro: true },
  { value: "raccoon", label: "小浣熊", pro: true },
  { value: "redpanda", label: "小熊猫", pro: true },
  { value: "alpaca", label: "小羊驼", pro: true },
  { value: "koala", label: "小考拉", pro: true },
  { value: "leopard", label: "小花豹", pro: true },
  { value: "mole", label: "小鼹鼠", pro: true },
  { value: "honeybadger", label: "平头哥", pro: true },
  { value: "sloth", label: "树懒", pro: true },
];

const KIND_LABELS: Record<PetKind, string> = {
  dolphin: "海豚",
  capybara: "卡皮巴拉",
  puffer: "河豚",
  seal: "小海豹",
  simba: "辛巴",
  marmot: "土拨鼠",
  penguin: "小企鹅",
  raccoon: "小浣熊",
  redpanda: "小熊猫",
  alpaca: "小羊驼",
  koala: "小考拉",
  leopard: "小花豹",
  mole: "小鼹鼠",
  honeybadger: "平头哥",
  sloth: "树懒",
};

/** 图标 <img>：加载失败时隐藏裂图，回退到内置图形（由外层 fallback 逻辑处理）。 */
function PetIconImg({ src, size }: { src: string; size: number }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return <img alt="" height={size} onError={() => setFailed(true)} src={src} width={size} />;
}

/** 宠物下拉框：原生 <select> 无法在选项里放图片，自己实现列表弹层。 */
function PetKindSelect({ api, busy, licensed, currentKind, onPick, onLockedPick }: {
  api: PetApi;
  busy: boolean;
  licensed: boolean;
  currentKind: PetKind;
  onPick: (kind: PetKind) => void;
  onLockedPick: (kind: PetKind) => void;
}) {
  const [open, setOpen] = useState(false);
  const [icons, setIcons] = useState<Partial<Record<PetKind, string>>>({});
  const rootRef = useRef<HTMLDivElement | null>(null);

  // 挂载后把各宠物图标各拉一次，缓存到组件卸载才回收 blob URL（若随弹层
  // 关闭就回收，icons state 里残留的失效 URL 会让触发器显示裂图）。
  // 全部失败时退化为纯文字。
  useEffect(() => {
    if (!api.petIconUrl) return;
    let cancelled = false;
    const fetched: Partial<Record<PetKind, string>> = {};
    void (async () => {
      for (const meta of PET_KINDS) {
        try {
          const url = await api.petIconUrl!(meta.value);
          if (cancelled) {
            if (url) URL.revokeObjectURL(url);
            continue;
          }
          if (url) {
            fetched[meta.value] = url;
            setIcons((prev) => ({ ...prev, [meta.value]: url }));
          }
        } catch {
          // 单个图标失败忽略，选项显示为无图标。
        }
      }
    })();
    return () => {
      cancelled = true;
      for (const url of Object.values(fetched)) {
        if (url) URL.revokeObjectURL(url);
      }
    };
  }, [api]);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const currentMeta = PET_KINDS.find((meta) => meta.value === currentKind) ?? PET_KINDS[0];
  const currentIcon = icons[currentKind];

  return <div className="pet-kind-select" ref={rootRef}>
    <button
      aria-expanded={open}
      aria-haspopup="listbox"
      className="pet-kind-trigger"
      disabled={busy}
      onClick={() => setOpen((value) => !value)}
      type="button"
    >
      <span aria-hidden="true" className="pet-kind-icon">{currentIcon
        ? <PetIconImg size={16} src={currentIcon} />
        : <Fish size={16} />}</span>
      <span className="pet-kind-label">{currentMeta.label}</span>
      {currentMeta.pro && !licensed && <Lock aria-hidden="true" size={11} />}
      <ChevronDown aria-hidden="true" className="pet-kind-chevron" size={15} />
    </button>
    {open && <ul className="pet-kind-menu" role="listbox">
      {PET_KINDS.map((meta) => {
        const locked = meta.pro && !licensed;
        const selected = currentKind === meta.value;
        const icon = icons[meta.value];
        return <li
          aria-disabled={locked || undefined}
          aria-selected={selected}
          data-locked={locked || undefined}
          data-selected={selected}
          key={meta.value}
          onClick={() => {
            if (locked) {
              onLockedPick(meta.value);
              return;
            }
            setOpen(false);
            onPick(meta.value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              if (locked) {
                onLockedPick(meta.value);
                return;
              }
              setOpen(false);
              onPick(meta.value);
            }
          }}
          role="option"
          tabIndex={locked ? -1 : 0}
          title={locked ? "Pro 宠物：激活授权后可用" : undefined}
        >
          <span aria-hidden="true" className="pet-kind-icon">{icon
            ? <PetIconImg size={16} src={icon} />
            : <Fish size={16} />}</span>
          <span className="pet-kind-label">{meta.label}</span>
          {selected && <span aria-hidden="true" className="pet-kind-check">✓</span>}
          {locked && <Lock aria-hidden="true" size={11} />}
        </li>;
      })}
    </ul>}
  </div>;
}

function normalizeScale(scale: number): number {
  return Number.isFinite(scale) ? scale : 1;
}

function normalizeKind(kind: string | undefined): PetKind {
  return kind && kind !== "dolphin" && PET_KINDS.some(k => k.value === kind) ? kind as PetKind : "dolphin";
}

function sizeLabel(scale: number): string {
  return PET_SIZES.reduce((best, item) =>
    Math.abs(item.value - scale) < Math.abs(best.value - scale) ? item : best,
  ).label;
}

/** 设置页里的桌面宠物开关、大小与宠物类型，与托盘菜单写的是同一份 pet.json。 */
export function PetPanel({ api }: { api: PetApi }) {
  const [config, setConfig] = useState<PetConfig | null>(null);
  const [licensed, setLicensed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadConfig = useCallback(async () => {
    if (!api.getPet) return;
    try {
      setConfig(await api.getPet());
    } catch {
      // 读取失败就不显示这一块，避免在设置页里堆一条无法操作的错误。
      setConfig(null);
    }
    if (api.getLicense) {
      try {
        const status = await api.getLicense();
        setLicensed(status.paid === true);
      } catch {
        setLicensed(false);
      }
    }
  }, [api]);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  async function save(patch: { enabled?: boolean; scale?: number; kind?: PetKind }) {
    if (!api.updatePet) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api.updatePet(patch);
      setConfig(next);
      if (patch.kind !== undefined) {
        // 侧边栏品牌标等宠物图标跟随换（BrandMark 监听此事件重新拉取）
        window.dispatchEvent(new Event("mkb:pet-changed"));
        setNotice(`已切换到${KIND_LABELS[normalizeKind(next.kind)]}，桌面宠物马上换新造型。`);
      } else if (patch.scale !== undefined) {
        setNotice(`宠物已调整为「${sizeLabel(normalizeScale(next.scale))}」，位置会保持在底部，可以随时拖动。`);
      } else {
        setNotice(
          next.enabled
            ? "宠物已回到屏幕右下角（或上次拖动的位置）。"
            : "宠物已隐藏，位置已记住；随时可以在这里或托盘菜单重新打开。",
        );
      }
    } catch (updateError) {
      setError(
        updateError instanceof Error && updateError.message
          ? updateError.message
          : "保存失败，请稍后重试。",
      );
    } finally {
      setBusy(false);
    }
  }

  async function pickKind(kind: PetKind) {
    const meta = PET_KINDS.find((item) => item.value === kind);
    if (meta?.pro && !licensed) {
      setError("");
      setNotice(`${KIND_LABELS[kind]}是 Pro 宠物：激活授权后即可使用，海豚始终免费。`);
      return;
    }
    await save({ kind });
  }

  if (!api.getPet && !api.updatePet) return null;
  if (config === null || !config.available) return null;

  const currentScale = normalizeScale(config.scale);
  const currentKind = normalizeKind(config.kind);

  return <section className="settings-section" aria-label="桌面宠物">
    <div className="settings-heading"><Fish aria-hidden="true" /><div>
      <h2>桌面宠物</h2>
      <p>右下角的宠物平时自在待着，过一会儿跳一次，每次都送上一句温柔的话；鼠标碰到它会撒娇求摸头。海豚默认免费，卡皮巴拉和小猫是 Pro 宠物。</p>
    </div></div>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    {notice && <p className="inline-message success-message" role="status">{notice}</p>}
    <div className="pet-size-row">
      <div className="pet-size-copy">
        <strong>宠物造型</strong>
        <small>下拉选择 16 款造型；海豚免费，其余为 Pro 宠物，激活授权后即可使用。</small>
      </div>
      <PetKindSelect
        api={api}
        busy={busy}
        currentKind={currentKind}
        licensed={licensed}
        onLockedPick={(kind) => {
          setError("");
          setNotice(`${KIND_LABELS[kind]}是 Pro 宠物：激活授权后即可使用，海豚始终免费。`);
        }}
        onPick={(kind) => void pickKind(kind)}
      />
    </div>
    <label className="switch-row"><span><strong>显示桌面宠物</strong><small>隐藏后不影响搜索、热键等任何功能；也可以右键任务栏托盘里的 MKB 图标切换。</small></span><span className="ios-switch"><input checked={config.enabled} disabled={busy} onChange={(event) => void save({ enabled: event.target.checked })} type="checkbox" /><span aria-hidden="true" className="ios-switch-knob" /></span></label>
    <div className="pet-size-row">
      <div className="pet-size-copy">
        <strong>宠物大小</strong>
        <small>屏幕大就选大一点，笔记本选小一点；改完立刻生效，位置和拖动记忆都不变。</small>
      </div>
      <div aria-label="宠物大小" className="segmented-control pet-size-control" role="group">
        {PET_SIZES.map((size) => {
          const selected = Math.abs(currentScale - size.value) < 0.01;
          return <label data-selected={selected} key={size.value}>
            <input checked={selected} disabled={busy} name="pet-size" onChange={() => void save({ scale: size.value })} type="radio" />
            {size.label}
          </label>;
        })}
      </div>
    </div>
  </section>;
}
