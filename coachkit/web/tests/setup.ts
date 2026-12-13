import '@testing-library/jest-dom/vitest';
import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';
import { connectCoach } from '../src/host';

afterEach(() => {
  cleanup();
});

// The tests run on a host that says "game" and "position", as a chess-like app would connect it.

connectCoach({
  get: () => Promise.reject(new Error('no network in tests')),
  send: () => Promise.reject(new Error('no network in tests')),
  words: {
    app: 'Chess',
    performance: 'game',
    performances: 'games',
    item: 'position',
    items: 'positions',
    step: 'a position tried, a lesson, or a game or ending played to the end.',
  },
});
