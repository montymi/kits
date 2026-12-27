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
 * apps open. Attributes: `seal` (form-colour-mark), `me` (an address answering authkit's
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

/** Defines <profile-seal> once; does nothing where there is no page (a server render). */
export function defineProfileSeal() {
  if (typeof customElements === 'undefined' || customElements.get('profile-seal')) return;

  class ProfileSeal extends HTMLElement {
    static observedAttributes = ['seal', 'label'];
    #button = document.createElement('button');
    #timer = 0;
    #held = false;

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
          this.#go('#dial');
        }, HOLD_MS);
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
        this.#go('#dial');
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
      this.#release();
    }

    attributeChangedCallback() {
      this.#paint();
    }

    #release() {
      clearTimeout(this.#timer);
      this.#button.classList.remove('holding');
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
