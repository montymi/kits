/** The shape of the system: round, and rounder with size. See design-system.md, "Shape". */
import { render, screen } from '@testing-library/react';

import { Card, ChipGroup, ContinueBar, Sheet, ShelfCard } from '../src/index';
// @ts-expect-error the preset is plain JavaScript, for Tailwind's own config to import
import preset from '../src/tailwind-preset.js';
import tokens from '../src/tokens.css?raw';

const theme = preset.theme.extend;
const rule = (name: string) => tokens.split(`\n  ${name} {`)[1]?.split('\n  }')[0] ?? '';

describe('the shape of the system', () => {
  it('is rounder the bigger a thing is, and never square', () => {
    const radii = theme.borderRadius;
    const sizes = [radii.sm, radii.DEFAULT, radii.md, radii.lg, radii.xl, radii['2xl'], radii['3xl']];
    const pixels = sizes.map((size) => parseInt(size, 10));
    expect(pixels).toEqual([...pixels].sort((a, b) => a - b));
    expect(pixels[0]).toBeGreaterThanOrEqual(6);
    expect(pixels[pixels.length - 1]).toBeGreaterThanOrEqual(24);
  });

  it('makes a button a filled pill', () => {
    expect(rule('.btn')).toContain('rounded-full');
    expect(rule('.btn-secondary')).not.toContain('ring');
  });

  it('gives a field an edge, room for a thumb, and type iOS does not zoom', () => {
    const field = rule('.field');
    for (const name of ['ring-line-strong', 'min-h-11', 'text-base']) expect(field).toContain(name);
  });

  it('defines the card edge its surfaces use', () => {
    expect(theme.boxShadow.card).toBe('var(--shadow-card)');
    expect(tokens).toContain('--shadow-card:');
  });

  it('draws no box around a surface', () => {
    const { container } = render(
      <>
        <Card>one</Card>
        <ul>
          <ShelfCard title="two" onOpen={() => {}} />
        </ul>
      </>,
    );
    for (const surface of [container.firstElementChild!, screen.getByRole('button')]) {
      expect(surface).toHaveClass('shadow-card', 'rounded-xl');
      expect(surface.className).not.toMatch(/\b(border|ring-1)\b/);
    }
  });

  it('keeps 44px to press in a chip and in what closes a sheet', () => {
    render(
      <>
        <ChipGroup label="View" options={[{ value: 'a', label: 'A' }]} value="a" onChange={() => {}} />
        <Sheet title="Help" open onClose={() => {}}>
          text
        </Sheet>
      </>,
    );
    expect(screen.getByRole('radio')).toHaveClass('min-h-11');
    expect(screen.getByRole('button', { name: 'Close' })).toHaveClass('min-h-11');
  });

  it('keeps the continue bar a pill', () => {
    render(<ContinueBar label="Game" onResume={() => {}} onDismiss={() => {}} />);
    expect(screen.getByRole('complementary')).toHaveClass('rounded-full');
  });
});
