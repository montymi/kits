/// <reference types="vite/client" />
/**
 * What the kit may be: React, the design kit and itself (it reaches the server and the app's
 * words through its host), and the semantic tokens only. An app that takes the kit
 * has the preset's names, not its own palette, so a shade or an app's token here would break it.
 */
const sources = import.meta.glob<string>('../src/**/*.{ts,tsx}', {
  query: '?raw',
  import: 'default',
  eager: true,
});

const IMPORT =
  /^\s*(?:import|export)\b[^'"]*?from\s+['"]([^'"]+)['"]|^\s*import\s+['"]([^'"]+)['"]/gm;

const PALETTE =
  /\b(?:text|bg|border|ring|outline|from|to|via|fill|stroke|divide|placeholder|caret|decoration)-(?:gray|emerald|red|amber|violet|blue|green|yellow|brass|white|black|slate|zinc|neutral|stone|orange|lime|teal|cyan|sky|indigo|purple|fuchsia|pink|rose)(?:-\d{2,3})?\b/g;

// Chess's own tokens (its tailwind config beyond the preset): another app does not have them.
const APP_TOKENS =
  /\b(?:text|bg|border|ring|ring-offset|outline|from|to|via|fill|stroke|divide)-(?:panel(?:-inset)?|board-(?:light|dark)|secondary)\b|\bmax-w-board\b|\bboard-cap\b/g;

const imports = (source: string): string[] =>
  [...source.matchAll(IMPORT)].map((match) => match[1] ?? match[2]);

const hits = (pattern: RegExp) =>
  Object.fromEntries(
    Object.entries(sources)
      .map(([path, source]) => [path, source.match(pattern) ?? []] as const)
      .filter(([, found]) => found.length > 0),
  );

describe("the coach's browser half", () => {
  it('finds its sources', () => {
    expect(Object.keys(sources).some((path) => path.endsWith('host.ts'))).toBe(true);
  });

  it('is built on React, the design kit and itself', () => {
    const bad = Object.entries(sources).flatMap(([path, source]) =>
      imports(source)
        .filter((spec) => spec !== 'react' && spec !== '@montymi/designkit' && !spec.startsWith('./'))
        .map((spec) => `${path}: ${spec}`),
    );
    expect(bad).toEqual([]);
  });

  it("uses none of an app's own tokens", () => {
    expect(hits(APP_TOKENS)).toEqual({});
  });

  it('names no palette shade', () => {
    expect(hits(PALETTE)).toEqual({});
  });
});
