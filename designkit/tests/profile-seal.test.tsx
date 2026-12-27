import { act, fireEvent, render, screen } from '@testing-library/react';

import { ProfileSeal, cleanSeal } from '../src/index';

describe('the profile icon', () => {
  afterEach(() => vi.useRealTimers());

  it('opens the profile on a tap and leaves the dial alone', () => {
    const onProfile = vi.fn();
    const onHome = vi.fn();
    render(<ProfileSeal onProfile={onProfile} onHome={onHome} />);
    const icon = screen.getByRole('button', { name: 'Your profile' });

    fireEvent.pointerDown(icon);
    fireEvent.pointerUp(icon);
    fireEvent.click(icon);

    expect(onProfile).toHaveBeenCalledTimes(1);
    expect(onHome).not.toHaveBeenCalled();
  });

  it('goes home on a hold, and the lift that ends it opens nothing', () => {
    vi.useFakeTimers();
    const onProfile = vi.fn();
    const onHome = vi.fn();
    render(<ProfileSeal onProfile={onProfile} onHome={onHome} holdMs={450} />);
    const icon = screen.getByRole('button', { name: 'Your profile' });

    fireEvent.pointerDown(icon);
    act(() => void vi.advanceTimersByTime(449));
    expect(onHome).not.toHaveBeenCalled();
    act(() => void vi.advanceTimersByTime(1));
    expect(onHome).toHaveBeenCalledTimes(1);
    fireEvent.pointerUp(icon);
    fireEvent.click(icon);
    expect(onProfile).not.toHaveBeenCalled();

    // The next tap is a tap again.
    fireEvent.pointerDown(icon);
    fireEvent.pointerUp(icon);
    fireEvent.click(icon);
    expect(onProfile).toHaveBeenCalledTimes(1);
  });

  it('is felt when the hold lands, and not on a tap or when less motion is asked for', () => {
    vi.useFakeTimers();
    const vibrate = vi.fn();
    Object.defineProperty(navigator, 'vibrate', { value: vibrate, configurable: true });
    const hold = (icon: HTMLElement, ms: number) => {
      fireEvent.pointerDown(icon);
      act(() => void vi.advanceTimersByTime(ms));
      fireEvent.pointerUp(icon);
    };
    render(<ProfileSeal onProfile={() => {}} onHome={() => {}} />);
    const icon = screen.getByRole('button', { name: 'Your profile' });

    hold(icon, 100);
    expect(vibrate).not.toHaveBeenCalled();
    hold(icon, 450);
    expect(vibrate).toHaveBeenCalledTimes(1);
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    hold(icon, 450);
    expect(vibrate).toHaveBeenCalledTimes(1);

    vi.unstubAllGlobals();
    Reflect.deleteProperty(navigator, 'vibrate');
  });

  it('does not go home when the press is let go early or slides away', () => {
    vi.useFakeTimers();
    const onHome = vi.fn();
    render(<ProfileSeal onProfile={() => {}} onHome={onHome} />);
    const icon = screen.getByRole('button', { name: 'Your profile' });

    fireEvent.pointerDown(icon);
    act(() => void vi.advanceTimersByTime(200));
    fireEvent.pointerLeave(icon);
    act(() => void vi.advanceTimersByTime(1000));

    expect(onHome).not.toHaveBeenCalled();
  });

  it('goes home from the keyboard with Shift+Enter', () => {
    const onHome = vi.fn();
    render(<ProfileSeal onProfile={() => {}} onHome={onHome} />);
    const icon = screen.getByRole('button', { name: 'Your profile' });

    fireEvent.keyDown(icon, { key: 'Enter' });
    expect(onHome).not.toHaveBeenCalled();
    fireEvent.keyDown(icon, { key: 'Enter', shiftKey: true });
    expect(onHome).toHaveBeenCalledTimes(1);
  });

  it("draws the member's seal when given one, and a person mark otherwise", () => {
    const { container, rerender } = render(<ProfileSeal onProfile={() => {}} />);
    expect(container.querySelector('path[fill="#b83a22"]')).toBeNull();

    rerender(
      <ProfileSeal onProfile={() => {}} seal={{ form: 'shield', colour: 'ember', mark: 'key' }} />,
    );
    expect(container.querySelector('path[fill="#b83a22"]')?.getAttribute('d')).toMatch(/^M24 24/);
  });

  it('takes a seal only from the lists Styx keeps', () => {
    expect(cleanSeal({ form: 'round', colour: 'moss', mark: 'wave', extra: 1 })).toEqual({
      form: 'round',
      colour: 'moss',
      mark: 'wave',
    });
    expect(cleanSeal({ form: 'round', colour: 'javascript:', mark: 'wave' })).toBeNull();
    expect(cleanSeal('round')).toBeNull();
    expect(cleanSeal(null)).toBeNull();
  });
});
