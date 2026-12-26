/**
 * ReminderSetting — the daily reminder, in the coach's settings: off until the learner turns
 * it on, at a time they choose, with quiet hours it never sends in. It names what the day
 * holds and opens on the first item waiting (the 2026-11-22 /game-masters review).
 *
 * Shows nothing at all on a server that cannot send reminders.
 *
 * @module coachkit/ReminderSetting
 */
import { useEffect, useId, useState } from 'react';

import {
  fetchReminder,
  removeReminder,
  saveReminder,
  unsupportedReason,
  type ReminderView,
} from './reminder';
import { Button, t } from '@montymi/designkit';
import { words } from './host';

const TIME_INPUT =
  'min-h-11 rounded-md bg-inset px-2 text-sm text-ink ring-1 ring-inset ring-line-strong focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent';

export function ReminderSetting() {
  const [view, setView] = useState<ReminderView | null>(null);
  const [at, setAt] = useState('18:00');
  const [quiet, setQuiet] = useState(true);
  const [quietFrom, setQuietFrom] = useState('22:00');
  const [quietTo, setQuietTo] = useState('08:00');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const ids = useId();

  useEffect(() => {
    const controller = new AbortController();
    fetchReminder(controller.signal)
      .then((found) => {
        if (controller.signal.aborted) return;
        setView(found);
        if (found.reminder) {
          setAt(found.reminder.at);
          setQuiet(found.reminder.quiet_from !== null);
          setQuietFrom(found.reminder.quiet_from ?? '22:00');
          setQuietTo(found.reminder.quiet_to ?? '08:00');
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  if (!view?.available || !view.public_key) return null;
  const publicKey = view.public_key;
  const unsupported = unsupportedReason();
  const on = view.reminder !== null;

  const act = async (action: () => Promise<ReminderView>): Promise<void> => {
    setBusy(true);
    setProblem(null);
    try {
      setView(await action());
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : t('That did not work. Try again.'));
    } finally {
      setBusy(false);
    }
  };
  const save = (): Promise<void> =>
    act(() =>
      saveReminder(publicKey, {
        at,
        quiet_from: quiet ? quietFrom : null,
        quiet_to: quiet ? quietTo : null,
      }),
    );

  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1">
        {t('Daily reminder.')}{' '}
        {on
          ? t('On, at {time}. It names what is waiting and opens on the first {item}.', {
              time: view.reminder?.at ?? at,
              item: words().item,
            })
          : t(
              'Off. Once a day at a time you choose, naming what is waiting; never in your quiet hours, and not on a day you have already done.',
            )}
      </legend>
      {unsupported ? (
        <p>{unsupported}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor={`${ids}-at`}>{t('At')}</label>
            <input
              id={`${ids}-at`}
              type="time"
              value={at}
              onChange={(event) => setAt(event.target.value)}
              className={TIME_INPUT}
            />
          </div>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              className="h-4 w-4 accent-accent"
              checked={quiet}
              onChange={(event) => setQuiet(event.target.checked)}
            />
            {t('Quiet hours')}
          </label>
          {quiet && (
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor={`${ids}-from`}>{t('From')}</label>
              <input
                id={`${ids}-from`}
                type="time"
                value={quietFrom}
                onChange={(event) => setQuietFrom(event.target.value)}
                className={TIME_INPUT}
              />
              <label htmlFor={`${ids}-to`}>{t('to')}</label>
              <input
                id={`${ids}-to`}
                type="time"
                value={quietTo}
                onChange={(event) => setQuietTo(event.target.value)}
                className={TIME_INPUT}
              />
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              variant={on ? 'secondary' : 'primary'}
              disabled={busy}
              onClick={() => void save()}
            >
              {on ? t('Save changes') : t('Turn on the reminder')}
            </Button>
            {on && (
              <Button variant="quiet" disabled={busy} onClick={() => void act(removeReminder)}>
                {t('Turn it off')}
              </Button>
            )}
          </div>
        </>
      )}
      {problem && (
        <p role="alert" className="text-bad">
          {problem}
        </p>
      )}
    </fieldset>
  );
}

export default ReminderSetting;
