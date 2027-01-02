# designkit

Package `@montymi/designkit`: the montymi design system **and reusable next-template configurator**.
Designkit owns how a site looks; [Coachkit](../coachkit/) owns coaching, practice, plans, and evidence.

The component library supplies semantic
tokens (`--c-*`, `bg-surface`, `text-muted`, `bg-good`), a Tailwind preset and the component
library (`Button`, `Meter`, `ChipGroup`, `Section`, `Sheet`, `Shelf`...). The longer guide is
[design-system.md](design-system.md).

It ships its TypeScript source, so the app's own bundler compiles it (Vite does). In Next.js,
add `transpilePackages: ['@montymi/designkit']` to the Next config.

```js
// tailwind.config.js: the preset, and let Tailwind read the kit's class names
import designSystem from "@montymi/designkit/tailwind-preset";
export default {
  presets: [designSystem],
  content: [
    "./index.html",
    "./src/**/*.{ts,tsx}",
    "./node_modules/@montymi/designkit/src/**/*.{ts,tsx}",
  ],
};
```

```css
/* the app's stylesheet, before its @tailwind directives */
@import "@montymi/designkit/tokens.css";
```

```tsx
import { Button, Meter } from "@montymi/designkit";
```

React 18.3 or 19 is required. The original component library uses the Tailwind 3 preset; the
configurator uses scoped plain CSS and also works in Tailwind 4 apps or without Tailwind.
The app's page loads the fonts (Newsreader, IBM Plex
Sans and Mono). Use the names, never palette shades: `tests/kit.test.ts` keeps the kit that way,
and an app can run the same patterns over its own screens.

## Moving to 0.5

0.5 rounds the system off: buttons and chips are pills, cards have a soft edge in place of a border,
and a `Sheet` rises from the bottom of a phone. No component's props changed. In an app:

- **Every `rounded-*` class is rounder** (`rounded-md` was 4px and is 12px). Look at small things
  that spell one themselves, such as squares, badges and tooltips.
- **A light theme sets `--shadow-card`** beside its colours.
- **A `border border-line` around a box** is better as `shadow-card`, and an input's own classes as
  `field`.

What each shape is for is in [design-system.md](design-system.md#shape).

From 0.5.1, `Sheet` moves focus to Close once, keeps Tab and Shift+Tab inside, and returns
focus to the opener if it is still mounted. Escape closes only the top sheet. An inline
`onClose` is safe to use in a form that updates as you type.

## The profile icon

Every app shows the same account control, so a member always knows where they are on the network.

```tsx
import { ProfileSeal } from "@montymi/designkit";

<ProfileSeal onProfile={() => setProfileOpen(true)} />
```

A tap calls `onProfile`: the app opens its own profile. A hold (felt as a short vibration on phones
that can), or Shift+Enter, goes to Styx home
with the dial open (`https://styx.montymi.com/#dial`), where the member's other apps are one tap
away. When one of the member's TVs is on (Edge says which), the hold first offers it: chosen, the TV
opens the same page and follows the member from app to app until they hold again and stop it. An app
whose address does not say what is on its screen gives one that does with `setScreenPlace(url)`
from `@montymi/designkit/profile-seal.js`. An app with a Content-Security-Policy needs
`https://edge.montymi.com` in `connect-src`; without it the hold goes straight to the dial.
Pass `home` for another network or `onHome` to do something else. Pass `seal` (a
`{ form, colour, mark }` from Styx, checked with `cleanSeal`) to draw the member's own seal; without
one it is a plain person mark. authkit gives an app the seal as `seal` in
`/api/auth/me`.

An app with no React or no design tokens uses the same control as an element, from one plain file
with no build: `import "@montymi/designkit/profile-seal.js"`, or a copy of
[`element/profile-seal.js`](element/profile-seal.js).

```html
<profile-seal me="/api/auth/me"></profile-seal>
```

It reads the seal from that address, or from a `seal="round-moss-wave"` attribute. A tap goes to the
member's profile on Styx unless a `profile` listener calls `preventDefault()`.

## Languages

An app says its words in more than one language through the kit (`src/language.tsx`). The English
sentence is written where it is used and is also the key, so a missing translation reads as English
and an app that connects no languages is unchanged.

```tsx
import { connectLanguages, LanguagePicker, LanguageRoot, t, tn } from "@montymi/designkit";

await connectLanguages({
  languages: [{ code: "en", name: "English" }, { code: "es", name: "Español" }],
  catalogs: { es: () => import("./locales/es").then((found) => found.es) },
  storageKey: "my-app-language",
  cookie: "my_app_language", // optional: tells the server which language the page is in
});
root.render(<LanguageRoot>{() => <App />}</LanguageRoot>);

t("Take back {move}", { move: "Nf3" });
tn(count, "{count} game", "{count} games"); // keyed by the plural, with a form per plural rule
t("Draw", undefined, "offer"); // keyed "Draw##offer", where one English word needs two
```

- `LanguagePicker` switches the page in place and keeps the choice on the device.
- `t` reads the language when it is called. Text kept in a module constant would keep the language
  the page started in: mark it with `msg("…")` and call `t` where it is shown, or use a getter.
- `useLanguage()` as an effect's dependency fetches the server's text again after a switch.
- `rich` puts elements in a sentence, so its word order can change. `locale()` is for `Intl`.
- The kit brings its own words in Spanish (`src/locales/es.ts`); an app's catalog wins over them.

## Reusable configurator

The controlled editor is extracted from [next-template](https://github.com/montymi/next-template).
It edits both color themes, typography, spacing and corners, supplies palette presets, and
validates JSON imports before changing the preview. Copy/download export only design tokens.

```tsx
"use client";
import { useState } from "react";
import {
  DesignConfigurator,
  ConfiguratorTrigger,
  defaultTokens,
} from "@montymi/designkit/configurator";
import type { ColorMode } from "@montymi/designkit/configurator/types";
import "@montymi/designkit/configurator/styles.css";

export function Editor() {
  const [tokens, setTokens] = useState(() => structuredClone(defaultTokens));
  const [mode, setMode] = useState<ColorMode>("light");
  const [open, setOpen] = useState(false);
  return (
    <>
      <ConfiguratorTrigger onClick={() => setOpen(true)} />
      <DesignConfigurator
        tokens={tokens}
        onChange={setTokens}
        mode={mode}
        onModeChange={(next) => {
          setMode(next);
          document.documentElement.classList.toggle("dark", next === "dark");
        }}
        open={open}
        onOpenChange={setOpen}
      />
    </>
  );
}
```

The host owns state, persistence and theme selection. `baseline` controls reset and the spacing
scale. `beforeFields`, `afterFields`, `exportActions`, and `footer` accept host UI for identity fields, save
actions, and publishing. `disabled` locks editing during a host operation; `status`/`onStatus`
can share feedback with it. `onReset` resets host data alongside the design. Optional `presets`
replace the bundled palettes. The library does not access app storage, APIs, GitHub, or Next.js.

By default the editor injects validated preview CSS into the document. Pass `preview={false}`
when the host applies tokens itself or uses a scoped preview. The host loads any selected font
files; the editor does not fetch fonts.

The configurator's portable JSON schema preserves next-template's `name`, `inspiration`, `fonts`,
`spacing`, `radii`, `light`, and `dark` fields. Its semantic variables (`--surface`, `--primary`,
etc.) are a separate interface from the existing RGB `--c-*` component tokens. Existing component
consumers keep their current preset and token stylesheet.

Node scripts and server code can validate or generate CSS without importing React:

```js
import {
  validateTokens,
  generateTokenCss,
} from "@montymi/designkit/configurator/tokens";
const tokens = validateTokens(JSON.parse(json));
const css = generateTokenCss(tokens);
```

Validation accepts only supported local/system font stacks, exact field sets, six-digit hex
colors, and increasing bounded spacing/radii. The editor caps imports at 32 KiB. Generated CSS
and exported JSON remain compatible with existing next-template saves; no data migration is needed.

## Develop

```sh
npm install && npm test && npm run typecheck
```

Install a release by URL with its integrity hash (see the [repository README](../README.md#installing)).
