import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/client';
import { mockClipboard, renderStudio, testDemoApi } from '../../test/renderStudio';

const URL_CUT = '/studio?demo=1&project=password-manager&step=cut';

function group(name: string) {
  return screen.getByRole('region', { name });
}

function keepButtonIn(card: HTMLElement) {
  return within(card).getByRole('button', { name: 'Porta avanti' });
}

function card(id: string) {
  const el = document.querySelector<HTMLElement>(`[data-card-id="${id}"]`);
  if (!el) throw new Error(`card ${id} not rendered`);
  return el;
}

describe('StageBoard', () => {
  it('shows groups only under kept parents, with the step question', async () => {
    renderStudio(URL_CUT);
    expect(await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' })).toBeTruthy();
    expect(group('Storia A')).toBeTruthy();
    expect(group('Storia B')).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Storia C' })).toBeNull();
  });

  it('collapses discarded proposals in «Scartate (n)»', async () => {
    const { user } = renderStudio(URL_CUT);
    const storyA = await screen.findByRole('region', { name: 'Storia A' });
    const toggle = within(storyA).getByRole('button', { name: 'Scartate (1)' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(within(storyA).queryByText('Serrato')).toBeNull();
    await user.click(toggle);
    expect(within(storyA).getByRole('button', { name: 'Serrato' })).toBeTruthy();
    expect(within(storyA).getByRole('button', { name: 'Ripristina' })).toBeTruthy();
  });

  it('puts the recommended proposal first and counts kept proposals in the CTA', async () => {
    renderStudio(URL_CUT);
    const storyA = await screen.findByRole('region', { name: 'Storia A' });
    const titles = within(storyA)
      .getAllByRole('heading', { level: 3 })
      .map((h) => h.textContent);
    expect(titles).toEqual(['Naturale', 'Bilanciato']);
    expect(screen.getByRole('button', { name: 'Continua alla Grafica (2)' })).toBeTruthy();
    expect(screen.getByText('2 tagli portati avanti da 2 storie')).toBeTruthy();
  });

  it('saves «Porta avanti» on the server and keeps it across step navigation', async () => {
    const api = testDemoApi();
    const spy = vi.spyOn(api, 'setStatus');
    const { user } = renderStudio(URL_CUT, api);
    await screen.findByRole('region', { name: 'Storia A' });
    const button = keepButtonIn(card('cu-a-bal'));
    expect(button.getAttribute('aria-pressed')).toBe('false');
    await user.click(button);
    expect(spy).toHaveBeenCalledWith('password-manager', [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    await waitFor(() => expect(keepButtonIn(card('cu-a-bal')).getAttribute('aria-pressed')).toBe('true'));
    expect(await screen.findByText(/Portata avanti: Bilanciato/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Continua alla Grafica (3)' })).toBeTruthy();

    // Leave the step and come back: the state comes from the server/query cache.
    await user.click(screen.getByRole('button', { name: /^4\. Grafica/ }));
    expect(await screen.findByRole('heading', { name: 'Che aspetto ha?' })).toBeTruthy();
    // The new kept cut opens a group waiting for the Director.
    expect(group('Storia A › Bilanciato')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /^3\. Tagli/ }));
    await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' });
    expect(keepButtonIn(card('cu-a-bal')).getAttribute('aria-pressed')).toBe('true');
    const tree = await api.getTree('password-manager');
    expect(tree.nodes.find((n) => n.node_id === 'cu-a-bal')?.status).toBe('kept');
  });

  it('«Annulla» in the toast asks the server to undo exactly that action', async () => {
    const api = testDemoApi();
    const undo = vi.spyOn(api, 'undo');
    const setStatus = vi.spyOn(api, 'setStatus');
    const { user } = renderStudio(URL_CUT, api);
    await screen.findByRole('region', { name: 'Storia A' });
    await user.click(within(card('cu-a-bal')).getByRole('button', { name: 'Scarta' }));
    await user.click(await screen.findByRole('button', { name: 'Annulla' }));
    await waitFor(async () => {
      const tree = await api.getTree('password-manager');
      expect(tree.nodes.find((n) => n.node_id === 'cu-a-bal')?.status).toBe('proposed');
    });
    const seq = (await setStatus.mock.results[0].value).tree_version;
    expect(undo).toHaveBeenCalledWith('password-manager', seq);
    expect(setStatus).toHaveBeenCalledTimes(1); // no compensating status change
    expect(await screen.findByText('Annullato: Scarta “Bilanciato”')).toBeTruthy();
  });

  it('«Annulla» explains when something changed in the meantime', async () => {
    const api = testDemoApi();
    const { user } = renderStudio(URL_CUT, api);
    await screen.findByRole('region', { name: 'Storia A' });
    await user.click(within(card('cu-a-bal')).getByRole('button', { name: 'Scarta' }));
    const annulla = await screen.findByRole('button', { name: 'Annulla' });
    // Another action lands before the click (e.g. from another tab).
    await api.setStatus('password-manager', [{ node_id: 'cu-b-nat', status: 'kept', expected_status_version: 0 }]);
    await user.click(annulla);
    expect(await screen.findByText('Qualcosa è cambiato: non posso annullare.')).toBeTruthy();
    const tree = await api.getTree('password-manager');
    expect(tree.nodes.find((n) => n.node_id === 'cu-a-bal')?.status).toBe('discarded');
  });

  it('Suono: «Esporta senza suoni aggiunti» proposes and keeps an author node, one «Annulla» undoes both', async () => {
    const api = testDemoApi();
    await api.setStatus('password-manager', [{ node_id: 'lk-b-min', status: 'kept', expected_status_version: 0 }]);
    const propose = vi.spyOn(api, 'propose');
    const undo = vi.spyOn(api, 'undo');
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=sound', api);
    const waiting = await screen.findByRole('region', { name: /Storia B › Bilanciato › Minimale/ });
    // Groups with a kept sound do not offer the shortcut.
    const kept = screen.getByRole('region', { name: /Storia A › Naturale › Minimale/ });
    expect(within(kept).queryByRole('button', { name: 'Esporta senza suoni aggiunti' })).toBeNull();
    await user.click(within(waiting).getByRole('button', { name: 'Esporta senza suoni aggiunti' }));
    expect(propose).toHaveBeenCalledWith('password-manager', 'sound', 'lk-b-min', [
      expect.objectContaining({ title: 'Senza suoni aggiunti', summary: 'Solo la voce originale.', settings: { music: null, intensity: 'off' }, commands: [] }),
    ]);
    expect(await screen.findByText('Senza suoni aggiunti: il video è pronto in Esporta.')).toBeTruthy();
    let tree = await api.getTree('password-manager');
    const created = tree.nodes.find((n) => n.parent_id === 'lk-b-min' && n.stage === 'sound');
    expect(created).toMatchObject({ origin: 'author', actor: 'studio', status: 'kept', title: 'Senza suoni aggiunti' });
    expect(tree.finals.some((f) => f.leaf_node_id === created?.node_id)).toBe(true);
    await user.click(screen.getByRole('button', { name: 'Annulla' }));
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(2));
    tree = await api.getTree('password-manager');
    expect(tree.nodes.find((n) => n.node_id === created?.node_id)?.status).toBe('discarded');
    expect(tree.requests.find((r) => r.target_node_id === 'lk-b-min')?.status).toBe('open');
  });

  it('shows the waiting state with the request and copies the chat message', async () => {
    const api = testDemoApi();
    await api.setStatus('password-manager', [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=look', api);
    const writeText = mockClipboard();
    const waiting = await screen.findByRole('region', { name: 'Storia A › Bilanciato' });
    expect(within(waiting).getByText(/In attesa del Director/)).toBeTruthy();
    expect(screen.getByText(/Tocca al Director: 1 taglio aspetta proposte grafiche/)).toBeTruthy();
    await user.click(within(waiting).getByRole('button', { name: 'Copia il messaggio per la chat' }));
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('Storia A › Bilanciato'));
  });

  it('shows the arrival of Director proposals with «Mostra»', async () => {
    const api = testDemoApi();
    await api.setStatus('password-manager', [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    const { user, queryClient } = renderStudio('/studio?demo=1&project=password-manager&step=takes', api);
    await screen.findByRole('heading', { name: 'Il materiale è pronto?' });
    api.demoImpl.runDirector('password-manager');
    await queryClient.invalidateQueries();
    const show = await screen.findByRole('button', { name: 'Mostra' });
    expect(screen.getByText(/nuove proposte dall'AI Director/)).toBeTruthy();
    await user.click(show);
    expect(await screen.findByRole('heading', { name: 'Che aspetto ha?' })).toBeTruthy();
    expect(screen.getAllByText('Nuova').length).toBeGreaterThan(0);
  });

  it('explains empty steps with the next useful action', async () => {
    const api = testDemoApi();
    const project = await api.createProject('Video vuoto');
    const { user } = renderStudio(`/studio?demo=1&project=${project.session}&step=story`, api);
    expect(await screen.findByRole('heading', { name: 'Prima il girato' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /^3\. Tagli/ }));
    expect(await screen.findByRole('heading', { name: 'Nessuna storia portata avanti' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Vai a Storie' })).toBeTruthy();
  });

  it('shows an actionable error when the tree cannot be loaded', async () => {
    const api = testDemoApi();
    api.getTree = vi.fn().mockRejectedValue(new ApiError(501, { error: 'Funzione non ancora disponibile.', code: 'not_implemented' }));
    renderStudio(URL_CUT, api);
    expect(await screen.findByRole('heading', { name: 'Questa parte di Studio non è ancora attiva' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Riprova' })).toBeTruthy();
  });
});
