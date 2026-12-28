import { act, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/client';
import { resetSessionMemory } from '../../app/sessionMemory';
import { renderStudio, testDemoApi } from '../../test/renderStudio';

const S = 'password-manager';
const URL_TAKES = `/studio?demo=1&project=${S}&step=takes`;

function girato() {
  return screen.getByRole('button', { name: /^1\. Girato/ });
}

afterEach(() => resetSessionMemory());

describe('Girato', () => {
  it('is «tocca a te» (not ✓) while a take still needs preparation', async () => {
    renderStudio(URL_TAKES);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    expect(girato().getAttribute('aria-label')).toBe('1. Girato, 3: tocca a te: 1 video con errore');
    expect(girato().className).toContain('is-attention');
    expect(screen.getByText(/trascritti 2\/3/)).toBeTruthy();
  });

  it('«Prepara tutto» starts one server-side chain; the step shows progress then ✓', async () => {
    const api = testDemoApi();
    const prepare = vi.spyOn(api, 'prepareTakes');
    const { user, queryClient } = renderStudio(URL_TAKES, api);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    await user.click(screen.getByRole('button', { name: 'Prepara tutto' }));
    expect(prepare).toHaveBeenCalledTimes(1);
    expect(prepare).toHaveBeenCalledWith(S, undefined);
    expect(await screen.findByText(/Preparazione avviata/)).toBeTruthy();
    await waitFor(() => expect(girato().getAttribute('aria-label')).toBe('1. Girato, 3: preparazione in corso'));
    expect(screen.getAllByText(/Trascrizione 1 di 1/).length).toBeGreaterThan(0);
    // No per-kind buttons any more.
    expect(screen.queryByRole('button', { name: /Prepara: copia leggera/ })).toBeNull();
    act(() => api.demoImpl.advancePreparation(S));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => expect(girato().getAttribute('aria-label')).toBe('1. Girato, 3: 3 di 3 video pronti'));
    expect(girato().className).toContain('is-done');
  });

  it('a busy job slot is explained, nothing is faked', async () => {
    const api = testDemoApi();
    api.prepareTakes = vi.fn().mockRejectedValue(new ApiError(409, { error: 'Operazione in corso.', code: 'busy' }));
    const { user } = renderStudio(URL_TAKES, api);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    await user.click(screen.getByRole('button', { name: 'Prepara tutto' }));
    expect(await screen.findByText("Un'altra elaborazione è in corso: riprova quando finisce.")).toBeTruthy();
    expect(girato().className).toContain('is-attention');
  });

  it('per-take «Riprova» prepares only that take', async () => {
    const api = testDemoApi();
    const prepare = vi.spyOn(api, 'prepareTakes');
    const { user } = renderStudio(URL_TAKES, api);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    const tree = await api.getTree(S);
    const broken = tree.takes.find((t) => t.error);
    if (!broken) throw new Error('fixture needs a take with an error');
    const item = screen.getByText(broken.label).closest('li') as HTMLElement;
    await user.click(within(item).getByRole('button', { name: 'Riprova' }));
    expect(prepare).toHaveBeenCalledWith(S, [broken.asset_id]);
  });

  it('continuing with takes not prepared is an explicit «va bene così» (✓ until takes change)', async () => {
    const { user } = renderStudio(URL_TAKES);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    await user.click(screen.getByRole('button', { name: 'Continua alle Storie' }));
    await screen.findByRole('heading', { name: 'Quale storia raccontiamo?' });
    expect(girato().getAttribute('aria-label')).toBe('1. Girato, 3: 2 di 3 video pronti, continui così');
    expect(girato().className).toContain('is-done');
  });
});
