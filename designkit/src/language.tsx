/**
 * The app in more than one language.
 *
 * English is written where it is used and is also the key: `t('Take back {move}', { move })`
 * looks the sentence up in the current language's catalog and falls back to the English it was
 * given. So a missing translation reads as English, never as a key, and an app that connects no
 * languages works exactly as before.
 *
 * An app calls {@link connectLanguages} once before it renders, wraps its root in
 * {@link LanguageRoot}, and puts a {@link LanguagePicker} in its settings.
 */
import { Fragment, useSyncExternalStore, type ReactNode } from 'react';

import { es } from './locales/es';

export interface Language {
  /** BCP 47, without a region: "en", "es". */
  code: string;
  /** What the language calls itself: "Español". Never translated. */
  name: string;
}

/** The forms a counted sentence takes in one language, by Intl.PluralRules category. */
export type PluralForms = { other: string } & Partial<Record<Intl.LDMLPluralRule, string>>;

/**
 * English to one language. A counted sentence ({@link tn}) is keyed by its English plural and
 * holds its forms. Where one English text needs two translations, the key carries the context
 * after `##`: `'Draw##offer'`.
 */
export type Catalog = Record<string, string | PluralForms>;

export type Vars = Record<string, string | number>;

export interface LanguageSetup {
  /** The languages on offer. The first is the one the app is written in. */
  languages: Language[];
  /** Each other language's catalog, or how to load it. */
  catalogs: Record<string, Catalog | (() => Promise<Catalog>)>;
  /** Where this device keeps the choice. */
  storageKey?: string;
  /**
   * A cookie to keep the language in, for the server: the browser then sends it with every
   * request and socket, so what the server writes can match the page. None is set without this.
   */
  cookie?: string;
}

/** The kit's own words, under every app's catalog: an app's translation wins. */
const KIT: Record<string, Catalog> = { es };

const ENGLISH: Language = { code: 'en', name: 'English' };
let setup: LanguageSetup & { storageKey: string } = {
  languages: [ENGLISH],
  catalogs: {},
  storageKey: 'language',
};
let current = 'en';
let catalog: Catalog = {};
let request = 0;
const listeners = new Set<() => void>();

function stored(): string | null {
  try {
    return window.localStorage.getItem(setup.storageKey);
  } catch {
    return null; // Storage can be blocked; the browser's language still decides.
  }
}

const base = (tag: string): string => tag.toLowerCase().split('-')[0];
const offered = (code: string): boolean => setup.languages.some((each) => each.code === code);

/** The language to start in: the one chosen here before, else the browser's first on offer. */
function preferred(): string {
  const chosen = stored();
  if (chosen && offered(chosen)) return chosen;
  const asked = typeof navigator === 'undefined' ? [] : (navigator.languages ?? []);
  return asked.map(base).find(offered) ?? setup.languages[0].code;
}

async function change(code: string): Promise<boolean> {
  const mine = ++request;
  // change() is only called with a language the app offers: this is the app's own loader.
  // nosemgrep: opengrep-rules.javascript.lang.security.audit.unsafe-dynamic-method
  const source = setup.catalogs[code];
  const loaded = typeof source === 'function' ? await source() : (source ?? {});
  if (mine !== request) return false; // A later choice overtook this one while it loaded.
  current = code;
  catalog = { ...KIT[code], ...loaded };
  if (typeof document !== 'undefined') {
    document.documentElement.lang = code;
    if (setup.cookie) document.cookie = `${setup.cookie}=${code}; path=/; max-age=31536000; samesite=lax`;
  }
  listeners.forEach((listener) => listener());
  return true;
}

/**
 * Say which languages the app has and start in the right one. Await it before the first render,
 * so nobody sees the page in English first. A catalog that fails to load leaves the app in the
 * language it is written in.
 */
export async function connectLanguages(next: LanguageSetup): Promise<void> {
  setup = { storageKey: 'language', ...next };
  try {
    await change(preferred());
  } catch {
    await change(setup.languages[0].code);
  }
}

/** Change language and remember it on this device. Rejects, changing nothing, if it can't load. */
export async function setLanguage(code: string): Promise<void> {
  if (!offered(code)) throw new Error(`No such language: ${code}`);
  if (!(await change(code))) return;
  try {
    window.localStorage.setItem(setup.storageKey, code);
  } catch {
    // Not kept: it holds until the page closes.
  }
}

/** The current language's code, for a request's Accept-Language. */
export function language(): string {
  return current;
}

/**
 * The locale to format dates and numbers in: the browser's own when it is a region of the
 * current language (so es-MX and en-GB keep their formats), else the language.
 */
export function locale(): string {
  const asked = typeof navigator === 'undefined' ? [] : (navigator.languages ?? []);
  return asked.find((tag) => base(tag) === current) ?? current;
}

const PLACEHOLDER = /\{(\w+)\}/g;

function fill(text: string, vars?: Vars): string {
  if (!vars) return text;
  return text.replace(PLACEHOLDER, (whole, name: string) =>
    name in vars ? String(vars[name]) : whole,
  );
}

function find(text: string, context?: string): string | PluralForms | undefined {
  return (context ? catalog[`${text}##${context}`] : undefined) ?? catalog[text];
}

/**
 * `text` in the current language, its `{names}` filled from `vars`. Pass whole sentences: word
 * order differs between languages, so a sentence joined from pieces cannot be translated.
 * `context` tells apart two meanings of the same English.
 */
export function t(text: string, vars?: Vars, context?: string): string {
  const found = find(text, context);
  return fill(typeof found === 'string' ? found : (found?.other ?? text), vars);
}

/**
 * Marks text that is declared here and shown elsewhere, so it is found when a catalog is checked
 * for missing sentences: `const NAMES = { n: msg('knight') }`, then `t(NAMES[piece])`.
 */
export function msg<T extends string>(text: T): T {
  return text;
}

/** A counted sentence: `tn(n, '{count} game', '{count} games')`. `{count}` is filled for you. */
export function tn(count: number, one: string, other: string, vars?: Vars): string {
  const all = { count, ...vars };
  const found = find(other);
  if (found === undefined) return fill(count === 1 ? one : other, all);
  if (typeof found === 'string') return fill(found, all);
  return fill(found[new Intl.PluralRules(current).select(count)] ?? found.other, all);
}

/** A sentence with elements inside it: `rich('Read {guide} first.', { guide: <a …>…</a> })`. */
export function rich(text: string, parts: Record<string, ReactNode>): ReactNode {
  return t(text)
    .split(/(\{\w+\})/)
    .map((piece, index) => {
      const name = /^\{(\w+)\}$/.exec(piece)?.[1];
      return <Fragment key={index}>{name && name in parts ? parts[name] : piece}</Fragment>;
    });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The current language's code; the component renders again when it changes. */
export function useLanguage(): string {
  return useSyncExternalStore(subscribe, language, language);
}

/**
 * Renders the app again when the language changes, keeping its state: a game in progress stays
 * on the board. It takes a function so each change makes new elements. A `memo` component or a
 * `useMemo` that holds words needs {@link useLanguage} of its own.
 */
export function LanguageRoot({ children }: { children: () => ReactNode }) {
  useLanguage();
  return <>{children()}</>;
}

/** The languages on offer, each under its own name. Draws nothing when there is only one. */
export function LanguagePicker({ onError }: { onError?: (error: unknown) => void }) {
  const now = useLanguage();
  if (setup.languages.length < 2) return null;
  return (
    <div role="radiogroup" aria-label={t('Language')} className="flex flex-wrap items-center gap-1">
      {setup.languages.map((each) => (
        <button
          key={each.code}
          type="button"
          role="radio"
          lang={each.code}
          aria-checked={each.code === now}
          onClick={() => {
            setLanguage(each.code).catch((error: unknown) => onError?.(error));
          }}
          className={`min-h-11 rounded-md px-3 text-xs focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${
            each.code === now
              ? 'bg-accent text-on-accent'
              : 'text-muted hover:bg-ink/10 hover:text-ink-soft'
          }`}
        >
          {each.name}
        </button>
      ))}
    </div>
  );
}
