/**
 * The component library: the few pieces every screen is built from.
 *
 * Built only on design tokens (`bg-surface`, `text-muted`, `bg-good`...; see
 * tokens.css and design-system.md), so a screen made of these looks like the rest of the app
 * without trying. A test here keeps palette shades out of the kit.
 */
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from 'react';

import { t } from './language';

export {
  LanguagePicker,
  LanguageRoot,
  connectLanguages,
  language,
  locale,
  msg,
  rich,
  setLanguage,
  t,
  tn,
  useLanguage,
  type Catalog,
  type Language,
  type LanguageSetup,
  type PluralForms,
  type Vars,
} from './language';

export {
  ProfileSeal,
  SEAL_COLOURS,
  SEAL_FORMS,
  SEAL_MARKS,
  STYX_DIAL,
  cleanSeal,
  type Seal,
} from './profile-seal';

// --- Text ------------------------------------------------------------------------------------

/** A note under a heading or beside a number: small, muted, readable. */
export function Note({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <p className={`text-xs text-muted ${className}`}>{children}</p>;
}

/** A small uppercase label above what it names: "Preseason · 6 days left". */
export function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="kicker">{children}</p>;
}

// --- Actions ---------------------------------------------------------------------------------

type ButtonVariant = 'primary' | 'secondary' | 'quiet';

/** One call to action per view is `primary`; the rest are `secondary` or `quiet`. */
export function Button({
  variant = 'secondary',
  size = 'md',
  className = '',
  type = 'button',
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: 'md' | 'sm' }) {
  return (
    <button
      type={type}
      className={`btn btn-${variant} ${size === 'sm' ? 'btn-sm' : ''} ${className}`.trim()}
      {...rest}
    />
  );
}

// --- Containers ------------------------------------------------------------------------------

/** A raised surface holding one thing: a section, a card in a list. */
export function Card({
  children,
  className = '',
  as: Tag = 'div',
  ...rest
}: {
  children: ReactNode;
  className?: string;
  as?: 'div' | 'section' | 'article';
} & Record<string, unknown>) {
  return (
    <Tag
      className={`flex flex-col gap-3 rounded-xl bg-raised p-4 shadow-card ${className}`}
      {...rest}
    >
      {children}
    </Tag>
  );
}

/**
 * A titled part of a screen: heading, an optional line saying what it is for, an optional
 * action beside the heading (such as a "?" for help), then its content.
 */
export function Section({
  title,
  description,
  action,
  children,
  id,
  card = true,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  id?: string;
  /** Raised as a card (the default), or flat inside one. */
  card?: boolean;
}) {
  const headingId = useId();
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 id={headingId} className={card ? 'section-title' : 'section-title-sm'}>
            {title}
          </h2>
          {description && <Note>{description}</Note>}
        </div>
        {action}
      </div>
      {children}
    </>
  );
  return card ? (
    <Card as="section" aria-labelledby={headingId} id={id} className="scroll-mt-4">
      {body}
    </Card>
  ) : (
    <section aria-labelledby={headingId} id={id} className="flex scroll-mt-4 flex-col gap-2">
      {body}
    </section>
  );
}

// --- Figures ---------------------------------------------------------------------------------

/** A number that matters, with what it is and what it means. */
export function Stat({
  label,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg bg-inset p-3">
      <p className="kicker">{label}</p>
      <p className="text-2xl font-medium tabular-nums tracking-tight text-ink">{value}</p>
      {detail && <p className="text-xs text-muted">{detail}</p>}
    </div>
  );
}

export type Tone = 'good' | 'bad' | 'warn' | 'accent' | 'time' | 'faint';

const TONE: Record<Tone, string> = {
  good: 'bg-good',
  bad: 'bg-bad',
  warn: 'bg-warn',
  accent: 'bg-accent',
  time: 'bg-time',
  faint: 'bg-warn/40',
};

/**
 * A bar filled to `value` (0 to 1), with an optional marker. `label` says the same in a
 * sentence for screen readers: the bar is never the only way to read the number.
 */
export function Meter({
  value,
  tone = 'good',
  label,
  marker = false,
  size = 'md',
}: {
  value: number;
  tone?: Tone;
  label?: string;
  marker?: boolean;
  size?: 'sm' | 'md';
}) {
  const share = `${Math.round(Math.min(1, Math.max(0, value)) * 100)}%`;
  return (
    <div
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={`relative ${size === 'sm' ? 'h-1.5' : 'h-2'} rounded-full bg-ink/10`}
    >
      <span
        className={`absolute inset-y-0 left-0 rounded-full ${TONE[tone]}`}
        style={{ width: share }}
      />
      {marker && (
        <span
          className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-raised bg-ink"
          style={{ left: share }}
        />
      )}
    </div>
  );
}

/**
 * A rate game by game against where it started and where it should get to: a line with a dashed
 * `baseline` and a solid `target`. Lower is better. `label` says the same in a sentence, so the
 * chart is never the only way to read it; with fewer than two points it draws nothing.
 */
export function Trend({
  points,
  baseline,
  target,
  label,
}: {
  points: number[];
  baseline: number;
  target: number;
  label: string;
}) {
  if (points.length < 2) return null;
  const width = 160;
  const height = 40;
  const top = Math.max(baseline, ...points, 1) * 1.1;
  const y = (value: number): number => height - (Math.max(0, value) / top) * height;
  const x = (index: number): number => (index / (points.length - 1)) * width;
  const line = points
    .map((value, index) => `${x(index).toFixed(1)},${y(value).toFixed(1)}`)
    .join(' ');
  const last = points[points.length - 1];
  return (
    <svg
      role="img"
      aria-label={label}
      viewBox={`0 0 ${width} ${height}`}
      className="h-10 w-full max-w-[12rem] overflow-visible"
      preserveAspectRatio="none"
    >
      <line
        x1={0}
        x2={width}
        y1={y(baseline)}
        y2={y(baseline)}
        className="stroke-muted"
        strokeWidth={1}
        strokeDasharray="3 3"
      />
      <line
        x1={0}
        x2={width}
        y1={y(target)}
        y2={y(target)}
        className="stroke-good"
        strokeWidth={1}
      />
      <polyline
        points={line}
        fill="none"
        className="stroke-ink"
        strokeWidth={1.5}
        strokeLinejoin="round"
      />
      <circle
        cx={x(points.length - 1)}
        cy={y(last)}
        r={2.5}
        className={last <= target ? 'fill-good' : 'fill-ink'}
      />
    </svg>
  );
}

// --- Choosing --------------------------------------------------------------------------------

/** One choice among a few, as a row of chips (a radio group to assistive technology). */
export function ChipGroup<T extends string | number | undefined>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex w-fit max-w-full flex-wrap items-center rounded-3xl bg-inset px-1">
      {options.map((option) => (
        <button
          key={String(option.value ?? 'all')}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          onClick={() => onChange(option.value)}
          className="group flex min-h-11 items-center rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
        >
          {/* The whole 44px takes the tap; the pill drawn in it is smaller. */}
          <span
            className={`rounded-full px-3.5 py-1.5 text-sm font-medium motion-safe:transition-colors motion-safe:duration-150 ${
              value === option.value
                ? 'bg-raised text-accent shadow-card'
                : 'text-muted group-hover:text-ink'
            }`}
          >
            {option.label}
          </span>
        </button>
      ))}
    </div>
  );
}

// --- Disclosure ------------------------------------------------------------------------------

/** More detail, folded away behind a summary that says what is inside. */
export function Disclosure({
  summary,
  children,
  id,
  defaultOpen = false,
}: {
  summary: ReactNode;
  children: ReactNode;
  id?: string;
  defaultOpen?: boolean;
}) {
  return (
    <details id={id} open={defaultOpen} className="group">
      <summary className="cursor-pointer select-none rounded py-1 text-sm text-ink-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
        {summary}
      </summary>
      <div className="pt-1">{children}</div>
    </details>
  );
}

// --- Sheet -----------------------------------------------------------------------------------

// A second sheet (for example, help over an editor) owns the keyboard until it closes.
const openSheets: HTMLElement[] = [];

function tabStops(dialog: HTMLElement) {
  // Re-read on Tab: editing can add fields, hide sections or disable the last button.
  const controls = dialog.querySelectorAll<HTMLElement>(
    'a[href], summary, button, input, select, textarea, [tabindex], [contenteditable="true"]',
  );
  return Array.from(controls).filter((element) =>
    element.tabIndex >= 0 && !element.matches(':disabled, input[type=hidden]') &&
    !element.closest('[hidden], [inert]') && element.getClientRects().length > 0 &&
    getComputedStyle(element).visibility === 'visible',
  );
}

/**
 * A panel over the screen for help or a short task: a dialog with a title, closed by its
 * button, Escape, or a click outside. Tab stays inside until focus returns to the opener.
 */
export function Sheet({
  title,
  open,
  onClose,
  children,
}: {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const titleId = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  // Inline callbacks change as the user types. Do not refocus Close on each render.
  const latestClose = useRef(onClose);
  useEffect(() => { latestClose.current = onClose; }, [onClose]);
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    const previous = document.activeElement;
    openSheets.push(dialog);
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent): void => {
      if (event.defaultPrevented || event.isComposing || openSheets[openSheets.length - 1] !== dialog) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        latestClose.current();
      }
      if (event.key !== 'Tab') return;
      const stops = tabStops(dialog);
      const first = stops[0];
      const last = stops[stops.length - 1];
      const active = document.activeElement;
      if (!dialog.contains(active) || active === (event.shiftKey ? first : last)) {
        event.preventDefault();
        (event.shiftKey ? last : first)?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      const index = openSheets.indexOf(dialog);
      openSheets.splice(index, 1);
      if (index === openSheets.length && previous instanceof HTMLElement && previous.isConnected) {
        previous.focus();
      }
    };
  }, [open]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-end bg-[rgb(0_0_0/0.45)] sm:items-stretch sm:p-3" onClick={onClose}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(event) => event.stopPropagation()}
        className="flex max-h-[88%] w-full flex-col gap-4 overflow-y-auto rounded-t-2xl bg-raised p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] shadow-float sm:max-h-none sm:max-w-md sm:rounded-2xl"
      >
        <div className="flex items-center justify-between gap-3">
          <h2 id={titleId} className="section-title">
            {title}
          </h2>
          <button ref={closeRef} type="button" className="btn btn-quiet -mr-2 min-h-11" onClick={onClose}>
            {t('Close')}
          </button>
        </div>
        <div className="flex flex-col gap-3 text-sm text-ink-soft">{children}</div>
      </div>
    </div>
  );
}

// --- The shell -------------------------------------------------------------------------------

/** One place in the app: a tab, with where it lives. */
export interface TabItem<T extends string> {
  id: T;
  label: string;
  href: string;
  icon?: ReactNode;
}

/**
 * The app's places, always in reach: a bar along the bottom on a phone, a rail down the side
 * on a wider screen. Each tab is a link (it has an address), the current one marked as the
 * page; `action` is the one button that is not a place (Play).
 */
export function TabBar<T extends string>({
  tabs,
  current,
  onSelect,
  action,
}: {
  tabs: TabItem<T>[];
  current: T | null;
  onSelect: (tab: T) => void;
  action?: ReactNode;
}) {
  return (
    <nav
      aria-label={t('Sections')}
      className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-raised pb-[env(safe-area-inset-bottom)] md:inset-y-0 md:left-0 md:right-auto md:w-20 md:border-r md:border-t-0 md:pb-0 md:pt-4"
    >
      <ul className="mx-auto flex h-16 max-w-xl items-stretch justify-around md:h-auto md:flex-col md:justify-start md:gap-2">
        {tabs.map((tab) => {
          const here = tab.id === current;
          return (
            <li key={tab.id} className="flex flex-1 md:flex-none">
              <a
                href={tab.href}
                aria-current={here ? 'page' : undefined}
                onClick={(event) => {
                  // A plain click stays in the app; a modified one opens a new tab as links do.
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0)
                    return;
                  event.preventDefault();
                  onSelect(tab.id);
                }}
                className={`flex min-h-11 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg text-xs focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent md:py-2 ${
                  here ? 'font-semibold text-accent' : 'text-muted hover:text-ink'
                }`}
              >
                {tab.icon && <span aria-hidden="true">{tab.icon}</span>}
                {tab.label}
              </a>
            </li>
          );
        })}
        {action && (
          <li className="flex flex-1 items-center justify-center md:flex-none">{action}</li>
        )}
      </ul>
    </nav>
  );
}

/**
 * What the player was doing, one tap from going back to it: "Game review · move 23". Sits
 * just above the tab bar; says nothing when there is nothing to resume.
 */
export function ContinueBar({
  label,
  detail,
  onResume,
  onDismiss,
}: {
  label: string;
  detail?: string;
  onResume: () => void;
  onDismiss: () => void;
}) {
  return (
    <aside
      aria-label={t('Continue')}
      className="fixed inset-x-2 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-30 mx-auto flex max-w-xl items-center gap-3 rounded-full border border-line bg-raised px-4 py-2 shadow-float md:bottom-4 md:left-24"
    >
      <p className="min-w-0 flex-1 truncate text-sm text-ink">
        {label}
        {detail && <span className="text-muted"> · {detail}</span>}
      </p>
      <Button variant="primary" size="sm" onClick={onResume}>
        {t('Resume')}
      </Button>
      <Button variant="quiet" size="sm" onClick={onDismiss} aria-label={t('Not now: {label}', { label })}>
        {t('Not now')}
      </Button>
    </aside>
  );
}

/**
 * A row of cards to browse sideways: a heading, an optional "See all", and the cards as a
 * real list (so a screen reader hears "list, 6 items"). A row on every screen, scrolling
 * sideways and snapping card by card, so a shelf stays one shelf tall.
 */
export function Shelf({
  title,
  note,
  action,
  children,
}: {
  title: string;
  note?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  const row = useRef<HTMLUListElement>(null);
  // Where the row stands, so the arrows show only when it overflows and rest at its ends.
  const [ends, setEnds] = useState({ start: true, end: true });

  useEffect(() => {
    const list = row.current;
    if (!list) return;
    const measure = (): void => {
      const start = list.scrollLeft <= 1;
      const end = list.scrollLeft + list.clientWidth >= list.scrollWidth - 1;
      setEnds((before) => (before.start === start && before.end === end ? before : { start, end }));
    };
    measure();
    list.addEventListener('scroll', measure, { passive: true });
    window.addEventListener('resize', measure);
    return () => {
      list.removeEventListener('scroll', measure);
      window.removeEventListener('resize', measure);
    };
  }, [children]);

  // One screen of cards at a time, keeping a sliver of the last one for context.
  const step = (direction: 1 | -1): void => {
    const list = row.current;
    if (!list) return;
    list.scrollBy?.({ left: direction * list.clientWidth * 0.9, behavior: 'smooth' });
  };
  const arrow =
    'flex h-11 w-11 items-center justify-center rounded-full text-lg text-ink ring-1 ring-line hover:bg-inset disabled:opacity-30 disabled:hover:bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent';

  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <h2 id={id} className="section-title-sm">
          {title}
        </h2>
        <div className="flex items-center gap-2">
          {action}
          {!(ends.start && ends.end) && (
            <>
              <button
                type="button"
                className={arrow}
                aria-label={t('Earlier in {title}', { title })}
                disabled={ends.start}
                onClick={() => step(-1)}
              >
                <span aria-hidden="true">‹</span>
              </button>
              <button
                type="button"
                className={arrow}
                aria-label={t('More in {title}', { title })}
                disabled={ends.end}
                onClick={() => step(1)}
              >
                <span aria-hidden="true">›</span>
              </button>
            </>
          )}
        </div>
      </div>
      {note && <Note>{note}</Note>}
      {/* `snap-proximity`, not `mandatory`: a card snaps into place when a swipe ends near
          one, and a page scroll that brushes the row is left alone. */}
      <ul
        ref={row}
        className="-mx-1 flex snap-x snap-proximity gap-3 overflow-x-auto scroll-smooth px-1 pb-2"
      >
        {children}
      </ul>
    </section>
  );
}

/** One card on a shelf: a title, a line about it, and the whole card is the button. */
export function ShelfCard({
  title,
  detail,
  meta,
  onOpen,
}: {
  title: string;
  detail?: string;
  meta?: string;
  onOpen: () => void;
}) {
  return (
    <li className="w-56 shrink-0 snap-start md:w-60">
      <button
        type="button"
        onClick={onOpen}
        className="flex h-full min-h-24 w-full flex-col items-start gap-1 rounded-xl bg-raised p-4 text-left shadow-card hover:bg-inset motion-safe:transition-colors motion-safe:duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
      >
        <span className="text-sm font-semibold text-ink">{title}</span>
        {detail && <span className="text-xs text-ink-soft">{detail}</span>}
        {meta && <span className="mt-auto text-xs text-muted">{meta}</span>}
      </button>
    </li>
  );
}
