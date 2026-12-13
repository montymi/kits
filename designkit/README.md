# designkit

Package `@montymi/designkit`: the montymi design system for a React and Tailwind 3 app. Semantic
tokens (`--c-*`, `bg-surface`, `text-muted`, `bg-good`), a Tailwind preset and the component
library (`Button`, `Meter`, `ChipGroup`, `Section`, `Sheet`, `Shelf`...). The longer guide is
[design-system.md](design-system.md).

It ships its TypeScript source, so the app's own bundler compiles it (Vite does).

```js
// tailwind.config.js: the preset, and let Tailwind read the kit's class names
import designSystem from '@montymi/designkit/tailwind-preset';
export default {
  presets: [designSystem],
  content: ['./index.html', './src/**/*.{ts,tsx}', './node_modules/@montymi/designkit/src/**/*.{ts,tsx}'],
};
```

```css
/* the app's stylesheet, before its @tailwind directives */
@import '@montymi/designkit/tokens.css';
```

```tsx
import { Button, Meter } from '@montymi/designkit';
```

React 18 and Tailwind 3 are peer dependencies. The app's page loads the fonts (Newsreader, IBM Plex
Sans and Mono). Use the names, never palette shades: `tests/kit.test.ts` keeps the kit that way,
and an app can run the same patterns over its own screens.

## Develop

```sh
npm install && npm test && npm run typecheck
```

Install a release by URL with its integrity hash (see the [repository README](../README.md#installing)).
