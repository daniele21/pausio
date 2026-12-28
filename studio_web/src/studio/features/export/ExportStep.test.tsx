import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderStudio, testDemoApi } from '../../test/renderStudio';

const URL_EXPORT = '/studio?demo=1&project=password-manager&step=export';

describe('Esporta', () => {
  it('confirm dialog lists the exact videos, then approves and exports them', async () => {
    const api = testDemoApi();
    const approve = vi.spyOn(api, 'approveFinals');
    const exportSpy = vi.spyOn(api, 'exportFinals');
    const { user } = renderStudio(URL_EXPORT, api);
    await user.click(await screen.findByLabelText('Tutti (2)'));
    await user.click(screen.getByRole('button', { name: 'Conferma ed esporta selezionati (1)…' }));

    const dialog = screen.getByRole('dialog', { name: 'Confermi ed esporti 1 video?' });
    const list = within(dialog).getByRole('list', { name: 'Video da confermare ed esportare' });
    expect(within(list).getAllByRole('listitem').map((li) => li.querySelector('.ps-confirm-list__title')?.textContent)).toEqual([
      'A · Naturale · Didattico · Dinamico',
    ]);
    expect(within(dialog).getByText(/A · Naturale · Minimale · Sobrio — già esportato/)).toBeTruthy();

    const tree = await api.getTree('password-manager');
    const digest = tree.finals.find((f) => f.leaf_node_id === 'so-a-did-dyn')!.composed_digest;
    await user.click(within(dialog).getByRole('button', { name: 'Conferma ed esporta (1)' }));

    await waitFor(() => expect(exportSpy).toHaveBeenCalledWith('password-manager', ['so-a-did-dyn']));
    expect(approve).toHaveBeenCalledWith('password-manager', [{ leaf_node_id: 'so-a-did-dyn', composed_digest: digest }]);
    expect(approve.mock.invocationCallOrder[0]).toBeLessThan(exportSpy.mock.invocationCallOrder[0]);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(await screen.findByText('In esportazione')).toBeTruthy();
  });

  it('confirms a single video from its row', async () => {
    const api = testDemoApi();
    const approve = vi.spyOn(api, 'approveFinals');
    const { user } = renderStudio(URL_EXPORT, api);
    await screen.findByText('A · Naturale · Didattico · Dinamico');
    await user.click(screen.getByRole('button', { name: 'Conferma' }));
    await waitFor(() => expect(approve).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole('button', { name: 'Esporta' })).toBeTruthy();
  });

  it('shows Director-started exports and the download when ready', async () => {
    const api = testDemoApi();
    const tree = await api.getTree('password-manager');
    const final = tree.finals.find((f) => f.leaf_node_id === 'so-a-did-dyn')!;
    await api.approveFinals('password-manager', [{ leaf_node_id: final.leaf_node_id, composed_digest: final.composed_digest }]);
    api.demoImpl.directorExportNow('password-manager');
    const { queryClient } = renderStudio(URL_EXPORT, api);
    expect(await screen.findByText('In esportazione · avviato dal Director')).toBeTruthy();
    api.demoImpl.finishExport('password-manager', 'so-a-did-dyn');
    await queryClient.invalidateQueries();
    expect(await screen.findByText(/Pronto da scaricare: A · Naturale · Didattico · Dinamico/)).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Scarica' })).toHaveLength(2);
  });

  it('offers «Crea anteprima» before a video can be confirmed', async () => {
    const api = testDemoApi();
    await api.setStatus('password-manager', [{ node_id: 'so-a-min-none', status: 'kept', expected_status_version: 0 }]);
    const render = vi.spyOn(api, 'render');
    const { user } = renderStudio(URL_EXPORT, api);
    expect(await screen.findByText('A · Naturale · Minimale · Senza suoni aggiunti')).toBeTruthy();
    expect(screen.getByText('Anteprima da creare')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Crea anteprima' }));
    expect(render).toHaveBeenCalledWith('password-manager', ['so-a-min-none'], 'preview');
  });
});
