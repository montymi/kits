/**
 * Today's plan: the one list of things to do today, the days this week the goal was met, and
 * today's steps toward it. A step is something finished (the app says what: CoachWords.step).
 *
 * The week is a count, not a streak: a day missed takes nothing away, and nothing scolds.
 */
import { useState, type ReactNode } from "react";

import { ChipGroup, locale, t, tn } from "@montymi/designkit";
import type { CoachBlock, CoachDay } from "./api";
import { words } from "./host";

const WEEKDAY = (iso: string): string =>
  new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), {
    weekday: "narrow",
  });

/**
 * The week and the day in one line: "4 of 7 days this week · 3 of 5 today". A count of the
 * week, never a streak: a missed day lowers nothing that was already done, so nothing here
 * can be lost (the 2026-11-22 /game-masters and /bwilks reviews).
 */
function weekLine(day: CoachDay): string {
  const days = day.week.filter((entry) => entry.met).length;
  const today = day.met
    ? t("today’s {goal} done", { goal: day.goal })
    : t("{done} of {goal} today", {
        done: Math.min(day.done, day.goal),
        goal: day.goal,
      });
  // A week with nothing in it yet starts from today, not from a zero.
  if (days === 0) return today.charAt(0).toUpperCase() + today.slice(1);
  return t("{days} of {all} days this week · {today}", {
    days,
    all: day.week.length,
    today,
  });
}

/** The daily goal, chosen by the player: kept with the coach's settings, out of the plan. */
export function DailyGoalSetting({
  day,
  onGoal,
}: {
  day: CoachDay;
  onGoal: (goal: number) => Promise<void>;
}) {
  const [saving, setSaving] = useState(false);
  return (
    <div className="flex flex-col gap-2">
      <p>{t("Daily goal. A step is {step}", { step: words().step })}</p>
      <ChipGroup
        label={t("Steps a day")}
        value={day.goal}
        onChange={(goal) => {
          if (goal === undefined || goal === day.goal || saving) return;
          setSaving(true);
          void onGoal(goal).finally(() => setSaving(false));
        }}
        options={day.goals.map((goal) => ({
          value: goal,
          label: t("{goal} a day", { goal }),
        }))}
      />
    </div>
  );
}

/**
 * One thing in today's plan: a box ticked once it is done, what it is, a line of detail,
 * and the button that does it.
 */
export function PlanItem({
  title,
  detail,
  done = false,
  action,
}: {
  title: string;
  detail?: string;
  done?: boolean;
  action?: ReactNode;
}) {
  return (
    <li className="flex items-center gap-3 py-3">
      <span
        aria-hidden="true"
        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-sm border text-xs ${
          done ? "border-good bg-good text-on-accent" : "border-line-strong"
        }`}
      >
        {done ? "✓" : ""}
      </span>
      <div className="flex min-w-0 grow flex-col">
        <span className={`text-sm ${done ? "text-ink-soft" : "text-ink"}`}>
          {done && <span className="sr-only">{t("Done:")} </span>}
          {title}
        </span>
        {detail && <span className="text-xs text-muted">{detail}</span>}
      </div>
      {action && (
        <div className="flex shrink-0 items-center gap-1">{action}</div>
      )}
    </li>
  );
}

/**
 * Today's plan: the week's count when the daily loop has loaded, the week behind it, and the
 * day's things to do (`children`, a list of {@link PlanItem}s).
 */
export function DayCard({
  day,
  children,
}: {
  day: CoachDay | null;
  children?: ReactNode;
}) {
  return (
    <section
      aria-labelledby="today-plan"
      className="flex flex-col gap-4 rounded-md border border-line bg-raised p-5"
    >
      <div className="flex min-w-0 flex-col gap-0.5">
        <h2 id="today-plan" className="section-title">
          {day?.met ? t("Done for today") : t("Today’s plan")}
        </h2>
        {day && <p className="text-sm text-ink-soft">{weekLine(day)}</p>}
      </div>

      {day && (
        <ol
          aria-label={t("This week")}
          className="grid grid-cols-7 gap-1 text-center"
        >
          {day.week.map((entry) => {
            const today = entry.date === day.date;
            return (
              <li
                key={entry.date}
                className="flex flex-col items-center gap-1.5"
              >
                <span
                  className={`font-mono text-xs ${today ? "font-semibold text-ink" : "text-muted"}`}
                >
                  {WEEKDAY(entry.date)}
                </span>
                <span
                  aria-label={`${entry.date}: ${entry.met ? t("goal met") : tn(entry.done, "{count} step", "{count} steps")}`}
                  className={`h-2.5 w-2.5 rounded-full ${
                    entry.met
                      ? "bg-good"
                      : entry.done > 0
                        ? "bg-accent/50"
                        : "border border-line-strong"
                  } ${today ? "ring-2 ring-accent ring-offset-2 ring-offset-raised" : ""}`}
                />
              </li>
            );
          })}
        </ol>
      )}

      {children && (
        <ul
          aria-label={t("To do today")}
          className="flex flex-col divide-y divide-line border-y border-line"
        >
          {children}
        </ul>
      )}
    </section>
  );
}

/**
 * The running preseason as a path: one stop a day from its start to its end, lit on the
 * days the daily goal was met, today marked, and the goal waiting at the end.
 */
export function PreseasonPath({
  block,
  metDays,
  today,
  goalLine,
}: {
  block: CoachBlock;
  metDays: string[];
  today: string;
  goalLine: string;
}) {
  const days: string[] = [];
  for (
    let at = new Date(`${block.starts_on}T12:00:00Z`);
    at <= new Date(`${block.ends_on}T12:00:00Z`) && days.length < 42;
    at.setUTCDate(at.getUTCDate() + 1)
  ) {
    days.push(at.toISOString().slice(0, 10));
  }
  const met = new Set(metDays);
  const done = days.filter((day) => met.has(day)).length;

  return (
    <div className="flex flex-col gap-2">
      <ol
        aria-label={t(
          "The preseason, day by day: goal met on {done} of {all} days",
          { done, all: days.length },
        )}
        className="flex flex-wrap items-center gap-1.5"
      >
        {days.map((day) => (
          <li
            key={day}
            aria-hidden="true"
            className={`h-2.5 w-2.5 rounded-full ${
              met.has(day) ? "bg-good" : day < today ? "bg-ink/20" : "bg-ink/10"
            } ${day === today ? "ring-2 ring-accent ring-offset-2 ring-offset-surface" : ""}`}
          />
        ))}
      </ol>
      <p className="text-xs text-muted">{goalLine}</p>
    </div>
  );
}
