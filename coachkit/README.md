# coachkit

A coach for any skill. An app gives it a **domain**, which knows what the learner did and what went
wrong. coachkit decides what to practise, when each item comes back, what today holds, and whether
a block of training worked. Chess is the first domain (`chess_ai.coach.domain.ChessDomain`). A
language app is the next.

It is a library of its own, beside authkit and langkit (see [Where it lives](#where-it-lives)).

Coachkit owns coaching: practice schedules, plans, evidence, reminders, and coaching screens.
[Designkit](../designkit/) owns the design system and reusable site configurator. Coaching
screens use Designkit's visual components; changing a site's palette or typography belongs to
Designkit, not the coaching engine.

## The pieces

| Module | For |
|---|---|
| `domain` | `Domain`, the protocol an app implements, and what it returns: `Performance`, `Review`, `Moment`, `Skill`, `Activity`, `LedSkill`, `Nouns` |
| `spacing` | `item_state(attempts)`: when a practice item comes back (1, 1, 3, 7, 21 days; retired after 5), derived from the attempt log alone |
| `store` | `CoachStore(connect)`, `SCHEMA["sqlite" \| "postgres"]`, `TABLES`, `sqlite_connect(path)` |
| `plan` | `today_plan`, `next_step`, `propose`, `start_block`, `advance`, `abandon_block`, `progress` |
| `evidence` | `game_verdict`: what one performance did for the running block, the trend, rates in words |
| `day` | `day_summary`: steps toward a daily goal, and a streak that forgives one missed day a week |
| `habits` | Answers to the in-the-moment questions the domain names |
| `lessons` | Finished lesson levels and the best result of each |
| `push`, `reminder` | The daily Web Push reminder: RFC 8291 encryption, VAPID, quiet hours, one a day |

Everything except `push` and `reminder` is **standard library only**. Those two need
`pyjwt[crypto]`, `httpx` and `anyio`. `tests/test_boundary.py` enforces both rules and fails if coachkit ever imports an app.

## A domain

```python
from coachkit.domain import Nouns, Performance, Review, Moment, Skill, Activity


class Spanish:
    id = "spanish"  # prefixes every item ref: "spanish:phrase:…"
    label = "Spanish"
    nouns = Nouns(turn="sentence", turns="sentences", performance="conversation", item="phrase")

    def performances(self, learner, *, since=None, refs=()): ...  # newest first
    def reviews(self, performances): ...  # {ref: Review(opportunities, moments, …)}
    def skills(self): ...  # {id: Skill(id, label, hint)}
    def activities(self, skill): ...  # what practising a skill looks like today
    def standing_items(self, refs): ...  # items to keep in rotation besides moments
    def pool_label(self, pool): ...
    def routines(self, performances, today, zone): ...
    def led_skill(self, learner): ...  # a skill some other part of the app is leading to, or None
    def pacing(self, performances): ...  # one timing habit worth practising, or None
```

The words the coach says come from `nouns`: "about once every 12 sentences" or
"Ser or estar: once this conversation." A rate is per turn (`Review.opportunities`) unless the
skill counts chances (`Skill.chance`, e.g. "forks you had").

`tests/test_coachkit_language.py` is that Spanish domain, run through the plan, a block,
a verdict and the day. It is the place to start for a new app.

## The store

The app owns its database. It creates coachkit's tables from `SCHEMA[dialect]` and hands the store
a `connect` callable with sqlite3's surface: `with connect() as conn: conn.execute(sql, params);
conn.commit()`, `?` placeholders, rows read by column name. This is the same surface langkit's
`SQLKeys.of_connections` takes. Chess passes its own driver's `connection`. A small app can use
`sqlite_connect(path)`, which also creates the tables.

No comment in `SCHEMA` may hold a semicolon, because PostgreSQL drivers split a schema on every one.

## Still shaped by chess

These names are on the wire to chess's frontend, so they stay as they are until a second app
needs them changed:

- `next_step` answers `"puzzles"` for fresh practice and `"clock"` for the pacing habit. It also
  answers `"finish"` when a slipped moment's `detail` names a `provider` and an `id`.
- `LedSkill.floor`/`name` and the proposal's `led_by: {floor, guardian, reason}` come from chess's
  tower. To another app they mean "the level it stands at" and "who leads there".
- `Block.floor` (column `floor`) is the same level, kept with the block.
- Wire keys such as `game`/`games` in a verdict mean "performance(s)".
- `Performance.outcome` is `win | loss | draw | none`. A domain without results uses `none`.

## Where it lives

This directory of the `kits` repository is the source. Package `montymi-coachkit` (Python,
imported as `coachkit`) and its browser half `@montymi/coachkit` ([web/](web/)) are released
together under one version, so the server and the screens never disagree about the wire. Install a
release by URL with its hash (see the [repository README](../README.md#installing)).
