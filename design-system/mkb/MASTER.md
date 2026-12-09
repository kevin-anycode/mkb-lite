# Design System Master File

> **LOGIC:** When building a specific page, first check `design-system/pages/[page-name].md`.
> If that file exists, its rules **override** this Master file.
> If not, strictly follow the rules below.

---

**Project:** MKB
**Approved:** 2026-09-23
**Category:** Knowledge Base/Documentation
**Design Dials:** Variance 4/10 (Balanced / Modern) | Motion 3/10 (Subtle) | Density 5/10 (Standard)

---

## Global Rules

### Color Palette

| Role | Hex | CSS Variable |
|------|-----|--------------|
| Primary | `#475569` | `--color-primary` |
| On Primary | `#FFFFFF` | `--color-on-primary` |
| Secondary | `#64748B` | `--color-secondary` |
| On Secondary | `#FFFFFF` | `--color-on-secondary` |
| Accent/CTA | `#2563EB` | `--color-accent` |
| On Accent/CTA | `#FFFFFF` | `--color-on-accent` |
| Background | `#F8FAFC` | `--color-background` |
| Foreground | `#1E293B` | `--color-foreground` |
| Card | `#FFFFFF` | `--color-card` |
| Card Foreground | `#1E293B` | `--color-card-foreground` |
| Muted | `#EAEFF3` | `--color-muted` |
| Muted Foreground | `#475569` | `--color-muted-foreground` |
| Border | `#E2E8F0` | `--color-border` |
| Destructive | `#DC2626` | `--color-destructive` |
| On Destructive | `#FFFFFF` | `--color-on-destructive` |
| Ring | `#475569` | `--color-ring` |

**Color Notes:** Neutral grey + link blue

### Typography

- **Heading and body:** `"Segoe UI Variable", "Microsoft YaHei UI", "Segoe UI", sans-serif`
- **Reading preview:** inherit the source document style when available; otherwise use the system stack.
- **Base body:** 14px at 100% application scale, 1.5 line height.
- **Scale:** 90%, 100%, 110%, 125%, 150%; layout must remain functional at every supported scale.
- Do not download fonts at runtime. The offline product uses Windows system fonts only.

### Spacing Variables

*Density: 5/10 — Standard*

| Token | Value | Usage |
|-------|-------|-------|
| `--space-xs` | `4px` / `0.25rem` | Tight gaps |
| `--space-sm` | `8px` / `0.5rem` | Icon gaps, inline spacing |
| `--space-md` | `16px` / `1rem` | Standard padding |
| `--space-lg` | `24px` / `1.5rem` | Section padding |
| `--space-xl` | `32px` / `2rem` | Large gaps |
| `--space-2xl` | `48px` / `3rem` | Section margins |
| `--space-3xl` | `64px` / `4rem` | Hero padding |

### Shadow Depths

| Level | Value | Usage |
|-------|-------|-------|
| `--shadow-sm` | `0 1px 2px rgba(0,0,0,0.05)` | Subtle lift |
| `--shadow-md` | `0 5px 18px rgba(37,48,68,0.05)` | Floating cards |
| `--shadow-lg` | `0 12px 30px rgba(37,48,68,0.10)` | Menus and dialogs |
| `--shadow-xl` | `0 24px 60px rgba(24,32,48,0.16)` | Modal surfaces only |

---

## Component Specs

### Buttons

```css
/* Primary Button */
.btn-primary {
  background: #2563EB;
  color: white;
  padding: 12px 24px;
  border-radius: 11px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}

.btn-primary:hover {
  opacity: 0.9;
  transform: translateY(-1px);
}

/* Secondary Button */
.btn-secondary {
  background: transparent;
  color: #475569;
  border: 2px solid #475569;
  padding: 12px 24px;
  border-radius: 11px;
  font-weight: 600;
  transition: all 200ms ease;
  cursor: pointer;
}
```

### Cards

```css
.card {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 16px;
  padding: 16px;
  box-shadow: var(--shadow-md);
  transition: all 200ms ease;
}

.card[data-interactive="true"]:hover {
  box-shadow: var(--shadow-lg);
}
```

### Inputs

```css
.input {
  padding: 12px 16px;
  border: 1px solid #E2E8F0;
  border-radius: 11px;
  font-size: 14px;
  transition: border-color 200ms ease;
}

.input:focus {
  border-color: #475569;
  outline: none;
  box-shadow: 0 0 0 3px #47556920;
}
```

### Modals

```css
.modal-overlay {
  background: rgba(0, 0, 0, 0.5);
  backdrop-filter: blur(4px);
}

.modal {
  background: white;
  border-radius: 18px;
  padding: 24px;
  box-shadow: var(--shadow-xl);
  max-width: 500px;
  width: 90%;
}
```

---

## Style Guidelines

**Style:** iOS-inspired Windows productivity application

**Keywords:** calm, card-based, soft neutral background, thin borders, restrained shadow, colorful rounded icon tiles, spacious, readable

**Best For:** local desktop search, document reading, cited AI answers, knowledge management

**Key Effects:** 150-250ms transitions, no layout-shifting hover, clear keyboard focus, reduced motion support, low-cost opacity and transform animation only

### Application Shell Pattern

- Collapsible left navigation for Search, Ask, Knowledge Bases, Favorites, Tasks, and Settings.
- Center workspace for search results or conversation.
- Optional right inspector for source preview and metadata.
- Search and Ask are peer navigation destinations, never hidden in a settings menu.
- At widths below 1180px, the inspector becomes a dismissible overlay. The supported application minimum is 1024×700.

### Themes

- `spruce-blue`: default light office theme.
- `paper-warm`: warm reading theme.
- `midnight-blue`: low-glare dark theme.
- `high-contrast`: accessibility theme with explicit borders and focus states.

Themes change tokens only. Component geometry and navigation remain identical. The application also supports comfortable/compact density, 90%-150% type scaling, and six validated accent colors.

---

## Motion

- Hover and focus transitions: 150ms.
- Menus, dialogs, and inspector transitions: 180-250ms.
- Only animate opacity and transform in repeated interactions.
- Follow `prefers-reduced-motion` and the Windows reduced-animation setting.
- Do not add landing-page scroll reveal animation to application content.

---

## Anti-Patterns (Do NOT Use)

- ❌ Poor navigation
- ❌ No search
- ❌ Excessive glass blur or translucent text surfaces
- ❌ Copying mobile iOS navigation patterns that conflict with Windows keyboard and pointer behavior
- ❌ Separate layouts per theme
- ❌ Custom user CSS in the first release

### Additional Forbidden Patterns

- ❌ **Emojis as icons** — Use SVG icons (Heroicons, Lucide, Simple Icons)
- ❌ **Missing cursor:pointer** — All clickable elements must have cursor:pointer
- ❌ **Layout-shifting hovers** — Avoid scale transforms that shift layout
- ❌ **Low contrast text** — Maintain 4.5:1 minimum contrast ratio
- ❌ **Instant state changes** — Always use transitions (150-300ms)
- ❌ **Invisible focus states** — Focus states must be visible for a11y

---

## Pre-Delivery Checklist

Before delivering any UI code, verify:

- [ ] No emojis used as icons (use SVG instead)
- [ ] All icons from consistent icon set (Heroicons/Lucide)
- [ ] `cursor-pointer` on all clickable elements
- [ ] Hover states with smooth transitions (150-300ms)
- [ ] Light mode: text contrast 4.5:1 minimum
- [ ] Focus states visible for keyboard navigation
- [ ] `prefers-reduced-motion` respected
- [ ] Verified at 1024×700, 1280×720, 1440×900, 1920×1080 and 125%/150% Windows scaling
- [ ] No content hidden behind fixed navbars
- [ ] Right inspector collapses below 1180px without horizontal page scrolling
- [ ] Comfortable and compact density preserve identical functionality
- [ ] All four themes meet contrast and focus-state requirements
