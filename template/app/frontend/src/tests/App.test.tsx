import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { App } from '../App';

const WEEK = ['08', '09', '10', '11', '12', '13', '14'].map((d) => ({
  date: `2026-12-${d}`,
  done: 0,
  met: false,
}));

/** The API as the browser sees it, answered in memory. */
function api(me: object, notes: { id: string; body: string }[] = []) {
  const held = [...notes];
  let goal = 5;
  const day = () => ({
    date: '2026-12-14',
    goal,
    goals: [3, 5, 10],
    done: held.length,
    met: held.length >= goal,
    streak: 0,
    rest_left: 1,
    met_days: [],
    week: WEEK,
  });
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
      if (url === '/api/coach/day' || url.startsWith('/api/coach/day?')) return ok(day());
      if (url.startsWith('/api/coach/day/goal') && init?.method === 'PUT') {
        goal = JSON.parse(String(init.body)).goal;
        return ok(day());
      }
      return ok({}, 404);
    }),
  );
}

describe('the reference app, on the design kit', () => {
  it('offers a guest one way in, as the kit draws a primary action', async () => {
    api({ signed_in: false, can_sign_in: true, ended: null });
    render(<App />);

    const signIn = await screen.findByRole('link', { name: 'Sign in' });
    expect(signIn).toHaveClass('btn', 'btn-primary');
    expect(signIn).toHaveAttribute('href', '/api/auth/start?return_to=%2F');
  });

  it('shows a signed-in person their notes and takes a new one', async () => {
    api({ signed_in: true, can_sign_in: true, subject: 'ana', ended: null }, [
      { id: 'n1', body: 'first' },
    ]);
    render(<App />);

    expect(await screen.findByText('first')).toBeInTheDocument();
    expect(screen.getByLabelText('A new note')).toHaveClass('field', 'min-w-0');
    await userEvent.type(screen.getByLabelText('A new note'), 'second');
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));

    expect(await screen.findByText('second')).toBeInTheDocument();
    expect(screen.getByLabelText('A new note')).toHaveValue('');
  });

  it("shows the coach's day beside the notes, and lets the goal change", async () => {
    api({ signed_in: true, can_sign_in: true, subject: 'ana', ended: null }, [
      { id: 'n1', body: 'first' },
    ]);
    render(<App />);

    // coachkit's DayCard, in the design kit's tokens, fed by the app's own /api/coach/day
    expect(await screen.findByRole('heading', { name: 'Today’s plan' })).toBeInTheDocument();
    const opener = screen.getByRole('button', { name: 'Daily goal' });
    await userEvent.click(opener);
    expect(screen.getByRole('dialog', { name: 'Daily goal' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
    expect(screen.getByText(/A step is a note written/)).toBeInTheDocument();
    const three = screen.getByRole('radio', { name: '3 a day' });
    expect(screen.getByRole('radio', { name: '5 a day' })).toHaveAttribute('aria-checked', 'true');

    await userEvent.click(three);
    expect(await screen.findByRole('radio', { name: '3 a day' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(three).toHaveFocus();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
    expect(screen.getByText(/1 of 3 today/)).toBeVisible();
  });

  it('keeps the previous goal after a failed save and lets the person retry', async () => {
    api({ signed_in: true, can_sign_in: true, subject: 'ana', ended: null });
    render(<App />);
    await userEvent.click(await screen.findByRole('button', { name: 'Daily goal' }));
    const three = screen.getByRole('radio', { name: '3 a day' });
    vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'));
    await userEvent.click(three);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your goal could not be saved');
    expect(screen.getByRole('radio', { name: '5 a day' })).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(three);
    expect(three).toHaveAttribute('aria-checked', 'true');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says so when the server does not answer', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new Error('down'))));
    render(<App />);
    expect(await screen.findByText('The server did not answer.')).toBeInTheDocument();
  });
});
