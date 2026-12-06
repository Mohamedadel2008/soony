# Soony Design System Master File

> **LOGIC:** When building a specific view or component, check `frontend/src/index.css` first for live CSS custom properties.
> All Soony views follow the canonical **Obsidian + Warm Tangerine** glassmorphic Arabic-RTL visual system defined below (`theme-superdesign-void` by default).

---

**Project:** Soony (سوني)
**Default Theme:** `superdesign-void` (Obsidian + Warm Tangerine Glass)
**Direction & Locale:** Arabic-first RTL (`<html lang="ar" dir="rtl">`)
**Stack:** Electron + React 18 + Tailwind CSS + Three.js (`SoonyOrb3D` / `SoonyAvatar3D`)

---

## Global Rules

### Color Palette (`theme-superdesign-void` — Canonical Default)

| Role | Value | CSS Variable / Token |
|------|-------|----------------------|
| Background Base (Obsidian) | `#060403` / `#050505` | `--bg` |
| Elevated Card Surface | `#120d0a` / `rgba(20, 14, 11, 0.72)` | `--card` / `--glass-card-bg` |
| Panel Glass Surface | `rgba(18, 13, 10, 0.78)` | `--glass-panel-bg` |
| Subtle Surface | `rgba(28, 20, 15, 0.68)` | `--glass-subtle-bg` |
| Modal Surface | `rgba(14, 14, 16, 0.94)` | `--modal-bg` |
| Input Surface | `rgba(22, 22, 26, 0.88)` | `--input-bg` |
| Primary Accent (Warm Tangerine) | `#f97316` / `#FF5E00` / `#FF4500` | `--accent` |
| Warm Tangerine Highlight | `#fb923c` / `#ff7e4f` | `--accent-text` |
| Accent Hover | `#ff5a1f` | `--accent-hover` |
| Accent Soft Tint | `rgba(255, 69, 0, 0.14)` | `--accent-soft` |
| Accent Border | `rgba(255, 69, 0, 0.36)` | `--accent-border` |
| On Accent / CTA Foreground | `#ffffff` | `--accent-fg` |
| Focus Ring | `#FF6B00` | `--color-ring` |
| Foreground Text | `#f8fafc` | Base text color |
| Glass Border | `rgba(255, 168, 96, 0.14)` | `--glass-border` |
| Glass Specular Highlight | `rgba(255, 204, 153, 0.08)` | `--glass-specular` |
| Destructive / Alert | `#ef4444` / `#dc2626` | Error & confirm gates |
| Success / Healthy | `#10b981` | Connected / active checks |
| Amber Caution / Reminder | `#f59e0b` | Edge glow & warnings |

**Ambient Obsidian Backdrop:**
```css
background:
  radial-gradient(ellipse 68% 45% at 50% 98%, rgba(255, 102, 0, 0.24), transparent 65%),
  radial-gradient(ellipse 50% 38% at 50% 4%, rgba(255, 92, 0, 0.14), transparent 62%),
  radial-gradient(ellipse 40% 35% at 15% 40%, rgba(245, 120, 20, 0.06), transparent 60%),
  #060403;
```

**Secondary User-Selectable Themes:**
Soony also exposes optional theme overrides in Settings (`midnight-dark`, `emerald-crystal`, `grey`, `aurora-light`, `frutiger-aero`, `pearl`). All component styles MUST consume CSS variables (`--accent`, `--glass-card-bg`, `--glass-border`, etc.) rather than hardcoding incompatible palette colors.

### Typography

- **Primary UI Font (Arabic + Latin):** `"Cairo", "Segoe UI", Tahoma, system-ui, sans-serif`
- **Editorial Display Font:** `"Playfair Display", "Cairo", Georgia, serif` (`.font-editorial`)
- **Typography Scale (`frontend/src/index.css`):**

| Token | Size | Usage |
|-------|------|-------|
| `--text-2xs` | `0.625rem` (`10px`) | Micro metadata & status chips |
| `--text-xs` | `0.6875rem` (`11px`) | Helper text & timestamps |
| `--text-sm` | `0.75rem` (`12px`) | Badges, secondary labels |
| `--text-base` | `0.8125rem` (`13px`) | Standard body copy & inputs |
| `--text-lg` | `0.9375rem` (`15px`) | Card titles & section subheaders |
| `--text-xl` | `1.125rem` (`18px`) | Section headings |
| `--text-2xl` | `1.5rem` (`24px`) | View titles |
| `--text-3xl` | `1.875rem` (`30px`) | Hero greeting & metrics |

### Spacing & Radius Tokens

| Token | Value | Usage |
|-------|-------|-------|
| `--space-xs` | `0.25rem` (`4px`) | Tight gaps |
| `--space-sm` | `0.5rem` (`8px`) | Icon & inline spacing |
| `--space-md` | `0.75rem` (`12px`) | Compact card gaps |
| `--space-lg` | `1rem` (`16px`) | Standard card padding |
| `--space-xl` | `1.5rem` (`24px`) | Section padding |
| `--space-2xl` | `2rem` (`32px`) | Layout separation |
| `--radius-sm` | `0.5rem` | Small buttons, focus rings |
| `--radius-md` | `0.75rem` | Inputs, neutral chips |
| `--radius-lg` | `1rem` | Cards |
| `--radius-xl` | `1.25rem` | Panels & modals |
| `--radius-2xl` | `1.5rem` | `.void-shell` desktop frame (`24px`) |
| `--radius-full` | `9999px` | Pills & circular orb controls |

---

## Component Specs

### Glassmorphic Surfaces

```css
.void-shell {
  border-radius: 24px;
  box-shadow:
    inset 0 0 0 1px rgba(255, 145, 65, 0.24),
    inset 0 0 42px rgba(255, 94, 0, 0.08);
}

.glass-panel {
  background: var(--glass-panel-bg);
  border: 1px solid var(--glass-border);
  box-shadow: inset 0 1px 0 var(--glass-specular), var(--glass-shadow);
}

.glass-card {
  background: var(--glass-card-bg);
  border: 1px solid var(--glass-border);
  box-shadow: inset 0 1px 0 var(--glass-specular), var(--glass-shadow);
}
```

### Primary Warm Tangerine CTA (`.btn-accent`)

```css
.theme-superdesign-void .btn-accent {
  background: linear-gradient(180deg, #ff8f28 0%, #ff5a00 100%);
  color: #ffffff;
  border: 1px solid rgba(255, 195, 125, 0.36);
  box-shadow: 0 6px 22px -4px rgba(255, 94, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.34);
}
```

### Inputs (`.field-modern`) & Chips (`.chip-neutral`, `.pill-accent`)

- Inputs use `--input-bg` + `--input-border`, transitioning smoothly to `--accent` border and `--accent-soft` focus glow (`0 0 0 3px`).
- Status pills use `.pill-accent` (`--accent-soft` background, `--accent-text` `#ff7e4f` / `#fb923c`, `--accent-border`).

### Interactive Voice Orb & Modals

- **3D Voice Orb (`SoonyOrb3D` / `OrbHeroCard`):** Warm orange/tangerine luminous core on obsidian void with state-driven breathing (`.animate-orb-breathe`) and amber edge-glow frame (`.soony-edge-frame`) during listening/reminders.
- **Safety & Confirmation Modals (`.surface-modal`):** High-contrast obsidian surface (`rgba(14, 14, 16, 0.94)`), explicit Allow/Deny controls (`Enter`/`Esc`), never overlapping toasts.
- **Toasts:** Non-overlapping top-end area above primary cards with `role="status"` and an explicit dismiss button.

---

## Arabic RTL & Accessibility Rules

- Keep `<html lang="ar" dir="rtl">` across the desktop shell; never force `dir="ltr"` on app chrome headers/footers.
- Use logical Tailwind properties (`ms-*`, `me-*`, `ps-*`, `pe-*`, `text-start`, `text-end`) for directional symmetry.
- Every icon-only `<button>` MUST have a descriptive Arabic `aria-label` and `title`.
- Use Lucide React SVG icons consistently — never use emoji characters as primary UI navigation/action icons.
- Maintain `>= 4.5:1` text contrast on obsidian backgrounds (`#f8fafc` primary, `#cbd5e1` / `#94a3b8` secondary).
- Respect `@media (prefers-reduced-motion: reduce)` by disabling non-essential orb, wave, and card-stagger animations.
- Disable/show pending state on every async submit button to prevent double-submit mutations.
