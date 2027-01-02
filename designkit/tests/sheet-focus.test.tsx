import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StrictMode, useState } from 'react';

import { Sheet } from '../src/index';

function Editor() {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  return (
    <>
      <button onClick={() => setOpen(true)}>Edit</button>
      <Sheet title="Note" open={open} onClose={() => setOpen(false)}>
        <input aria-label="Title" value={text} onChange={(event) => setText(event.target.value)} />
        {text && <a href="#preview">Preview</a>}
        <button disabled>Disabled</button>
        <button hidden>Hidden</button>
        <button tabIndex={-1}>Skipped</button>
      </Sheet>
      <button>Outside</button>
    </>
  );
}

describe('Sheet keyboard navigation', () => {
  beforeEach(() => {
    // jsdom has no layout. Give visible controls a box, as a browser would.
    vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue(
      Object.assign([new DOMRect()], { item: (i: number) => i === 0 ? new DOMRect() : null }),
    );
  });
  afterEach(() => { vi.restoreAllMocks(); });

  it('wraps both ways, even as controls change, without stealing focus on a render', async () => {
    const user = userEvent.setup();
    render(<StrictMode><Editor /></StrictMode>);
    await user.click(screen.getByText('Edit'));
    const close = screen.getByRole('button', { name: 'Close' });
    const input = screen.getByRole('textbox');
    expect(close).toHaveFocus();
    await user.tab({ shift: true });
    expect(input).toHaveFocus();
    await user.keyboard('Hello');
    expect(input).toHaveValue('Hello');
    expect(input).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('link')).toHaveFocus();
    await user.tab();
    expect(close).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole('link')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.getByText('Edit')).toHaveFocus();
  });

  it('keeps Tab on a lone Close button and returns to the opener on dismissal', async () => {
    const user = userEvent.setup();
    const first = vi.fn();
    const latest = vi.fn();
    function view(onClose: () => void, open: boolean) {
      return (
        <>
          <button>Open</button>
          <Sheet title="Help" open={open} onClose={onClose}>Text</Sheet>
          <button>Outside</button>
        </>
      );
    }
    const { rerender } = render(view(first, false));
    screen.getByText('Open').focus();
    rerender(view(first, true));
    await user.tab();
    expect(screen.getByText('Close')).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByText('Close')).toHaveFocus();
    rerender(view(latest, true));
    await user.keyboard('{Escape}');
    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledTimes(1);
    rerender(view(latest, false));
    expect(screen.getByText('Open')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(latest).toHaveBeenCalledTimes(1);
  });

  it('dismisses only the top sheet and returns to the control underneath it', async () => {
    const user = userEvent.setup();
    function Layers() {
      const [help, setHelp] = useState(false);
      return (
        <>
          <Sheet title="Editor" open onClose={dismiss}>
            <button onClick={() => setHelp(true)}>More</button>
          </Sheet>
          {help && <Sheet title="Help" open onClose={() => setHelp(false)}>Text</Sheet>}
        </>
      );
    }
    const dismiss = vi.fn();
    render(<Layers />);
    await user.click(screen.getByText('More'));
    await user.keyboard('{Escape}');
    expect(dismiss).not.toHaveBeenCalled();
    expect(screen.getByText('More')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(dismiss).toHaveBeenCalledTimes(1);
  });
});
