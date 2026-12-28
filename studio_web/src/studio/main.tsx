// Pausio Studio v3 entry (served at /studio). Track E owns everything under
// src/studio/ except the frozen contract files in src/studio/api/.
// ?demo=1 loads the in-memory demo adapter as a separate chunk; otherwise the
// app talks to the local Studio over /api/v3.
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { StudioApp } from './App';
import type { StudioApi } from './api/extras';
import { createHttpApi } from './api/http';

const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root element #root mancante.');
}
const root = createRoot(rootEl);

async function loadApi(): Promise<StudioApi> {
  const demo = new URLSearchParams(window.location.search).get('demo') === '1';
  if (!demo) return createHttpApi();
  const module = await import('./api/demo');
  return module.createDemoApi();
}

void loadApi().then((api) => {
  root.render(
    <StrictMode>
      <StudioApp api={api} />
    </StrictMode>,
  );
});
