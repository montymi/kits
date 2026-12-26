# coachkit (frontend)

The coach's screens and client for any domain: the browser half of `montymi-coachkit`. A
language app installs this package and the design kit (`@montymi/designkit`) and gets the coach's daily plan,
its verdicts, its trends and its reminder in its own words.

It imports React, `@montymi/designkit` and itself, nothing else, and names no palette
shade and none of an app's tokens. `tests/kit.test.ts` fails if that changes.

## The pieces

| File                                 | For                                                                                                                                               |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `host.ts`                            | `connectCoach(host)`: how coachkit reaches the server and what the app calls its things (`CoachWords`). `counted(n, one, many)`                   |
| `api.ts`                             | The coach's routes and their answers: `fetchDay`, `setDailyGoal`, `fetchGameVerdict`, `CoachBlock`, `CoachDay`, `GameVerdict`, `localTimeZone`    |
| `DayCard.tsx`                        | Today's plan: the week as a count, the day's steps (`PlanItem`), the daily goal (`DailyGoalSetting`), a running block as a path (`PreseasonPath`) |
| `BlockVerdict.tsx`                   | What the performance just finished did for the running block, asking again while it is reviewed                                                   |
| `TrendLine.tsx`                      | One measure over time, with its sentence and a table for keyboard and screen readers                                                              |
| `ReminderSetting.tsx`, `reminder.ts` | The daily reminder: off until turned on, a time, quiet hours. Needs the app's service worker at `/sw.js`                                          |

## Connecting an app

Once, before anything renders (chess: `src/lib/coach.ts`, imported first by `main.tsx` and by the
test setup):

```ts
import { connectCoach } from './coachkit/host';

connectCoach({
  get: (path, signal) => api.get(path, signal), // the app's own fetch, with its session
  send: (method, path, body, signal) => api.send(method, path, body, signal),
  words: {
    app: 'Spanish',
    performance: 'conversation',
    performances: 'conversations',
    item: 'phrase',
    items: 'phrases',
    step: 'a phrase practised, a lesson, or a conversation finished.',
  },
});
```

The server answers at `/api/coach/...` with the shapes in `api.ts`. backend coachkit computes
them; the app's own router serves them, as `chess_ai/api/coach.py` does for chess. Sentences the
server writes (`say`, `words`) are already in the domain's words (backend `Nouns`).

## Languages

The coach's sentences go through designkit's `t` and `tn` (designkit 0.3 or later), so an app
translates them in its own catalog, beside its own words. Make `words` getters that call `t`:
they are read each time the coach speaks, and follow a change of language.

```ts
words: {
  get performance() { return t('conversation'); },
  // …
}
```

Sentences the server writes stay the app's to translate.

## Still in chess

Chess's screens around these (`TodayScreen`, `TrackScreen`, `NowCard`, `PracticeLead`) and
`lib/coachApi.ts`'s chess routes (the routine's questions, endings, habits, lessons, today's
plan with its pacing) have not moved yet: they mix the coach with puzzles, ratings and the
board. `lib/track.ts` still counts "per 100 moves". They move as a second app needs them.

## Where it lives

Here for now, beside `montymi-coachkit`. When coachkit moves to charon, this folder goes with
it and is vendored back the same way.
