import { create } from "zustand";

export type Theme = "spruce-blue" | "paper-warm" | "midnight-blue" | "high-contrast";
export type Density = "comfortable" | "compact";
export type TypeScale = 90 | 100 | 110 | 125 | 150;
export type Accent = "blue" | "teal" | "green" | "orange" | "rose" | "violet";

export interface AppearanceSettings {
  theme: Theme;
  followSystem: boolean;
  density: Density;
  typeScale: TypeScale;
  accent: Accent;
}

interface AppearanceStore extends AppearanceSettings {
  update: (changes: Partial<AppearanceSettings>) => void;
}

const STORAGE_KEY = "mkb.appearance.v1";
const themes = new Set<Theme>([
  "spruce-blue",
  "paper-warm",
  "midnight-blue",
  "high-contrast",
]);
const densities = new Set<Density>(["comfortable", "compact"]);
const scales = new Set<TypeScale>([90, 100, 110, 125, 150]);
const accents = new Set<Accent>(["blue", "teal", "green", "orange", "rose", "violet"]);

export const DEFAULT_APPEARANCE: AppearanceSettings = {
  theme: "spruce-blue",
  followSystem: true,
  density: "comfortable",
  typeScale: 100,
  accent: "blue",
};

function isAppearanceSettings(value: unknown): value is AppearanceSettings {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  return (
    themes.has(candidate.theme as Theme) &&
    typeof candidate.followSystem === "boolean" &&
    densities.has(candidate.density as Density) &&
    scales.has(candidate.typeScale as TypeScale) &&
    accents.has(candidate.accent as Accent)
  );
}

export function loadAppearance(): AppearanceSettings {
  try {
    const persisted = localStorage.getItem(STORAGE_KEY);
    if (persisted === null) return DEFAULT_APPEARANCE;
    const parsed: unknown = JSON.parse(persisted);
    return isAppearanceSettings(parsed) ? parsed : DEFAULT_APPEARANCE;
  } catch {
    return DEFAULT_APPEARANCE;
  }
}

export function saveAppearance(settings: AppearanceSettings): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
}

export function applyAppearance(
  settings: AppearanceSettings,
  root: HTMLElement = document.documentElement,
  systemDark: boolean = window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false,
): void {
  root.dataset.theme = settings.followSystem && systemDark ? "midnight-blue" : settings.theme;
  root.dataset.density = settings.density;
  root.dataset.accent = settings.accent;
  root.style.setProperty("--type-scale", String(settings.typeScale / 100));
}

const initial = loadAppearance();

export const useAppearanceStore = create<AppearanceStore>((set) => ({
  ...initial,
  update: (changes) =>
    set((current) => {
      const next: AppearanceSettings = { ...current, ...changes };
      saveAppearance(next);
      applyAppearance(next);
      return next;
    }),
}));
