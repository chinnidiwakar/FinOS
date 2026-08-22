# FinOS design tokens

Source of truth for the "editorial ledger" brand — pine-green primary, Fraunces (display) +
Inter (body), warm paper/ink surfaces. This doc is what a human edits when a value needs to
change; `web/tailwind.config.ts` / `web/app/globals.css` and the Compose theme files under
`android-app/finos-kmp/shared/src/commonMain/.../ui/theme/` are each hand-updated to match.
No codegen — the token set is small enough that a build pipeline would be more machinery than
the problem needs.

The one exception is category colors, which must be byte-identical cross-platform and are
defined in [`category-colors.json`](./category-colors.json) instead of in this doc.

Component inventory and build sequencing live in `docs/plans/design-system.md`. This file is
tokens only.

## Color

No new hues here — this table just proves both platforms are the same brand. Values already
matched closely before this doc existed; the small differences below are intentional (per-platform
Material3/Tailwind hue tuning), not drift to fix.

| Role | Web light (`globals.css :root`) | Web dark (`.dark`) | Mobile light (Solstice) | Mobile dark (Nocturne) |
|---|---|---|---|---|
| primary / accent | `--primary: 156 65% 34%` | `155 55% 52%` | `accent = #1E8F62` | `accent = #3FBE84` |
| background | `--background: 48 24% 96%` | `40 6% 6%` | `bg = #F7F7FB` | `bg = #161826` |
| positive | `--positive: 150 65% 27%` | `150 50% 55%` | `positive = #16A34A` | `positive = #34D399` |
| negative | `--negative: 0 68% 42%` | `0 70% 62%` | `negative = #DC2626` | `negative = #F87171` |

Full definitions: `web/app/globals.css` (`:root` / `.dark`), `android-app/finos-kmp/shared/.../ui/theme/Color.kt` (`Solstice` / `Nocturne`).

## Spacing

6-step scale, shared name/ratio vocabulary across platforms (physical units differ — px on web, dp on mobile).

| Token | Value |
|---|---|
| `xs` | 4 |
| `sm` | 8 |
| `md` | 16 |
| `lg` | 24 |
| `xl` | 32 |
| `2xl` | 48 |

- Web: `theme.extend.spacing` in `tailwind.config.ts` → classes like `p-md`, `gap-lg` (additive; Tailwind's numeric scale like `p-4` still works unchanged).
- Mobile: `ui/theme/Spacing.kt`, `Spacing.xs` … `Spacing.xxl` (already had xs–lg; this adds xl/xxl — `2xl` isn't a valid Kotlin identifier, so mobile's `2xl` step is named `xxl`).

## Radius

Already consistent — recorded here, not re-implemented.

| Token | Value | Usage |
|---|---|---|
| `sm` | 4px / 4dp | tags, chips |
| `md` | 8px / 8dp | buttons, inputs |
| `lg` | 14px / 14dp | cards |
| — | 20dp (mobile only, web has no dedicated token yet) | bottom sheets |
| — | 28dp (mobile only) | dialogs |

Web: `--radius: 0.375rem` (=6px, i.e. between `sm`/`md`) drives `borderRadius.lg/md/sm` in `tailwind.config.ts` — the base value is set for `card`/`button` rounding and is intentionally close to but not pixel-identical to mobile's `md`, since the two design systems don't need to share a literal radius, only the *scale steps* and *usage roles*. `Shape.kt`'s comment already documents this correspondence.

## Elevation / shadow

New. Both platforms currently use ad hoc, unnamed shadow values (web: stock Tailwind `shadow-sm`/`shadow-md`/`shadow-xl` scattered per-component; mobile: `FinCard`'s hardcoded `tonalElevation=2.dp, shadowElevation=1.dp` with nothing reusable elsewhere). Shadows are warm-tinted (not pure black) to match the editorial-ledger identity.

| Token | Role | Web (`box-shadow`, warm HSL) | Mobile (Compose `Surface`) |
|---|---|---|---|
| `resting` | default card state | `0 1px 2px hsl(var(--shadow-color) / 0.06)` | `tonalElevation=2.dp, shadowElevation=1.dp` (today's `FinCard` default — unchanged) |
| `raised` | hover/active card | `0 4px 12px hsl(var(--shadow-color) / 0.10)` | `tonalElevation=3.dp, shadowElevation=3.dp` |
| `overlay` | popovers/dropdowns/toasts | `0 8px 24px hsl(var(--shadow-color) / 0.14)` | `tonalElevation=4.dp, shadowElevation=6.dp` |
| `modal` | dialogs/sheets | `0 16px 40px hsl(var(--shadow-color) / 0.18)` | `tonalElevation=6.dp, shadowElevation=8.dp` |

`--shadow-color` (new CSS var): `30 15% 15%` in `:root`, a lighter warm tone in `.dark` so dark-mode shadows read as depth, not a black smudge.

- Web: `boxShadow: { resting, raised, overlay, modal }` in `tailwind.config.ts`.
- Mobile: new `ui/theme/Elevation.kt`, an `Elevation` object exposing `(tonal, shadow)` `Dp` pairs per level.

## Motion

New. Standard easing curves only — Tailwind's built-in `ease-out`/`ease-in` on web, Compose's built-in `FastOutSlowInEasing` on mobile (already M3's de facto default). No custom cubic-bezier to invent or maintain.

| Token | Value | Usage |
|---|---|---|
| `fast` | 120ms | micro-interactions: chip/pill selection, toggle |
| `base` | 200ms | default — matches existing `dialog.tsx` |
| `slow` | 320ms | sheets/large-surface transitions (rounds up from `sheet.tsx`'s existing 300ms) |

- Web: `transitionDuration: { fast: '120ms', base: '200ms', slow: '320ms' }` in `tailwind.config.ts`.
- Mobile: new `ui/theme/Motion.kt`, `Motion.fast` / `.base` / `.slow` as `Int` millis for `tween(durationMillis = ...)`.

## Typography scale

Mobile's `Type.kt` scale is already complete and intentional — web is ported *from* it by role name, not inventing new sizes.

| Role | Size / line-height | Mobile M3 slot | Web `fontSize` token |
|---|---|---|---|
| display | 36 / 42 | `displayLarge` | `text-display` |
| headline | 23 / 29 | `headlineMedium` | `text-headline` |
| kpi | 24 / 30, bold | `titleLarge` / `labelLarge` | `text-kpi` |
| title | 16 / 22, semibold | `titleMedium` | `text-title` |
| body | 16 / 22 | `bodyMedium` | `text-body` |
| body-sm | 13 / 18 | `bodySmall` | `text-body-sm` |
| label | 13 / 17, medium | `labelMedium` | `text-label` |
| label-sm | 12 / 15, medium | `labelSmall` | `text-label-sm` |

A KPI figure (net worth hero, spend total) uses `text-kpi` on web and `titleLarge`/`labelLarge` on mobile — same role, so they read as the same weight/size relative to their platform's base type.

## Fonts

- Display: Fraunces (variable, self-hosted). Web: `web/app/fonts/fraunces-var.woff2` → `--font-display`. Mobile: bundled Fraunces SemiBold, `FinOSFonts.Display`.
- Body: **platform-specific by design, not a gap.** Mobile uses Inter (bundled, 4 static weights, `FinOSFonts.Sans`). Web deliberately stays on the system sans stack (`ui-sans-serif`/`system-ui`) — Inter was tried on web (self-hosted via `next/font/local`, reusing mobile's exact OTF files) and reverted after a side-by-side look showed the system sans reading better for FinOS's body text there. Fraunces (display) is shared identically; body text is not, and that's now a settled decision, not an open TODO — don't re-propose loading Inter on web.

## Category colors

See [`category-colors.json`](./category-colors.json) — 22 entries keyed by `api/schemas/categories.py::STANDARD_CATEGORIES`, plus a `_default` fallback for unrecognized/custom category names.

Retires two drifting, independently-maintained maps that disagreed with each other (different yellows for "Fuel"):
- `web/components/category-edit.tsx::CAT_COLORS` (Tailwind utility-class strings)
- `web/app/(app)/spend/spend-client.tsx::CAT_HEX` (raw hex)

Both are replaced by `web/lib/category-colors.ts`, which reads the same hex values as the JSON (hand-transcribed, comment points back at the JSON). Mobile gets the equivalent `ui/theme/CategoryColors.kt` — a genuinely new capability, mobile had no category-color mapping before.

## Explicitly not tokenized

- **Switch** — M3 `Switch` already themes correctly off `FinOSTheme`'s `colorScheme`; no `FinSwitch` wrapper or new token needed.
- **Border widths** — both platforms already consistently use 1px/1dp hairlines; no scale needed for one value.
