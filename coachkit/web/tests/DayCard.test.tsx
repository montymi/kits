import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { DailyGoalSetting, DayCard, PlanItem, PreseasonPath } from '../src/DayCard';
import type { CoachBlock, CoachDay } from '../src/api';

function day(overrides: Partial<CoachDay> = {}): CoachDay {
  return {
    date: '2026-10-22',
    goal: 5,
    goals: [3, 5, 10],
    done: 3,
    met: false,
    streak: 4,
    rest_left: 1,
    met_days: ['2026-10-19', '2026-10-20', '2026-10-21'],
    week: ['16', '17', '18', '19', '20', '21', '22'].map((d, index) => ({
      date: `2026-10-${d}`,
      done: index === 6 ? 3 : 5,
      met: index !== 6,
    })),
    ...overrides,
  };
}

describe('DayCard', () => {
  it('counts the week and today, and never names a streak', () => {
    render(<DayCard day={day()} />);

    const card = screen.getByRole('region', { name: 'Today’s plan' });
    expect(card).toHaveTextContent('6 of 7 days this week · 3 of 5 today');
    expect(card).not.toHaveTextContent(/streak/i);
    expect(within(card).getByRole('list', { name: 'This week' }).children).toHaveLength(7);
  });

  it('says the day is done once the goal is met', () => {
    render(<DayCard day={day({ done: 5, met: true })} />);
    const card = screen.getByRole('region', { name: 'Done for today' });
    expect(card).toHaveTextContent('today’s 5 done');
  });

  it('reads two missed days as a count, with nothing lost', () => {
    const missed = day({
      done: 0,
      week: day().week.map((entry, index) =>
        index >= 5 ? { ...entry, done: 0, met: false } : entry,
      ),
    });
    render(<DayCard day={missed} />);
    expect(screen.getByRole('region', { name: 'Today’s plan' })).toHaveTextContent(
      '5 of 7 days this week · 0 of 5 today',
    );
  });

  it('starts an empty week from today, not from a zero', () => {
    const empty = day({
      done: 1,
      week: day().week.map((entry) => ({ ...entry, done: 0, met: false })),
    });
    render(<DayCard day={empty} />);
    const card = screen.getByRole('region', { name: 'Today’s plan' });
    expect(card).toHaveTextContent('1 of 5 today');
    expect(card).not.toHaveTextContent('0 of 7');
  });

  it('lets the player choose their own goal, in the coach settings', async () => {
    const onGoal = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<DailyGoalSetting day={day()} onGoal={onGoal} />);

    await user.click(screen.getByRole('radio', { name: '10 a day' }));

    expect(onGoal).toHaveBeenCalledWith(10);
  });

  it('lists the day, ticking what is done', () => {
    render(
      <DayCard day={null}>
        <PlanItem title="Played a game" detail="Won vs toto" done />
        <PlanItem title="Finish it" action={<button type="button">Open</button>} />
      </DayCard>,
    );

    const list = screen.getByRole('list', { name: 'To do today' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(within(list).getByText(/Played a game/)).toHaveTextContent('Done: Played a game');
    expect(within(list).getByRole('button', { name: 'Open' })).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'This week' })).not.toBeInTheDocument();
  });
});

describe('PreseasonPath', () => {
  it('draws one stop a day, lit where the goal was met, and says it in words', () => {
    const block = { starts_on: '2026-10-19', ends_on: '2026-10-25' } as CoachBlock;

    render(
      <PreseasonPath
        block={block}
        metDays={['2026-10-19', '2026-10-21']}
        today="2026-10-22"
        goalLine="Was 1 in 80 moves · goal 1 in 120 moves"
      />,
    );

    const path = screen.getByRole('list', {
      name: 'The preseason, day by day: goal met on 2 of 7 days',
    });
    expect(path.children).toHaveLength(7);
    expect(screen.getByText('Was 1 in 80 moves · goal 1 in 120 moves')).toBeInTheDocument();
  });
});
