/** The reference app's API, as the browser calls it: same origin, the session in a cookie. */

export interface Me {
  signed_in: boolean;
  can_sign_in: boolean;
  subject?: string;
  ended: string | null;
}

export interface Note {
  id: string;
  body: string;
}

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`Request failed (${response.status}).`);
  return (await response.json()) as T;
}

export const getMe = () => fetch('/api/auth/me').then((r) => json<Me>(r));
export const listNotes = () =>
  fetch('/api/notes')
    .then((r) => json<{ notes: Note[] }>(r))
    .then((r) => r.notes);
export const addNote = (body: string) =>
  fetch('/api/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ body }),
  }).then((r) => json<Note>(r));
export const signInUrl = (returnTo = '/') => `/api/auth/start?return_to=${encodeURIComponent(returnTo)}`;
