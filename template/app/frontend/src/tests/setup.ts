import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

import { connectReferenceCoach } from '../coach';

connectReferenceCoach(); // the app's own host, as main.tsx connects it

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
