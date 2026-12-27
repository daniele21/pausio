// Pausio Studio v3 entry (served at /studio). Track E owns everything under
// src/studio/ except the frozen contract files in src/studio/api/.
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { StudioApp } from './App';

const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root element #root mancante.');
}

createRoot(rootEl).render(
  <StrictMode>
    <StudioApp />
  </StrictMode>,
);
