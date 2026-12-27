/// <reference types="vite/client" />
import reactSource from '../src/profile-seal.tsx?raw';
// @ts-expect-error plain JavaScript, copied by apps with no build
import { readSeal } from '../element/profile-seal.js';
import elementSource from '../element/profile-seal.js?raw';

const make = (attributes: Record<string, string> = {}) => {
  const el = document.createElement('profile-seal');
  for (const [name, value] of Object.entries(attributes)) el.setAttribute(name, value);
  document.body.append(el);
  const went: string[] = [];
  el.addEventListener('leave', (event) => {
    event.preventDefault();
    went.push((event as CustomEvent<{ url: string }>).detail.url);
  });
  return { el, went, button: el.shadowRoot!.querySelector('button')! };
};
const pointer = (button: HTMLElement, type: string) =>
  button.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0 }));

describe('<profile-seal>', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    document.body.replaceChildren();
  });

  it('goes to the profile on Styx on a tap, unless the app opens its own', () => {
    const { el, went, button } = make();
    pointer(button, 'pointerdown');
    pointer(button, 'pointerup');
    button.click();
    expect(went).toEqual(['https://styx.montymi.com/#profile']);
    el.addEventListener('profile', (event) => event.preventDefault());
    button.click();
    expect(went).toHaveLength(1);
  });

  it('goes to the dial once on a hold, and not when let go early', () => {
    const { went, button } = make();
    pointer(button, 'pointerdown');
    vi.advanceTimersByTime(300);
    pointer(button, 'pointerleave');
    vi.advanceTimersByTime(1000);
    expect(went).toEqual([]);
    pointer(button, 'pointerdown');
    vi.advanceTimersByTime(450);
    pointer(button, 'pointerup');
    button.click();
    expect(went).toEqual(['https://styx.montymi.com/#dial']);
  });

  it('goes to the dial from the keyboard with Shift+Enter', () => {
    const { went, button } = make({ styx: 'https://home.example.org' });
    button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', shiftKey: true }));
    expect(went).toEqual(['https://home.example.org/#dial']);
  });

  it('draws a seal Styx offers and a person mark for anything else', () => {
    const { el, button } = make({ seal: 'shield-ember-key' });
    expect(button.querySelector('path[fill="#b83a22"]')).not.toBeNull();
    el.setAttribute('seal', 'shield-ember-"><img>');
    expect(button.classList.contains('plain')).toBe(true);
    for (const bad of [null, '', 'round', 'round-moss-wave-x', 'constructor-moss-wave']) {
      expect(readSeal(bad)).toBeNull();
    }
  });

  it('takes the seal from the app when given its address', async () => {
    const seal = { form: 'round', colour: 'iris', mark: 'knot' };
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ seal }) })));
    const { el } = make({ me: '/api/auth/me' });
    await vi.waitFor(() => expect(el.getAttribute('seal')).toBe('round-iris-knot'));
  });

  it('draws what the React component draws', () => {
    const drawn = (source: string) =>
      [...source.matchAll(/(\w{2,}):\s*(?:'(M[^']+)'|\[('#[^\]]+)\])/g)].map((m) => [m[1], m[2] ?? m[3]]);
    expect(drawn(elementSource)).toHaveLength(16);
    expect(drawn(elementSource)).toEqual(drawn(reactSource));
  });
});
