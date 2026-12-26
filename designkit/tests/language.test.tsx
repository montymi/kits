import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';

import {
  LanguagePicker,
  LanguageRoot,
  Sheet,
  connectLanguages,
  language,
  locale,
  rich,
  setLanguage,
  t,
  tn,
} from '../src';

const languages = [
  { code: 'en', name: 'English' },
  { code: 'es', name: 'Español' },
];
const es = {
  'Take back {move}': 'Deshacer {move}',
  Draw: 'Tablas',
  'Draw##verb': 'Dibujar',
  '{count} games': { one: '{count} partida', other: '{count} partidas' },
  'Read {guide} first.': 'Primero lee {guide}.',
};

const browser = (...tags: string[]) =>
  vi.spyOn(window.navigator, 'languages', 'get').mockReturnValue(tags);

beforeEach(() => {
  localStorage.clear();
  browser('en-US');
});
afterEach(async () => {
  vi.restoreAllMocks();
  await connectLanguages({ languages: [languages[0]], catalogs: {} });
});

describe('languages', () => {
  it('speaks English with nothing connected', () => {
    expect(t('Take back {move}', { move: 'Nf3' })).toBe('Take back Nf3');
    expect(tn(1, '{count} game', '{count} games')).toBe('1 game');
    expect(tn(0, '{count} game', '{count} games')).toBe('0 games');
  });

  it("starts in the browser's language, and says so on the page", async () => {
    browser('fr-FR', 'es-MX', 'en');
    await connectLanguages({ languages, catalogs: { es: () => Promise.resolve(es) } });
    expect(language()).toBe('es');
    expect(locale()).toBe('es-MX');
    expect(document.documentElement.lang).toBe('es');
    expect(t('Take back {move}', { move: 'Nf3' })).toBe('Deshacer Nf3');
  });

  it('keeps a choice over the browser', async () => {
    await connectLanguages({ languages, catalogs: { es } });
    expect(language()).toBe('en');
    await setLanguage('es');
    await connectLanguages({ languages, catalogs: { es } });
    expect(language()).toBe('es');
    expect(locale()).toBe('es');
  });

  it('counts, tells two meanings apart, and falls back to English', async () => {
    await connectLanguages({ languages, catalogs: { es } });
    await setLanguage('es');
    expect(tn(1, '{count} game', '{count} games')).toBe('1 partida');
    expect(tn(3, '{count} game', '{count} games')).toBe('3 partidas');
    expect(t('Draw')).toBe('Tablas');
    expect(t('Draw', undefined, 'verb')).toBe('Dibujar');
    expect(t('Not translated')).toBe('Not translated');
  });

  it('puts elements where the language wants them', async () => {
    await connectLanguages({ languages, catalogs: { es } });
    await setLanguage('es');
    render(<p>{rich('Read {guide} first.', { guide: <a href="/guide">esto</a> })}</p>);
    expect(screen.getByText(/Primero lee/)).toHaveTextContent('Primero lee esto.');
    expect(screen.getByRole('link')).toHaveTextContent('esto');
  });

  it('stays put when a catalog fails to load', async () => {
    const catalogs = { es: () => Promise.reject(new Error('offline')) };
    await connectLanguages({ languages, catalogs });
    await expect(setLanguage('es')).rejects.toThrow('offline');
    expect(language()).toBe('en');
    expect(localStorage.getItem('language')).toBeNull();
  });

  it('lets the last choice win when an earlier one loads late', async () => {
    let finish: (found: typeof es) => void = () => undefined;
    const slow = new Promise<typeof es>((resolve) => (finish = resolve));
    await connectLanguages({ languages, catalogs: { es: () => slow } });
    const first = setLanguage('es');
    await setLanguage('en');
    finish(es);
    await first;
    expect(language()).toBe('en');
    expect(localStorage.getItem('language')).toBe('en');
  });

  it('keeps the language in a cookie for the server, only when the app names one', async () => {
    await connectLanguages({ languages, catalogs: { es } });
    await setLanguage('es');
    expect(document.cookie).not.toContain('es');
    await connectLanguages({ languages, catalogs: { es }, cookie: 'app_language' });
    expect(document.cookie).toContain('app_language=es');
    await setLanguage('en');
    expect(document.cookie).toContain('app_language=en');
  });

  it('changes the page from the picker without losing its state', async () => {
    function Screen() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>open</button>
          <LanguagePicker />
          <Sheet title="x" open={open} onClose={() => setOpen(false)}>
            {t('Draw')}
          </Sheet>
        </>
      );
    }
    await connectLanguages({ languages, catalogs: { es } });
    render(<LanguageRoot>{() => <Screen />}</LanguageRoot>);
    await userEvent.click(screen.getByText('open'));
    await userEvent.click(screen.getByRole('radio', { name: 'Español' }));
    expect(await screen.findByText('Tablas')).toBeInTheDocument();
    // The kit's own words too.
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument();
    await act(() => setLanguage('en'));
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
  });
});
