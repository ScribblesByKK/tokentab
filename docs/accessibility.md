# Accessibility and colour

The dashboard aims for WCAG 2.2 level AA, and the parts that can be measured are checked by tests and an audit script,
not just by eye.

## Appearance

The palette button in the top bar (inside the menu on a phone) holds two choices, both remembered in the browser:

- **Theme**: Light, Dark, or Auto, which follows your device and changes with it.
- **Chart colours**: Standard, or Colour-blind safe.

Standard keeps the colour each agent has in `config.json` (the `color` field), lifted or darkened if needed so it reads
on the current theme. Colour-blind safe ignores those colours and gives agents a fixed set based on the Okabe and Ito
palette, in a stable order, so an agent keeps its colour when another one appears.

You can link to a choice with `?theme=light|dark|system` and `?palette=standard|cvd`.

## What is checked

| What | Requirement | How |
| --- | --- | --- |
| Text on every surface, both themes | 4.5:1 (3:1 for large text) | `tools/a11y/audit.html` computes contrast from the rendered page on every tab, at desktop and phone width. It currently reports no failures. |
| Chart colours against the card | 3:1 for graphics | `tests/palette.test.ts`, for both palettes in both themes. |
| Series told apart without hue | Closest pair of the first six colours, CIEDE2000 | The same test simulates deuteranopia, protanopia and tritanopia. |
| Secondary text colour overrides | 4.5:1 on every surface | The same test reads the values from `src/index.css`. |

Closest pair among the first six series colours (CIEDE2000; about 2 is barely visible, 10 or more is clearly different):

| Palette | Typical vision | Deuteranopia | Protanopia | Tritanopia |
| --- | --- | --- | --- | --- |
| Standard, light | 16.1 | 10.1 | 11.6 | 5.6 |
| Standard, dark | 12.0 | 8.2 | 11.3 | 5.7 |
| Colour-blind safe, light | 15.3 | 7.9 | 11.6 | 9.1 |
| Colour-blind safe, dark | 22.2 | 12.5 | 12.3 | 11.1 |

The standard palette is closest to its neighbours with tritanopia (blue-yellow colour blindness), which is why the
colour-blind-safe set exists. Colour is never the only cue: legends and tables carry the names, the forecast lines differ
in dash pattern as well as colour, and sync states have an icon and a word as well as a colour.

## Keyboard and screen readers

- Every control is a real button or link, with a visible focus ring.
- The sync and menu panels are dialogs: Escape closes them and focus returns to the button that opened them.
- Sync progress is announced politely as it changes.
- Touch targets in the phone layout are at least 36 px, mostly 44 px.

## Known limits

Charts are drawn as graphics, so a screen reader gets the legend and tooltips rather than a description of the shape.
The numbers behind a chart are in the CSV export (**CSV** in the top bar, or the menu on a phone).
