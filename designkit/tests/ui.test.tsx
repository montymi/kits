import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ChipGroup, Meter, Section, Sheet, Shelf, ShelfCard } from '../src/index';

describe('the component library', () => {
  it('says a meter in words, so the bar is never the only way to read it', () => {
    render(<Meter value={0.66} label="Now 1 in 120 moves; goal 1 in 143 moves." marker />);

    expect(
      screen.getByRole('img', { name: 'Now 1 in 120 moves; goal 1 in 143 moves.' }),
    ).toBeInTheDocument();
  });

  it('makes chips one choice among a few, as a radio group', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <ChipGroup
        label="Games"
        value={20}
        onChange={onChange}
        options={[
          { value: 20, label: 'Last 20' },
          { value: undefined, label: 'All games' },
        ]}
      />,
    );

    expect(screen.getByRole('radio', { name: 'Last 20' })).toHaveAttribute('aria-checked', 'true');
    await user.click(screen.getByRole('radio', { name: 'All games' }));
    expect(onChange).toHaveBeenCalledWith(undefined);
  });

  it('names a section by its heading', () => {
    render(
      <Section title="Questions" description="Ask about your games.">
        <p>body</p>
      </Section>,
    );

    expect(screen.getByRole('region', { name: 'Questions' })).toHaveTextContent(
      'Ask about your games.',
    );
  });

  it('opens a sheet with focus inside, and closes it with Escape', async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <Sheet title="How questions work" open onClose={onClose}>
        <p>help</p>
      </Sheet>,
    );

    expect(screen.getByRole('dialog', { name: 'How questions work' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalled();
  });

  it('gives a shelf that overflows arrows to move along it, resting at its start', async () => {
    const user = userEvent.setup();
    const scrollBy = vi.fn();
    // jsdom lays nothing out: say the row is wider than its window.
    const widths = vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockReturnValue(900);
    const visible = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(300);
    HTMLElement.prototype.scrollBy = scrollBy;
    try {
      render(
        <Shelf title="Your mixes">
          <ShelfCard title="Forks" onOpen={vi.fn()} />
          <ShelfCard title="Pins" onOpen={vi.fn()} />
        </Shelf>,
      );

      expect(screen.getByRole('button', { name: 'Earlier in Your mixes' })).toBeDisabled();
      await user.click(screen.getByRole('button', { name: 'More in Your mixes' }));
      expect(scrollBy).toHaveBeenCalledWith({ left: 270, behavior: 'smooth' });
    } finally {
      widths.mockRestore();
      visible.mockRestore();
    }
  });

  it('shows no arrows on a shelf that fits', () => {
    render(
      <Shelf title="Your openings">
        <ShelfCard title="Italian Game" onOpen={vi.fn()} />
      </Shelf>,
    );

    expect(screen.queryByRole('button', { name: 'More in Your openings' })).not.toBeInTheDocument();
  });
});
