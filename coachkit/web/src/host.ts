/**
 * The app coachkit runs in: how it reaches the server, and what the app calls its things.
 *
 * An app calls {@link connectCoach} once at startup (and in its test setup), before any
 * coachkit screen renders. coachkit never imports the app; everything it needs comes
 * through here.
 *
 * @module coachkit/host
 */

/**
 * The words the coach's copy uses, in the app's own terms and the reader's language: an app in
 * several languages gives getters, so each read answers in the current one. The coach's own
 * sentences go through `t` from @montymi/designkit, so the app's catalog translates them whole,
 * with the gender and article its nouns need.
 */
export interface CoachWords {
  /** The app's name as a person sees it on their device ("Chess"). */
  app: string;
  /** One performance and several: "game", "games" (a language app: "conversation"). */
  performance: string;
  performances: string;
  /** One practice item and several: "position", "positions" ("phrase", "phrases"). */
  item: string;
  items: string;
  /** What counts as a step toward the daily goal, after "A step is ". */
  step: string;
}

export type Method = "PUT" | "POST" | "DELETE";

export interface CoachHost {
  /** GET a path and decode its JSON; rejects when it fails. */
  get<T>(path: string, signal?: AbortSignal): Promise<T>;
  /** Send JSON with a method and decode the JSON answer; rejects with a sentence to show. */
  send<T>(
    method: Method,
    path: string,
    body?: unknown,
    signal?: AbortSignal,
  ): Promise<T>;
  words: CoachWords;
}

async function json<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body?.detail) message = body.detail;
    } catch {
      // Not JSON: keep the plain message.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

/** Plain same-origin fetch, until the app connects its own. */
const fallback: CoachHost = {
  get: (path, signal) => fetch(path, { signal }).then((r) => json(r)),
  send: (method, path, body, signal) =>
    fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    }).then((r) => json(r)),
  words: {
    app: "this app",
    performance: "session",
    performances: "sessions",
    item: "item",
    items: "items",
    step: "something practised or played to the end.",
  },
};

let host: CoachHost = fallback;

export function connectCoach(next: CoachHost): void {
  host = next;
}

export function coachHost(): CoachHost {
  return host;
}

/** The app's words (see {@link CoachWords}). */
export function words(): CoachWords {
  return host.words;
}

/** "1 game", "3 games": a count with the noun that fits it. */
export function counted(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}
