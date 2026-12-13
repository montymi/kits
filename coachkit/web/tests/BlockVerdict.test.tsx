import { act, render, screen } from '@testing-library/react';

import { BlockVerdict, VERDICT_POLL_MS, VERDICT_TRIES } from '../src/BlockVerdict';
import type { GameVerdict } from '../src/api';

const { fetchGameVerdict } = vi.hoisted(() => ({ fetchGameVerdict: vi.fn() }));
vi.mock('../src/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/api')>()),
  fetchGameVerdict,
}));

const DONE: GameVerdict = {
  status: 'done',
  ref: 'chess:here:g1',
  skill: 'missed-fork',
  skill_label: 'Missed a fork',
  chance: 'forks you had',
  game: { hits: 0, chances: 2, taken: 2, clean: true, taken_at: [] },
  block: {
    games: 4,
    reviewed: 4,
    needed: 6,
    clean: 3,
    rate: 12.5,
    baseline_rate: 40,
    target_rate: 24,
    rate_words: 'about 1 in 8 of the forks you had',
    baseline_words: 'about 1 in 3 of the forks you had',
    target_words: 'about 1 in 4 of the forks you had',
    mastered: 2,
  },
  practice: { attempts: 3, days: 14 },
  say: [
    'You took 2 of 2 forks you had.',
    'Clean game 3 of 4 in this block.',
    'You practised this kind of position before the game, and it showed.',
  ],
};

beforeEach(() => {
  fetchGameVerdict.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('BlockVerdict', () => {
  it('says it is reviewing, asks again, then gives the verdict', async () => {
    vi.useFakeTimers();
    fetchGameVerdict
      .mockResolvedValueOnce({ status: 'reviewing', ref: null, skill_label: 'Missed a fork' })
      .mockResolvedValueOnce(DONE);
    render(<BlockVerdict since={1_790_000_000} />);

    await act(async () => {});
    expect(
      screen.getByText('Reviewing this game for your focus: Missed a fork…'),
    ).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(VERDICT_POLL_MS);
    });
    expect(fetchGameVerdict).toHaveBeenCalledTimes(2);
    expect(fetchGameVerdict.mock.calls[0][0]).toBe(1_790_000_000);
    expect(screen.getByText('Your focus · Missed a fork')).toBeInTheDocument();
    expect(screen.getByText('You took 2 of 2 forks you had.')).toBeInTheDocument();
    expect(screen.getByText(/and it showed/)).toBeInTheDocument();
    expect(
      screen.getByText(
        '4 of 10 games before it is judged. The goal: miss about 1 in 4 of the forks you had. 2 positions mastered.',
      ),
    ).toBeInTheDocument();
  });

  it('shows nothing for a game no block covers', async () => {
    fetchGameVerdict.mockResolvedValue({ status: 'none', ref: 'chess:here:g1' });
    const { container } = render(<BlockVerdict since={1} fallback="It counted." />);
    await act(async () => {});
    expect(container).toBeEmptyDOMElement();
  });

  it('falls back when the verdict cannot be had', async () => {
    fetchGameVerdict.mockRejectedValue(new Error('offline'));
    render(<BlockVerdict since={1} fallback="It counted. Its review shows on Today." />);
    expect(await screen.findByText('It counted. Its review shows on Today.')).toBeInTheDocument();
  });

  it('stops asking after a minute and a half', async () => {
    vi.useFakeTimers();
    fetchGameVerdict.mockResolvedValue({ status: 'reviewing', ref: null });
    render(<BlockVerdict since={1} fallback="Its review shows on Today." />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(VERDICT_POLL_MS * (VERDICT_TRIES + 5));
    });
    expect(fetchGameVerdict).toHaveBeenCalledTimes(VERDICT_TRIES);
    expect(screen.getByText('Its review shows on Today.')).toBeInTheDocument();
  });
});
