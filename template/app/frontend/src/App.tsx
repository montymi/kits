import { fetchDay, setDailyGoal, type CoachDay } from '@montymi/coachkit/api';
import { DailyGoalSetting, DayCard } from '@montymi/coachkit/DayCard';
import { Button, Note, Section, Sheet } from '@montymi/designkit';
import { useEffect, useState, type FormEvent } from 'react';

import { addNote, getMe, listNotes, signInUrl, type Me, type Note as NoteRow } from './api';

/** A guest sees one way in; a signed-in person sees their notes and can add one. */
export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [notes, setNotes] = useState<NoteRow[]>([]);
  const [text, setText] = useState('');
  const [day, setDay] = useState<CoachDay | null>(null);
  const [goalOpen, setGoalOpen] = useState(false);
  const [goalError, setGoalError] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    getMe()
      .then(async (found) => {
        setMe(found);
        if (found.signed_in) {
          setNotes(await listNotes());
          setDay(await fetchDay());
        }
      })
      .catch(() => setProblem('The server did not answer.'));
  }, []);

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    try {
      const made = await addNote(text.trim());
      setNotes((held) => [made, ...held]);
      setText('');
      setDay(await fetchDay()); // a note is a step toward the day's goal
    } catch {
      setProblem('That note was not saved.');
    }
  }

  if (!me && !problem) return <Note className="p-6">Loading…</Note>;
  return (
    <main className="mx-auto flex max-w-xl flex-col gap-5 p-4 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="font-display text-2xl text-ink">Reference app</h1>
        {day && (
          <Button aria-haspopup="dialog" className="min-h-11" onClick={() => setGoalOpen(true)}>
            Daily goal
          </Button>
        )}
      </header>
      {problem && <Note>{problem}</Note>}
      {me && !me.signed_in && (
        <Section title="Sign in">
          <Note>Your notes are private to you.</Note>
          <a className="btn btn-primary min-h-11 self-start" href={signInUrl()}>
            Sign in
          </a>
        </Section>
      )}
      {me?.signed_in && day && <DayCard day={day} />}
      {me?.signed_in && (
        <Section title="Notes">
          <form onSubmit={add} className="flex gap-2">
            <input
              aria-label="A new note"
              className="field min-w-0 flex-1"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            <Button variant="primary" type="submit" className="min-h-11">
              Add
            </Button>
          </form>
          {notes.length === 0 && <Note>No notes yet.</Note>}
          <ul className="divide-y divide-line">
            {notes.map((n) => (
              <li key={n.id} className="break-words py-3 text-ink">
                {n.body}
              </li>
            ))}
          </ul>
        </Section>
      )}
      {day && (
        <Sheet title="Daily goal" open={goalOpen} onClose={() => setGoalOpen(false)}>
          <DailyGoalSetting
            day={day}
            onGoal={async (goal) => {
              setGoalError(false);
              try {
                setDay(await setDailyGoal(goal));
              } catch {
                setGoalError(true);
              }
            }}
          />
          {goalError && <p role="alert">Your goal could not be saved. Try again.</p>}
        </Sheet>
      )}
    </main>
  );
}
