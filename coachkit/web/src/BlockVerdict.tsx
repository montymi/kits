/**
 * BlockVerdict — what the performance just finished did for the running block, on the screen
 * after it: the chances there were and the ones taken, the clean ones so far, the goal in words.
 *
 * A performance is reviewed after it ends; asking for the verdict sends it to the front of
 * the review queue (`GET /api/coach/game`). Until the review lands this says so and asks again
 * every few seconds, for a minute and a half at most, then falls back to `fallback`.
 *
 * @module coachkit/BlockVerdict
 */
import { useEffect, useState } from "react";

import { Eyebrow, Note, t } from "@montymi/designkit";
import { fetchGameVerdict, type GameVerdict } from "./api";
import { counted, words } from "./host";

/** How often to ask again while the review runs, and how many times. */
export const VERDICT_POLL_MS = 3000;
export const VERDICT_TRIES = 30;

interface BlockVerdictProps {
  /** When the performance ended, in seconds (the browser's clock). */
  since: number;
  /** Said instead when there is no verdict to give (the review never landed, or failed). */
  fallback?: string;
}

export function BlockVerdict({ since, fallback }: BlockVerdictProps) {
  const [verdict, setVerdict] = useState<GameVerdict | null>(null);
  const [gaveUp, setGaveUp] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let tries = 0;
    const ask = (): void => {
      tries += 1;
      fetchGameVerdict(since, controller.signal)
        .then((found) => {
          setVerdict(found);
          if (found.status !== "reviewing") return;
          if (tries >= VERDICT_TRIES) setGaveUp(true);
          else timer = setTimeout(ask, VERDICT_POLL_MS);
        })
        .catch(() => {
          if (!controller.signal.aborted) setGaveUp(true);
        });
    };
    ask();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [since]);

  if (gaveUp || verdict === null) {
    return gaveUp && fallback ? <Note className="mt-3">{fallback}</Note> : null;
  }
  if (verdict.status === "none") return null;
  if (verdict.status === "reviewing") {
    return (
      <p className="mt-3 text-sm text-muted" role="status">
        {verdict.skill_label
          ? t("Reviewing this {performance} for your focus: {skill}…", {
              performance: words().performance,
              skill: verdict.skill_label,
            })
          : t("Reviewing this {performance} for your focus…", {
              performance: words().performance,
            })}
      </p>
    );
  }

  const { block } = verdict;
  const w = words();
  return (
    <div
      className="mt-3 flex flex-col items-center gap-1 text-center"
      role="status"
    >
      <Eyebrow>
        {t("Your focus · {skill}", { skill: verdict.skill_label })}
      </Eyebrow>
      {verdict.say.map((line) => (
        <p key={line} className="text-sm text-ink">
          {line}
        </p>
      ))}
      <Note>
        {block.needed > 0
          ? t("{done} of {all} before it is judged.", {
              done: block.games,
              all: counted(
                block.games + block.needed,
                w.performance,
                w.performances,
              ),
            })
          : t("{games} in this block.", {
              games: counted(block.games, w.performance, w.performances),
            })}
        {block.target_words
          ? ` ${t(verdict.chance ? "The goal: miss {rate}." : "The goal: {rate}.", { rate: block.target_words })}`
          : ""}
        {block.mastered > 0
          ? ` ${t("{items} mastered.", { items: counted(block.mastered, w.item, w.items) })}`
          : ""}
      </Note>
    </div>
  );
}

export default BlockVerdict;
