/** The TVs a hold offers, and the TV that follows. Each test loads the file afresh, as a page does. */
type Seal = typeof import('../element/profile-seal.js');

const TV = { target: 'living-room-tv', name: 'Living room TV', on: true };
let answers: Record<string, unknown>;
let sent: [string, unknown][];
let refuse: string[];

const load = async (host = 'chef.montymi.com'): Promise<Seal> => {
  vi.resetModules();
  vi.stubGlobal('location', { protocol: 'https:', hostname: host, href: `https://${host}/recipes`, assign: vi.fn() });
  return import('../element/profile-seal.js');
};
const panel = () => [...document.body.children].map((el) => el.shadowRoot?.querySelector('.panel')).find(Boolean) as HTMLElement | undefined;
const rows = () => [...(panel()?.querySelectorAll('button') ?? [])];
const settle = () => vi.advanceTimersByTimeAsync(200);
const hold = async (seal: Seal) => {
  const anchor = document.createElement('button');
  document.body.append(anchor);
  const home = vi.fn();
  void seal.holdSeal(anchor, home);
  await settle();
  return home;
};

beforeEach(() => {
  vi.useFakeTimers();
  document.body.replaceChildren();
  answers = { '': { screens: [TV], showing: null }, '/show': { showing: TV.target }, '/place': { showing: TV.target }, '/stop': { showing: null } };
  sent = [];
  refuse = [];
  let cookie = '';
  Object.defineProperty(document, 'cookie', { configurable: true, get: () => cookie, set: (value: string) => { cookie = value.includes('max-age=0') ? '' : value.split(';')[0]; } });
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const path = url.replace('https://edge.montymi.com/api/screens', '');
    sent.push([path, init.body ? JSON.parse(String(init.body)) : null]);
    expect(init.credentials).toBe('include');
    expect(init.headers).toBeUndefined(); // no preflight
    return refuse.includes(path) ? { ok: false, status: 401 } : { ok: true, json: async () => answers[path] };
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('the TVs behind a hold', () => {
  it('goes straight to the dial when nothing is on, nobody is signed in, or it is another network', async () => {
    answers[''] = { screens: [{ ...TV, on: false }], showing: null };
    expect(await hold(await load())).toHaveBeenCalledTimes(1);
    refuse = [''];
    expect(await hold(await load())).toHaveBeenCalledTimes(1);
    sent = [];
    expect(await hold(await load('app.example.org'))).toHaveBeenCalledTimes(1);
    expect(sent).toEqual([]);
    expect(panel()).toBeUndefined();
  });

  it('does not keep the member waiting for Edge', async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    const home = await hold(await load());
    expect(home).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(800);
    expect(home).toHaveBeenCalledTimes(1);
  });

  it('offers the TV and the apps, and closes on Escape or a tap outside', async () => {
    const seal = await load();
    const home = await hold(seal);
    expect(home).not.toHaveBeenCalled();
    expect(rows().map((row) => row.textContent)).toEqual(['Living room TVReady', 'All your apps']);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(panel()).toBeUndefined();
    await hold(seal);
    document.body.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, composed: true }));
    expect(panel()).toBeUndefined();
    const again = await hold(seal);
    rows()[1].click();
    expect(again).toHaveBeenCalledTimes(1);
    expect(panel()).toBeUndefined();
  });

  it('follows from address to address once chosen, and stops when asked', async () => {
    const seal = await load();
    const heard = vi.fn();
    seal.onFollowed(heard);
    await hold(seal);
    rows()[0].click();
    await settle();
    expect(sent[sent.length - 1]).toEqual(['/show', { target: TV.target, url: 'https://chef.montymi.com/recipes' }]);
    expect(seal.isFollowed()).toBe(true);
    expect(heard).toHaveBeenCalled();
    expect(document.cookie).toBe('styx_tv=1');
    location.href = 'https://chef.montymi.com/recipes/7';
    history.pushState(null, '');
    history.replaceState(null, '');
    await settle();
    expect(sent[sent.length - 1]).toEqual(['/place', { url: 'https://chef.montymi.com/recipes/7' }]);
    expect(sent.filter(([path]) => path === '/place')).toHaveLength(1);
    seal.setScreenPlace('/board#x');
    await settle();
    expect(sent[sent.length - 1]).toEqual(['/place', { url: 'https://chef.montymi.com/board#x' }]);
    answers[''] = { screens: [TV], showing: TV.target };
    await hold(seal);
    expect(rows()[0].textContent).toContain('Tap to stop');
    rows()[0].click();
    await settle();
    expect(sent[sent.length - 1]).toEqual(['/stop', {}]);
    expect(seal.isFollowed()).toBe(false);
    expect(document.cookie).toBe('');
  });

  it('goes on in the next app, and ends there when the TV has moved on', async () => {
    document.cookie = 'styx_tv=1';
    const seal = await load('gym.montymi.com');
    expect(seal.isFollowed()).toBe(true);
    answers['/place'] = { showing: null };
    await settle();
    expect(sent).toEqual([['/place', { url: 'https://gym.montymi.com/recipes' }]]);
    expect(seal.isFollowed()).toBe(false);
  });

  it('asks nothing on a page nobody holds the button of', async () => {
    await load();
    history.pushState(null, '');
    await settle();
    expect(sent).toEqual([]);
  });

  it('says so when the TV does not open', async () => {
    refuse = ['/show'];
    const seal = await load();
    await hold(seal);
    rows()[0].click();
    await settle();
    expect(rows()[0].textContent).toContain('did not open');
    expect(rows()[0].disabled).toBe(false);
    expect(seal.isFollowed()).toBe(false);
  });
});
