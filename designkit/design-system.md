# Design system

Designkit also ships the reusable site configurator at `@montymi/designkit/configurator`.
Its controlled API, portable token schema and host adapters are documented in [README.md](README.md#reusable-configurator).
The original component token interface below remains supported.

One source for how the app looks and speaks. Screens are built from it; they do not decide
colours, sizes or wording conventions for themselves.

## Tokens

The values come from the montymi design system
(https://claude.ai/artifact/E6uqkvc3ZR69xz8wdtE9bJ): its Board (dark) theme, Newsreader for
screen titles, IBM Plex Sans for the UI, IBM Plex Mono for numbers (`tabular-nums`) and
`kicker` labels, round shapes and soft edges (see [Shape](#shape)). The palette hues screens still name directly (`violet`, `emerald`, `red`, `amber`,
`sky`...) are folded onto the system's colors in `tailwind.config.js`, so no screen shows a hue
the system does not have.

Defined once in `frontend/src/ui/tokens.css` (`:root`, as RGB so opacity modifiers work, with
the page's base, the type classes and the buttons) and named in
`frontend/src/ui/tailwind-preset.js`. Use the names, never palette shades. Chess's
`styles/index.css` imports the tokens first; its `tailwind.config.js` adds the preset, then its
own tokens (the board squares, `panel`, `text-secondary`, `max-w-board`) and the folded palette.

### In another app

`src/ui` is the design system as a kit another app can take: `index.tsx` (the components),
`tokens.css` and `tailwind-preset.js`. It imports only React and names no app. To use it: copy
the folder, `@import` its `tokens.css` before your `@tailwind` directives, add
`presets: [designSystem]` to your Tailwind config, and load Newsreader, IBM Plex Sans and IBM
Plex Mono on the page. Nothing else from chess comes with it: no palette ramps, no `panel`. A
screen that works in chess with only the semantic names works there too.

| Token | Class examples | For |
|-------|----------------|-----|
| `surface` | `bg-surface` | the page |
| `raised` | `bg-raised` | cards on the page |
| `inset` | `bg-inset` | wells inside a card (stats, inputs) |
| `line` | `border-line`, `ring-line` | borders and rules (rule) |
| `line-strong` | `ring-line-strong` | the edge of anything you type into or click (rule-strong) |
| `ink` | `text-ink`, `bg-ink/10` | body text; faint fills at low opacity |
| `ink-soft` | `text-ink-soft` | secondary emphasis |
| `muted` | `text-muted` | notes, labels, captions (AA on `raised`) |
| `accent` | `bg-accent`, `text-accent` | the one call to action per view (pitch) |
| `on-accent` | `text-on-accent` | text on an accent fill (on-pitch) |
| `good` / `bad` / `warn` | `bg-good`, `text-bad`, `bg-warn` | progress and wins (pitch) / losses, errors and the coach's red pen (markup) / costs and mistakes (highlight) |
| `time` | `bg-time` | anything about the clock (slate) |

## Shape

Nothing on a screen is a hard box. What you press is a pill, what holds something is a rounded
card, and the bigger a thing is the rounder it is.

| Class | Size | For |
|-------|------|-----|
| `rounded-sm` | 6px | badges, inline code |
| `rounded` | 8px | small things inside a well |
| `rounded-md`, `rounded-lg` | 12px | wells, `.field`, an icon's tile |
| `rounded-xl` | 18px | a `Card`, or a row inside a larger card |
| `rounded-2xl` | 24px | a `Sheet`, a list held in one card |
| `rounded-full` | pill | buttons, chips, avatars, dots, meters |

- **A thing inside a rounded thing is less round**: with 6px between them, `rounded-xl` sits in
  `rounded-2xl`.
- **Edges are soft.** `shadow-card` (a hairline and a short shadow) marks a surface resting on the
  page, in place of a border. `shadow-float` is for what floats above it.
- **Lines divide, they do not enclose.** `border-line` goes between a bar and the page, not around
  a group. Only a `.field` is outlined (`line-strong`), so its edge can be seen.
- **Buttons have a fill, not an outline.** `secondary` is a faint fill of ink; `primary` is accent.
- **Tables, boards and graph paper stay square.**

An app with its own light theme sets `--shadow-card` beside its colours: the kit's is for dark.

Type: `section-title` for a section's heading, `section-title-sm` for a heading inside one,
`text-sm` for reading, `text-xs` only for notes and labels.

## Components (`frontend/src/ui`)

| Component | Use |
|-----------|-----|
| `Button` | `variant="primary"` once per view; `secondary` and `quiet` for the rest |
| `.field` | the class for an input, textarea or select: 44px high, 16px type on a phone so iOS does not zoom, the select with its own arrow |
| `Card`, `Section` | a raised surface; a titled part of a screen with an optional line and action (such as a "?") |
| `Note`, `Eyebrow` | a muted note; a small uppercase label above what it names |
| `Stat` | a number that matters, with what it is and what it means |
| `Meter` | a bar filled to a share, with its sentence for screen readers |
| `Trend` | a rate game by game against a dashed start and a solid goal (lower is better), with its sentence for screen readers |
| `ChipGroup` | one choice among a few (a radio group), as a switch: the chosen chip is raised out of its well |
| `Disclosure` | detail folded away behind a summary that says what is inside |
| `Sheet` | help or a short task over the screen (a dialog; Escape and outside click close it): it rises from the bottom on a phone and sits at the side from `sm` |
| `TabBar` | the app's places: a bar along the bottom on a phone, a rail on a wider screen; tabs are links, the current one `aria-current="page"` |
| `Shelf`, `ShelfCard` | a row of cards to browse sideways, each card one button; the Library is made of these |
| `ContinueBar` | what the player left part-way, one tap from going back to it |
| `ProfileSeal` | the account control in every app's header: a tap opens the app's own profile, a hold (or Shift+Enter) returns to Styx home with the dial of apps open; draws the member's seal when given one |

## Keeping it

`frontend/src/tests/designRatchet.test.ts` counts palette shades outside `src/ui` and fails
if they grow; inside `src/ui` there must be none. `frontend/src/tests/kits.test.ts` holds `src/ui` and
`src/coachkit` to React alone (and, for the coach, the design system), with no palette shade
and none of chess's own tokens. Moving a screen onto the system lowers the
count: lower `CEILING` in that test to match. Screens move one at a time, most-seen first.

| Screen | On the system |
|--------|---------------|
| Progress (`TrackScreen`: Now, filters, the dashboard of `QueryTile`s, Over time, Patterns, Questions). Two columns from `lg`, one below; the filters stay open from `lg` | yes |
| The strip under a playable board (typed moves, pre-moves, notes) and a game's notes wherever it is looked at again (`BoardAssist`, `GameNotes`, `SavedNotes`) | yes |
| The coach in a game: the three questions before every move (`RoutinePanel`), the Coach drawer section, and the game-over verdict (`BlockVerdict`) | yes |
| The tower (`TowerScreen`, `TowerElevation`, `TowerResult`): your record, the test in hand with its stakes and last lesson, the tower drawn as an elevation on graph paper (each guardian a facade in `lib/towerArt`, built floors solid, floors ahead dashed, a guardian's sheet per floor, each floor's `Tests: …` habit, one line when a preseason is on the floor you stand on, and what the training bought after a pass), the floor's roster (`FloorRoster`: who else stands on your floor, live when you show, with the floor's chat and a Challenge button; an offer card with Accept and Not now; Report and Hide on each line others say; Watch on a climber in a test and a small board card with Stop watching; a switch to let others watch; an opt-in switch to be seen), the Rankers | yes |
| Today, Review, Play and Practice (`GameLobby`: two columns from `md`, one below), the rest | not yet |

## Voice

One coach, everywhere.

- **Places are nouns; actions are verbs.** The tabs are Home, Practice, Library and Progress; Play is the one action beside them. A screen is titled with its tab's name. "Practise" (the verb) is for buttons: "Practise these positions".
- **Second person, present tense, verb first.** "Practise these 12 positions", not "Positions available for practice".
- **Plain words for the player's own chess.** "Hanging pieces", "with forks", "in the middlegame"; never an internal id (`allowed-fork`) or a field name (`theme =`).
- **Rates as "1 in 120 moves"**, with which way is better said once ("fewer is better").
- **Never blame.** "You let 3 winning positions slip", not "You failed to convert".
- **Say how much a number rests on** when it is little: "few games so far".
- **The query language has no name on screen.** It is "Questions"; a built query is shown quietly "as a query".
