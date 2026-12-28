import { createContext, useContext, type ReactNode } from 'react';
import type { StudioApi } from './extras';

const ApiContext = createContext<StudioApi | null>(null);

export function ApiProvider({ api, children }: { api: StudioApi; children: ReactNode }) {
  return <ApiContext.Provider value={api}>{children}</ApiContext.Provider>;
}

export function useApi(): StudioApi {
  const api = useContext(ApiContext);
  if (!api) throw new Error('useApi fuori da ApiProvider');
  return api;
}
