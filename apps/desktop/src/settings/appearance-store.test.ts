import {
  DEFAULT_APPEARANCE,
  applyAppearance,
  loadAppearance,
  saveAppearance,
  type AppearanceSettings,
} from "./appearance-store";

const customized: AppearanceSettings = {
  theme: "paper-warm",
  followSystem: false,
  density: "compact",
  typeScale: 125,
  accent: "violet",
};

describe("appearance settings", () => {
  beforeEach(() => localStorage.clear());

  it("persists and restores a valid appearance", () => {
    saveAppearance(customized);
    expect(loadAppearance()).toEqual(customized);
  });

  it("recovers invalid persisted values to safe defaults", () => {
    localStorage.setItem(
      "mkb.appearance.v1",
      JSON.stringify({ ...customized, theme: "unknown", typeScale: 1000 }),
    );
    expect(loadAppearance()).toEqual(DEFAULT_APPEARANCE);
  });

  it.each(["spruce-blue", "paper-warm", "midnight-blue", "high-contrast"] as const)(
    "applies the %s theme through root tokens",
    (theme) => {
      applyAppearance({ ...DEFAULT_APPEARANCE, theme });
      expect(document.documentElement.dataset.theme).toBe(theme);
    },
  );

  it("applies density scale and accent without changing component geometry", () => {
    applyAppearance(customized);
    const root = document.documentElement;
    expect(root.dataset.density).toBe("compact");
    expect(root.style.getPropertyValue("--type-scale")).toBe("1.25");
    expect(root.dataset.accent).toBe("violet");
  });

  it("uses midnight theme when following a dark Windows preference", () => {
    applyAppearance(
      { ...DEFAULT_APPEARANCE, followSystem: true },
      document.documentElement,
      true,
    );
    expect(document.documentElement.dataset.theme).toBe("midnight-blue");
  });
});
