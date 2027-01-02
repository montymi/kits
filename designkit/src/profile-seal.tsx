/**
 * The profile icon every montymi app shows in its header: one round control, the same everywhere.
 *
 * A tap opens the app's own profile. A hold (or Shift+Enter) leaves for Styx home with the dial
 * open, where every app the member holds is one more tap away; when one of the member's TVs is on,
 * it first offers that the TV follow them (`../element/profile-seal.js`, shared with the element). Given the member's seal it draws
 * that; without one it is a plain person mark.
 *
 * The seal's forms, colours and marks are the lists Styx keeps (`GET /home/profile`); the homepage
 * draws the same paths in `styx/assets/profile.js`. Change them in both places.
 */
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type KeyboardEvent,
  type PointerEvent,
} from 'react';

import { findScreens, holdSeal, isFollowed, onFollowed } from '../element/profile-seal.js';
import { t } from './language';

export const SEAL_FORMS = ['round', 'square', 'diamond', 'shield'] as const;
export const SEAL_COLOURS = ['moss', 'ember', 'ink', 'iris', 'ochre', 'slate'] as const;
export const SEAL_MARKS = ['wave', 'horizon', 'compass', 'key', 'knot', 'crescent'] as const;

export interface Seal {
  form: (typeof SEAL_FORMS)[number];
  colour: (typeof SEAL_COLOURS)[number];
  mark: (typeof SEAL_MARKS)[number];
}

/** Where a hold goes unless the app says otherwise: Styx home, with the dial open. */
export const STYX_DIAL = 'https://styx.montymi.com/#dial';

// Bodies are drawn in a 120 box around (60, 60); marks in a 24 box.
const FORM: Record<Seal['form'], string> = {
  round: 'M60 20a40 40 0 1 0 0 80a40 40 0 1 0 0-80z',
  square:
    'M36 22h48a14 14 0 0 1 14 14v48a14 14 0 0 1-14 14H36a14 14 0 0 1-14-14V36a14 14 0 0 1 14-14z',
  diamond: 'M60 17l43 43-43 43-43-43z',
  shield: 'M24 24h72v36c0 22-16 36-36 42c-20-6-36-20-36-42z',
};
const MARK: Record<Seal['mark'], string> = {
  wave: 'M3 10q4.5-6 9 0t9 0M3 16q4.5-6 9 0t9 0',
  horizon: 'M3 15h18M7 15a5 5 0 0 1 10 0M6 19h12',
  compass: 'M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z',
  key: 'M8 12m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12h9M17 12v4M20.5 12v3',
  knot: 'M9 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0M15 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0',
  crescent: 'M15 4a8 8 0 1 0 5 13a6.5 6.5 0 0 1-5-13z',
};
// The seal's own colours: the member chose one, so it is the same in every app and theme.
const COLOUR: Record<Seal['colour'], [body: string, mark: string]> = {
  moss: ['#1e4a36', '#f2eee5'],
  ember: ['#b83a22', '#f2eee5'],
  ink: ['#23261f', '#f2eee5'],
  iris: ['#4f4480', '#f2eee5'],
  ochre: ['#c18a2b', '#161814'],
  slate: ['#4d6470', '#f2eee5'],
};

/** A seal from anything (a stored value, a server's answer), or null when it is not one. */
export function cleanSeal(raw: unknown): Seal | null {
  if (!raw || typeof raw !== 'object') return null;
  const { form, colour, mark } = raw as Record<string, unknown>;
  const within = <T extends string>(list: readonly T[], value: unknown): value is T =>
    (list as readonly unknown[]).includes(value);
  return within(SEAL_FORMS, form) && within(SEAL_COLOURS, colour) && within(SEAL_MARKS, mark)
    ? { form, colour, mark }
    : null;
}

/** A short tick when a hold lands, on phones that can (not iPhones), unless less motion is asked for. */
function buzz(): void {
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
  navigator.vibrate?.(18);
}

export function ProfileSeal({
  seal,
  onProfile,
  onHome,
  home = STYX_DIAL,
  label,
  size = 36,
  holdMs = 450,
  className = '',
}: {
  /** The member's seal, when the app has it. Without one a person mark is drawn. */
  seal?: Seal | null;
  /** A tap: open this app's profile. */
  onProfile: () => void;
  /** A hold: by default the browser goes to `home`. */
  onHome?: () => void;
  home?: string;
  /** What the control is called; "Your profile" unless the app has better words. */
  label?: string;
  /** Its width and height in px. Keep 44 or more where it is the only target near a finger. */
  size?: number;
  holdMs?: number;
  className?: string;
}) {
  const [holding, setHolding] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const held = useRef(false);
  useEffect(() => () => clearTimeout(timer.current), []);

  const button = useRef<HTMLButtonElement>(null);
  const followed = useSyncExternalStore(onFollowed, isFollowed, () => false);
  const leave = (): void => {
    if (onHome) onHome();
    else window.location.assign(home);
  };
  const goHome = (): void => {
    if (!button.current) return leave();
    void holdSeal(button.current, leave, {
      title: t('Your TVs'),
      ready: t('Ready'),
      opening: t('Opening…'),
      following: t('Following you. Tap to stop.'),
      failed: t('It did not open. Try again.'),
      apps: t('All your apps'),
    });
  };
  const release = (): void => {
    clearTimeout(timer.current);
    setHolding(false);
  };
  const press = (event: PointerEvent<HTMLButtonElement>): void => {
    if (event.button > 0) return;
    held.current = false;
    setHolding(true);
    timer.current = setTimeout(() => {
      held.current = true;
      setHolding(false);
      buzz();
      goHome();
    }, holdMs);
    void findScreens(); // so the answer is here when the hold lands
  };
  const key = (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (event.key !== 'Enter' || !event.shiftKey) return;
    event.preventDefault();
    goHome();
  };

  const name = label ?? t('Your profile');
  const colours = seal ? COLOUR[seal.colour] : null;
  return (
    <button
      ref={button}
      type="button"
      aria-label={name}
      aria-keyshortcuts="Shift+Enter"
      title={t('{name}. Hold to open your apps.', { name })}
      className={`relative inline-grid shrink-0 touch-none select-none place-items-center rounded-full text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
        seal ? '' : 'ring-1 ring-line-strong'
      } ${className}`.trim()}
      style={{ width: size, height: size, WebkitTouchCallout: 'none' }}
      onPointerDown={press}
      onPointerUp={release}
      onPointerLeave={release}
      onPointerCancel={release}
      onContextMenu={(event) => {
        if (held.current || holding) event.preventDefault();
      }}
      onKeyDown={key}
      onClick={() => {
        if (held.current) held.current = false;
        else onProfile();
      }}
    >
      {seal && colours ? (
        <svg viewBox="14 14 92 92" width="100%" height="100%" aria-hidden="true">
          <path d={FORM[seal.form]} fill={colours[0]} />
          <path
            d={MARK[seal.mark]}
            transform="translate(36 36) scale(2)"
            fill="none"
            stroke={colours[1]}
            strokeWidth={1.6}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      ) : (
        <svg
          viewBox="0 0 24 24"
          width="62%"
          height="62%"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.7}
          strokeLinecap="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="8" r="4" />
          <path d="M4.5 21a7.5 7 0 0 1 15 0" />
        </svg>
      )}
      {followed && (
        <span
          aria-hidden="true"
          className="absolute -bottom-px -right-px h-[28%] w-[28%] rounded-full"
          style={{ background: '#1e4a36', boxShadow: '0 0 0 2px #f2eee5' }}
        />
      )}
      {/* The hold, drawn: a ring that closes as the press is kept. */}
      <svg
        viewBox="0 0 120 120"
        className="pointer-events-none absolute -inset-1 -rotate-90 text-accent"
        aria-hidden="true"
      >
        <circle
          cx="60"
          cy="60"
          r="57"
          fill="none"
          stroke="currentColor"
          strokeWidth={5}
          strokeLinecap="round"
          pathLength={1}
          strokeDasharray={1}
          style={{
            strokeDashoffset: holding ? 0 : 1,
            opacity: holding ? 1 : 0,
            transition: holding ? `stroke-dashoffset ${holdMs}ms linear` : 'none',
          }}
        />
      </svg>
    </button>
  );
}
