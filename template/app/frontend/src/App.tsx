import { fetchDay, setDailyGoal, type CoachDay } from '@montymi/coachkit/api';
import { DailyGoalSetting, DayCard } from '@montymi/coachkit/DayCard';
import { Button, Note, Section } from '@montymi/designkit';
import { useEffect, useState, type FormEvent } from 'react';

import { addNote, getMe, listNotes, signInUrl, type Me, type Note as NoteRow } from './api';

/** A guest sees one way in; a signed-in person sees their notes and can add one. */
export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [notes, setNotes] = useState<NoteRow[]>([]);
  const [text, setText] = useState('');
  const [day, setDay] = useState<CoachDay | null>(null);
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
    <main className="mx-auto max-w-xl space-y-6 p-6">
      <h1 className="font-display text-2xl text-ink">Reference app</h1>
      {problem && <Note>{problem}</Note>}
      {me && !me.signed_in && (
        <Section title="Sign in">
          <Note>Your notes are private to you.</Note>
          <a href={signInUrl()}>
            <Button variant="primary">Sign in</Button>
          </a>
        </Section>
      )}
      {me?.signed_in && day && (
        <>
          <DayCard day={day} />
          <DailyGoalSetting day={day} onGoal={async (goal) => setDay(await setDailyGoal(goal))} />
        </>
      )}
      {me?.signed_in && (
        <Section title="Notes">
          <form onSubmit={add} className="flex gap-2">
            <input
              aria-label="A new note"
              className="flex-1 rounded border border-line bg-raised p-2 text-ink"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            <Button variant="primary" type="submit">
              Add
            </Button>
          </form>
          {notes.length === 0 && <Note>No notes yet.</Note>}
          <ul className="space-y-2">
            {notes.map((n) => (
              <li key={n.id} className="rounded bg-raised p-3 text-ink">
                {n.body}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </main>
  );
}
