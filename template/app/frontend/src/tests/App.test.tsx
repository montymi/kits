import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { App } from '../App';

/** The API as the browser sees it, answered in memory. */
function api(me: object, notes: { id: string; body: string }[] = []) {
  const held = [...notes];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const ok = (body: unknown, status = 200) =>
        new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
      if (url === '/api/auth/me') return ok(me);
      if (url === '/api/notes' && init?.method === 'POST') {
        const made = { id: `n${held.length + 1}`, body: JSON.parse(String(init.body)).body };
        held.unshift(made);
        return ok(made, 201);
      }
      if (url === '/api/notes') return ok({ notes: held });
      return ok({}, 404);
    }),
  );
}

describe('the reference app, on the design kit', () => {
  it('offers a guest one way in, as the kit draws a primary action', async () => {
    api({ signed_in: false, can_sign_in: true, ended: null });
    render(<App />);

    const signIn = await screen.findByRole('button', { name: 'Sign in' });
    expect(signIn).toHaveClass('btn', 'btn-primary'); // designkit's Button, not a bare element
    expect(signIn.closest('a')).toHaveAttribute('href', '/api/auth/start?return_to=%2F');
  });

  it('shows a signed-in person their notes and takes a new one', async () => {
    api({ signed_in: true, can_sign_in: true, subject: 'ana', ended: null }, [
      { id: 'n1', body: 'first' },
    ]);
    render(<App />);

    expect(await screen.findByText('first')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('A new note'), 'second');
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));

    expect(await screen.findByText('second')).toBeInTheDocument();
    expect(screen.getByLabelText('A new note')).toHaveValue('');
  });

  it('says so when the server does not answer', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new Error('down'))));
    render(<App />);
    expect(await screen.findByText('The server did not answer.')).toBeInTheDocument();
  });
});
