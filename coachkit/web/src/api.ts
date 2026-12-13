/**
 * The coach's server routes (`/api/coach/...`) and what they answer, for any domain. The
 * requests go through the app's host (coachkit/host).
 *
 * @module coachkit/api
 */
import { coachHost } from "./host";

export function localTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";
  } catch {
    return "";
  }
}

function zoneQuery(): string {
  const zone = localTimeZone();
  return zone ? `?tz=${encodeURIComponent(zone)}` : "";
}

export interface CoachActivity {
  kind: string;
  label: string;
  detail: Record<string, unknown>;
}

export interface CoachBlock {
  id: string;
  state: "active" | "checking" | "closed" | "abandoned";
  skill: string;
  skill_label: string;
  hint: string;
  /** What the rate counts against when it is per chance, e.g. "forks you had"; else per unit. */
  chance?: string;
  starts_on: string;
  ends_on: string;
  days_left: number;
  baseline_rate: number;
  target_rate: number;
  current_rate: number | null;
  performances: number;
  needed: number;
  reviewed: number;
  clean: number;
  others?: number;
  counted?: string[];
  practice?: { done: number; total: number };
  result_rate: number | null;
  met: boolean;
  activities: CoachActivity[];
  /** The rates said as a reader would ("about 1 in 3 of the forks you had"). */
  words?: BlockWords;
  /** Each reviewed performance of the block, oldest first, with the rate over the last few. */
  trend?: TrendPoint[];
  /** Practice items of the skill retired by spaced repetition. */
  mastered?: number;
  /** Once the block is over: a miss before it and a chance taken during it. */
  before_after?: { before: TakenOrMissed; after: TakenOrMissed } | null;
}

export interface BlockWords {
  baseline: string | null;
  target: string | null;
  current: string | null;
  result: string | null;
}

export interface TrendPoint {
  ref: string;
  at: number | null;
  hits: number;
  chances: number | null;
  taken: number | null;
  clean: boolean;
  rate: number;
}

export interface TakenOrMissed {
  title: string;
  detail: Record<string, unknown>;
}

/** What the performance just finished did for the running block (`GET /api/coach/game`). */
export type GameVerdict =
  | { status: "none"; ref: string | null }
  | {
      status: "reviewing";
      ref: string | null;
      skill?: string;
      skill_label?: string;
    }
  | {
      status: "done";
      ref: string;
      skill: string;
      skill_label: string;
      chance: string;
      game: {
        hits: number;
        chances: number | null;
        taken: number | null;
        clean: boolean;
        taken_at: TakenOrMissed[];
      };
      block: {
        games: number;
        reviewed: number;
        needed: number;
        clean: number;
        rate: number | null;
        baseline_rate: number;
        target_rate: number;
        rate_words: string | null;
        baseline_words: string | null;
        target_words: string | null;
        mastered: number;
      };
      practice: { attempts: number; days: number } | null;
      /** The verdict in a sentence or two. */
      say: string[];
    };

/** Ask what the performance that ended at `since` (seconds) did for the block. */
export function fetchGameVerdict(
  since: number,
  signal?: AbortSignal,
): Promise<GameVerdict> {
  const zone = localTimeZone();
  const tz = zone ? `&tz=${encodeURIComponent(zone)}` : "";
  return coachHost().get<GameVerdict>(
    `/api/coach/game?since=${Math.floor(since)}${tz}`,
    signal,
  );
}

/** One day of the daily loop: steps finished and whether the goal was met. */
export interface CoachDayEntry {
  date: string;
  done: number;
  met: boolean;
}

/** Today's steps toward the daily goal, the streak, and the week behind it. */
export interface CoachDay {
  date: string;
  goal: number;
  goals: number[];
  done: number;
  met: boolean;
  streak: number;
  /** Missed days this week that would still keep the streak (one a week). */
  rest_left: number;
  /** Every recent day the goal was met (ISO dates): what a preseason's path lights. */
  met_days: string[];
  week: CoachDayEntry[];
}

export function fetchDay(signal?: AbortSignal): Promise<CoachDay> {
  return coachHost().get(`/api/coach/day${zoneQuery()}`, signal);
}

export function setDailyGoal(goal: number): Promise<CoachDay> {
  return coachHost().send("PUT", "/api/coach/day/goal", {
    goal,
    tz: localTimeZone() || null,
  });
}
