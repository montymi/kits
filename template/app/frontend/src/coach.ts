/** coachkit's screens reach the server and the app's words through one host, connected once. */
import { connectCoach } from '@montymi/coachkit/host';

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`Request failed (${response.status}).`);
  return (await response.json()) as T;
}

export function connectReferenceCoach(): void {
  connectCoach({
    get: (path, signal) => fetch(path, { signal }).then((r) => json(r)),
    send: (method, path, body, signal) =>
      fetch(path, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
      }).then((r) => json(r)),
    words: {
      app: 'the reference app',
      performance: 'note',
      performances: 'notes',
      item: 'note',
      items: 'notes',
      step: 'a note written.',
    },
  });
}
