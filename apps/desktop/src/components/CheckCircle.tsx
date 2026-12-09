import { Check } from "lucide-react";
import type { ReactNode } from "react";

/**
 * iOS 风格圆形勾选框。原生 input 仅作为无障碍与交互载体（视觉隐藏），
 * 圆圈与对勾用真实元素绘制，避免各浏览器对 input 伪元素的渲染差异。
 */
export function CircleCheckbox({
  checked,
  onChange,
  ariaLabel,
  disabled = false,
}: {
  checked: boolean;
  onChange(next: boolean): void;
  ariaLabel: string;
  disabled?: boolean;
}) {
  return (
    <span className="circle-checkbox">
      <input
        aria-label={ariaLabel}
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        type="checkbox"
      />
      <span aria-hidden="true" className="circle-checkbox-visual">
        <Check size={11} strokeWidth={3.5} />
      </span>
    </span>
  );
}

export function ChipOption({
  checked,
  onChange,
  label,
  title,
  disabled = false,
}: {
  checked: boolean;
  onChange(next: boolean): void;
  label: ReactNode;
  title?: string;
  disabled?: boolean;
}) {
  return (
    <label className="filter-chip" data-checked={checked} data-disabled={disabled || undefined} title={title}>
      <CircleCheckbox
        ariaLabel={typeof label === "string" ? label : "勾选项"}
        checked={checked}
        disabled={disabled}
        onChange={onChange}
      />
      {label}
    </label>
  );
}
