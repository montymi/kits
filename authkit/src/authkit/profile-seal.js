/**
 * <profile-seal>: designkit's ProfileSeal for a page that has no React or no design tokens.
 *
 * One plain file: import it, or copy it into the app and load it as a module. It needs no build,
 * and works under a Content-Security-Policy without 'unsafe-inline'.
 *
 *   <profile-seal seal="round-moss-wave"></profile-seal>
 *
 * A tap fires a cancelable `profile` event; unless a listener calls preventDefault(), the browser
 * goes to the member's profile on Styx. A hold, or Shift+Enter, goes to Styx home with the dial of
 * apps open; when one of the member's TVs is on, it first offers that the TV follow them. Attributes: `seal` (form-colour-mark), `me` (an address answering authkit's
 * /api/auth/me, read once for the seal), `label`, `styx` (another network's home).
 * Size and colour come from CSS: `font-size` (it is 2.25em wide), `color`, `--profile-seal-accent`.
 *
 * Its home is montymi/kits designkit/element/profile-seal.js; authkit carries the same bytes for
 * Python apps (a test holds them equal). Change it there and copy it over.
 */
const FORM = {
  round: 'M60 20a40 40 0 1 0 0 80a40 40 0 1 0 0-80z',
  square:
    'M36 22h48a14 14 0 0 1 14 14v48a14 14 0 0 1-14 14H36a14 14 0 0 1-14-14V36a14 14 0 0 1 14-14z',
  diamond: 'M60 17l43 43-43 43-43-43z',
  shield: 'M24 24h72v36c0 22-16 36-36 42c-20-6-36-20-36-42z',
};
const MARK = {
  wave: 'M3 10q4.5-6 9 0t9 0M3 16q4.5-6 9 0t9 0',
  horizon: 'M3 15h18M7 15a5 5 0 0 1 10 0M6 19h12',
  compass: 'M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z',
  key: 'M8 12m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0M12 12h9M17 12v4M20.5 12v3',
  knot: 'M9 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0M15 12m-5 0a5 5 0 1 0 10 0a5 5 0 1 0-10 0',
  crescent: 'M15 4a8 8 0 1 0 5 13a6.5 6.5 0 0 1-5-13z',
};
const COLOUR = {
  moss: ['#1e4a36', '#f2eee5'],
  ember: ['#b83a22', '#f2eee5'],
  ink: ['#23261f', '#f2eee5'],
  iris: ['#4f4480', '#f2eee5'],
  ochre: ['#c18a2b', '#161814'],
  slate: ['#4d6470', '#f2eee5'],
};
const HOLD_MS = 450;
const STYX = 'https://styx.montymi.com';
const CSS = `
:host { display: inline-block; vertical-align: middle; line-height: 0; color: inherit }
:host([hidden]) { display: none }
button {
  position: relative; display: grid; place-items: center; box-sizing: border-box;
  width: 2.25em; height: 2.25em; margin: 0; padding: 0; border: 0; border-radius: 50%;
  background: none; color: inherit; font: inherit; cursor: pointer;
  touch-action: none; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
  -webkit-tap-highlight-color: transparent;
}
button.plain { box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 35%, transparent) }
button:focus-visible { outline: 2px solid var(--profile-seal-accent, currentColor); outline-offset: 2px }
.face { width: 100%; height: 100% }
.plain .face { width: 62%; height: 62% }
.ring {
  position: absolute; inset: -4px; width: calc(100% + 8px); height: calc(100% + 8px);
  transform: rotate(-90deg); pointer-events: none; color: var(--profile-seal-accent, currentColor);
}
.ring circle { stroke-dasharray: 1; stroke-dashoffset: 1; opacity: 0 }
button.followed::after {
  content: ''; position: absolute; right: -1px; bottom: -1px; width: 28%; height: 28%; border-radius: 50%;
  background: #1e4a36; box-shadow: 0 0 0 2px #f2eee5;
}
.holding .ring circle { stroke-dashoffset: 0; opacity: 1; transition: stroke-dashoffset ${HOLD_MS}ms linear }
`;

function draw(name, attributes, ...children) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  el.append(...children);
  return el;
}

/** The three parts of `form-colour-mark`, or null when it is not a seal Styx offers. */
export function readSeal(text) {
  const [form, colour, mark, more] = String(text ?? '').split('-');
  const known = (list, name) => Object.hasOwn(list, name ?? '');
  return more === undefined && known(FORM, form) && known(COLOUR, colour) && known(MARK, mark)
    ? { form, colour, mark }
    : null;
}

function face(seal) {
  if (!seal) {
    return draw(
      'svg',
      {
        class: 'face', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
        'stroke-width': '1.7', 'stroke-linecap': 'round', 'aria-hidden': 'true',
      },
      draw('circle', { cx: 12, cy: 8, r: 4 }),
      draw('path', { d: 'M4.5 21a7.5 7 0 0 1 15 0' }),
    );
  }
  const [body, line] = COLOUR[seal.colour];
  return draw(
    'svg',
    { class: 'face', viewBox: '14 14 92 92', 'aria-hidden': 'true' },
    draw('path', { d: FORM[seal.form], fill: body }),
    draw('path', {
      d: MARK[seal.mark], transform: 'translate(36 36) scale(2)', fill: 'none', stroke: line,
      'stroke-width': '1.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
    }),
  );
}

/* The member's TVs. A hold asks Edge which of them are on; with none, it goes straight to the dial.
 * A TV that is chosen opens this page itself and follows the member from app to app: each app says
 * its address when that changes. Nothing is asked of Edge unless the button is pressed, or a TV is
 * already following (the cookie below, which says only that). */
const EDGE = 'https://edge.montymi.com/api/screens';
const FOLLOWED = 'styx_tv';
const WAIT_MS = 900; // how long after the hold the dial waits for Edge
const FRESH_MS = 20000;
let asked = null; // { at, answer: Promise }
let following = null; // the TV's target, or true until its name is known
let place = null; // an app's own address for what is on its screen
let told = '';
let soon = 0;
let watching = false;
const listeners = new Set();

const inNetwork = () =>
  typeof location !== 'undefined' && location.protocol === 'https:' &&
  location.hostname.endsWith('.montymi.com');

/** A plain-text body: the browser then sends it without asking first. */
async function edge(path, body) {
  const res = await fetch(EDGE + path, {
    method: body ? 'POST' : 'GET', credentials: 'include', cache: 'no-store',
    ...(body ? { body: JSON.stringify(body), keepalive: true } : {}),
  });
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}

function setFollowing(target) {
  if (inNetwork()) {
    document.cookie = `${FOLLOWED}=${target ? 1 : ''}; domain=.montymi.com; path=/; max-age=${target ? 7200 : 0}; secure; samesite=lax`;
  }
  if (target && !watching) watch();
  if (following === target) return;
  following = target;
  told = target ? told : '';
  for (const listener of listeners) listener();
}

/** Which TVs are on. Never throws: no Edge, no session and no TV are all "none". */
export function findScreens() {
  if (!inNetwork()) return Promise.resolve([]);
  if (asked && Date.now() - asked.at < FRESH_MS) return asked.answer;
  const answer = edge('').then((found) => {
    setFollowing(found.showing);
    return found.screens.filter((screen) => screen.on || screen.target === found.showing);
  }).catch(() => []);
  asked = { at: Date.now(), answer };
  return answer;
}

function tell() {
  clearTimeout(soon);
  if (!following) return;
  soon = setTimeout(async () => {
    const url = place ?? location.href;
    if (!following || document.visibilityState !== 'visible' || url === told) return;
    told = url;
    try {
      const now = await edge('/place', { url });
      setFollowing(now.showing);
    } catch (error) {
      // An address Edge will not show (400) leaves the TV where it is. Anything else is sent again.
      if (error.message !== '400' && told === url) told = '';
    }
  }, 120);
}

function watch() {
  watching = true;
  for (const name of ['pushState', 'replaceState']) {
    const own = history[name];
    history[name] = function (...args) {
      const done = own.apply(this, args);
      tell();
      return done;
    };
  }
  for (const type of ['popstate', 'hashchange', 'pageshow']) addEventListener(type, tell);
  document.addEventListener('visibilitychange', tell);
}

/** For an app whose address does not say what is on the screen: the address that does, or null. */
export function setScreenPlace(url) {
  place = url ? new URL(url, location.href).href : null;
  tell();
}

/** Whether a TV follows this browser; the listener hears each change. Returns its removal. */
export const isFollowed = () => Boolean(following);
export function onFollowed(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

async function show(target) {
  const url = place ?? location.href;
  const now = await edge('/show', { target, url });
  asked = null;
  told = url;
  setFollowing(now.showing);
  tell(); // the member may have moved while it opened
}

async function leave() {
  asked = null;
  setFollowing(null);
  await edge('/stop', {}).catch(() => {});
}

const WORDS = {
  title: 'Your TVs', ready: 'Ready', opening: 'Opening…', following: 'Following you. Tap to stop.',
  failed: 'It did not open. Try again.', apps: 'All your apps',
};
const PANEL_CSS = `
:host { all: initial; position: fixed; inset: 0; z-index: 2147483647; pointer-events: none }
.panel {
  position: absolute; box-sizing: border-box; width: min(17.5rem, calc(100vw - 16px)); padding: 6px;
  border-radius: 20px; background: #f2eee5; color: #23261f; pointer-events: auto;
  box-shadow: 0 0 0 1px rgb(35 38 31 / .12), 0 14px 40px rgb(0 0 0 / .32);
  font: 500 15px/1.25 system-ui, sans-serif;
}
button {
  display: flex; align-items: center; gap: 12px; box-sizing: border-box; width: 100%; min-height: 56px;
  margin: 0; padding: 8px 12px; border: 0; border-radius: 14px; background: none; color: inherit;
  font: inherit; text-align: start; cursor: pointer; -webkit-tap-highlight-color: transparent;
}
button:hover { background: rgb(35 38 31 / .07) }
button:focus-visible { outline: 2px solid #1e4a36; outline-offset: -2px }
button:disabled { cursor: default }
button.apps { min-height: 48px }
svg { flex: none; width: 32px; height: 32px }
small { display: block; margin-top: 2px; font-weight: 400; font-size: 13px; color: #55594e }
.on small { color: #1e4a36; font-weight: 500 }
@media (prefers-reduced-motion: no-preference) {
  .panel { animation: rise .16s ease-out }
  @keyframes rise { from { opacity: 0; transform: translateY(-6px) } }
}
`;

/** The TV on the ferry, Edge's own mark, and the wheel of apps. */
const ferry = () => {
  const line = (stroke, d, width) => draw('path', { d, fill: 'none', stroke, 'stroke-width': width, 'stroke-linecap': 'round' });
  return draw('svg', { viewBox: '0 0 128 128', 'aria-hidden': 'true' },
    line('#2a7556', 'M52 12l12 15 14-17', 5),
    draw('rect', { x: 28, y: 26, width: 72, height: 58, rx: 13, fill: '#2a7556' }),
    draw('rect', { x: 36, y: 34, width: 56, height: 42, rx: 8, fill: '#fff1d6' }),
    line('#1f2a24', 'M45 50q6-7 12 0M71 50q6-7 12 0M56 62q8 7 16 0', 5),
    draw('path', { d: 'M8 78h112q-5 27-26 27H34Q13 105 8 78Z', fill: '#e2572e' }),
    line('#7fc4a0', 'M10 114q9-8 18 0t18 0t18 0t18 0t18 0t18 0', 6));
};
const wheel = () => draw('svg', { viewBox: '0 0 32 32', fill: 'currentColor', 'aria-hidden': 'true' },
  ...[0, 1, 2, 3, 4, 5].map((i) => draw('circle', { cx: 16 + 9 * Math.sin((i * Math.PI) / 3), cy: 16 - 9 * Math.cos((i * Math.PI) / 3), r: 2.4 })));

let closePanel = null;

function openPanel(anchor, screens, goHome, words) {
  closePanel?.();
  const host = document.createElement('div');
  const root = host.attachShadow({ mode: 'open' });
  try {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(PANEL_CSS);
    root.adoptedStyleSheets = [sheet];
  } catch {
    const style = document.createElement('style');
    style.textContent = PANEL_CSS;
    root.append(style);
  }
  const panel = document.createElement('div');
  panel.className = 'panel';
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-label', words.title);
  root.append(panel);

  const close = () => {
    if (closePanel !== close) return;
    closePanel = null;
    host.remove();
    document.removeEventListener('pointerdown', outside, true);
    document.removeEventListener('keydown', key, true);
    anchor.focus?.({ preventScroll: true });
  };
  const outside = (event) => {
    if (!event.composedPath().includes(panel)) close();
  };
  const key = (event) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  };
  const row = (picture, name, note) => {
    const button = document.createElement('button');
    button.type = 'button';
    const text = document.createElement('span');
    text.append(name);
    const small = document.createElement('small');
    small.setAttribute('aria-live', 'polite'); // not role=status, which the button's name leaves out
    if (note) { small.textContent = note; text.append(small); }
    button.append(picture, text);
    panel.append(button);
    return { button, small };
  };
  for (const screen of screens) {
    const on = following === screen.target;
    const { button, small } = row(ferry(), screen.name, on ? words.following : words.ready);
    button.classList.toggle('on', on);
    button.addEventListener('click', async () => {
      if (on) { close(); void leave(); return; }
      button.disabled = true;
      small.textContent = words.opening;
      try {
        await show(screen.target);
        close();
      } catch {
        button.disabled = false;
        small.textContent = words.failed;
      }
    });
  }
  const apps = row(wheel(), words.apps);
  apps.button.className = 'apps';
  apps.button.addEventListener('click', () => { close(); goHome(); });

  document.body.append(host);
  const at = anchor.getBoundingClientRect();
  const { width, height } = panel.getBoundingClientRect();
  const left = Math.min(Math.max(8, at.left + at.width / 2 < innerWidth / 2 ? at.left : at.right - width), Math.max(8, innerWidth - width - 8));
  const below = at.bottom + 8;
  panel.style.left = `${left}px`;
  panel.style.top = `${below + height > innerHeight - 8 ? Math.max(8, at.top - 8 - height) : below}px`;
  closePanel = close;
  document.addEventListener('pointerdown', outside, true);
  document.addEventListener('keydown', key, true);
  panel.querySelector('button').focus({ preventScroll: true });
}

/** What a hold does: the member's TVs if any is on, or else straight to the dial. */
export async function holdSeal(anchor, goHome, words) {
  if (!inNetwork()) { goHome(); return; }
  const late = new Promise((done) => { setTimeout(done, WAIT_MS, []); });
  const screens = await Promise.race([findScreens(), late]);
  if (screens.length && anchor.isConnected) openPanel(anchor, screens, goHome, { ...WORDS, ...words });
  else goHome();
}

// A TV that follows the member goes on in the app they just came to.
if (inNetwork() && document.cookie.split('; ').includes(`${FOLLOWED}=1`)) {
  setFollowing(true);
  tell();
}

/** Defines <profile-seal> once; does nothing where there is no page (a server render). */
export function defineProfileSeal() {
  if (typeof customElements === 'undefined' || customElements.get('profile-seal')) return;

  class ProfileSeal extends HTMLElement {
    static observedAttributes = ['seal', 'label'];
    #button = document.createElement('button');
    #timer = 0;
    #held = false;
    #unhear = null;

    constructor() {
      super();
      const root = this.attachShadow({ mode: 'open' });
      try {
        const sheet = new CSSStyleSheet();
        sheet.replaceSync(CSS);
        root.adoptedStyleSheets = [sheet];
      } catch {
        // A browser (Safari before 16.4) without constructed stylesheets.
        const style = document.createElement('style');
        style.textContent = CSS;
        root.append(style);
      }
      const button = this.#button;
      button.type = 'button';
      button.setAttribute('aria-keyshortcuts', 'Shift+Enter');
      root.append(button);
      button.addEventListener('pointerdown', (event) => {
        if (event.button > 0) return;
        this.#held = false;
        button.classList.add('holding');
        this.#timer = setTimeout(() => {
          this.#release();
          this.#held = true;
          if (!matchMedia('(prefers-reduced-motion: reduce)').matches) navigator.vibrate?.(18);
          this.#hold();
        }, HOLD_MS);
        void findScreens(); // so the answer is here when the hold lands
      });
      for (const type of ['pointerup', 'pointerleave', 'pointercancel']) {
        button.addEventListener(type, () => this.#release());
      }
      button.addEventListener('contextmenu', (event) => {
        if (this.#held || button.classList.contains('holding')) event.preventDefault();
      });
      button.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter' || !event.shiftKey) return;
        event.preventDefault();
        this.#hold();
      });
      button.addEventListener('click', () => {
        if (this.#held) this.#held = false;
        else if (this.dispatchEvent(new CustomEvent('profile', { bubbles: true, cancelable: true }))) {
          this.#go('#profile');
        }
      });
      this.#paint();
    }

    connectedCallback() {
      this.#unhear = onFollowed(() => this.#paint());
      this.#paint();
      const me = this.getAttribute('me');
      if (!me || this.hasAttribute('seal')) return;
      fetch(me, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then((res) => (res.ok ? res.json() : null))
        .then((found) => {
          const { form, colour, mark } = found?.seal ?? {};
          if (form) this.setAttribute('seal', `${form}-${colour}-${mark}`);
        })
        .catch(() => { /* the person mark stays */ });
    }

    disconnectedCallback() {
      this.#unhear?.();
      this.#release();
    }

    attributeChangedCallback() {
      this.#paint();
    }

    #release() {
      clearTimeout(this.#timer);
      this.#button.classList.remove('holding');
    }

    #hold() {
      void holdSeal(this.#button, () => this.#go('#dial'));
    }

    /** `leave` fires first, so an app (or a test) can stop the navigation. */
    #go(hash) {
      const url = (this.getAttribute('styx') || STYX) + '/' + hash;
      const event = new CustomEvent('leave', { bubbles: true, cancelable: true, detail: { url } });
      if (this.dispatchEvent(event)) location.assign(url);
    }

    #paint() {
      const seal = readSeal(this.getAttribute('seal'));
      const label = this.getAttribute('label') || 'Your profile';
      this.#button.classList.toggle('plain', !seal);
      this.#button.classList.toggle('followed', isFollowed());
      this.#button.setAttribute('aria-label', label);
      this.#button.title = `${label}. Hold to open your apps.`;
      this.#button.replaceChildren(
        face(seal),
        draw(
          'svg',
          { class: 'ring', viewBox: '0 0 120 120', 'aria-hidden': 'true' },
          draw('circle', {
            cx: 60, cy: 60, r: 57, fill: 'none', stroke: 'currentColor', 'stroke-width': 5,
            'stroke-linecap': 'round', pathLength: 1,
          }),
        ),
      );
    }
  }
  customElements.define('profile-seal', ProfileSeal);
}

defineProfileSeal();
