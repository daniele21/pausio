// Studio v3 root: providers + URL routing (Home ↔ Project).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import { ApiError } from './api/client';
import { ApiProvider } from './api/context';
import type { StudioApi } from './api/extras';
import { Home } from './app/Home';
import { ProjectScreen } from './app/ProjectScreen';
import { useRoute } from './app/router';
import { ToastProvider } from './design/toast';
import './design/tokens.css';
import './design/components.css';
import './app/app.css';

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        refetchOnWindowFocus: false,
        retry: (count, error) => !(error instanceof ApiError && error.status > 0 && error.status < 500) && count < 1,
      },
      mutations: { retry: false },
    },
  });
}

export function StudioApp({ api, queryClient }: { api: StudioApi; queryClient?: QueryClient }) {
  const [client] = useState(() => queryClient ?? createQueryClient());
  return (
    <QueryClientProvider client={client}>
      <ApiProvider api={api}>
        <ToastProvider>
          <Routes />
        </ToastProvider>
      </ApiProvider>
    </QueryClientProvider>
  );
}

function Routes() {
  const [route] = useRoute();
  if (route.project) return <ProjectScreen key={route.project} route={route} />;
  return <Home demo={route.demo} />;
}
