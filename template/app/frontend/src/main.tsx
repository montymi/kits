import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './App';
import { connectReferenceCoach } from './coach';
import './styles.css';

connectReferenceCoach();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
