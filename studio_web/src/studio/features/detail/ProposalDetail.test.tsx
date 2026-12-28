import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderStudio, testDemoApi } from '../../test/renderStudio';

describe('Dettaglio proposta (L2)', () => {
  it('deep-links to a node and shows the step-specific content', async () => {
    renderStudio('/studio?demo=1&project=password-manager&step=cut&node=cu-a-nat');
    const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Naturale' });
    expect(await within(sheet).findByText(/Toglie solo le pause sopra 1 secondo/)).toBeTruthy();
    expect(within(sheet).getByRole('heading', { name: /Raccordi da ascoltare/ })).toBeTruthy();
    expect(within(sheet).getAllByRole('button', { name: /Ascolta il raccordo/ })).toHaveLength(2);
    // One player only, with the proposal/original switch when both exist.
    expect(within(sheet).getAllByText('Anteprima simulata · demo')).toHaveLength(1);
    // L3 stays collapsed until asked: «Dettagli tecnici» closed, «Modifica…» opens the editor.
    expect(within(sheet).getByRole('button', { name: 'Dettagli tecnici' }).getAttribute('aria-expanded')).toBe('false');
    expect(within(sheet).getByRole('button', { name: 'Modifica…' })).toBeTruthy();
  });

  it('«Confronta con…» calls compare and shows the deltas', async () => {
    const api = testDemoApi();
    const spy = vi.spyOn(api, 'compare');
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut&node=cu-a-nat', api);
    const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Naturale' });
    await user.selectOptions(within(sheet).getByRole('combobox', { name: 'Confronta con…' }), 'cu-a-bal');
    await waitFor(() => expect(spy).toHaveBeenCalledWith('password-manager', 'cu-a-nat', 'cu-a-bal'));
    const table = await within(sheet).findByRole('table');
    const duration = within(table).getByRole('row', { name: /Durata/ });
    expect(within(duration).getAllByRole('cell').map((c) => c.textContent)).toEqual(['0:52', '0:47', '−5 s']);
    const joins = within(table).getByRole('row', { name: /^Raccordi 9/ });
    expect(within(joins).getAllByRole('cell').map((c) => c.textContent)).toEqual(['9', '14', '+5']);
  });

  it('keeps the status in sync with the board and closes with Esc', async () => {
    const api = testDemoApi();
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut', api);
    await screen.findByRole('region', { name: 'Storia A' });
    const cardEl = document.querySelector<HTMLElement>('[data-card-id="cu-a-bal"]')!;
    await user.click(within(cardEl).getByRole('button', { name: 'Bilanciato' }));
    const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Bilanciato' });
    const keep = within(sheet).getByRole('button', { name: 'Porta avanti' });
    await user.click(keep);
    await waitFor(() => expect(within(sheet).getByRole('button', { name: 'Porta avanti' }).getAttribute('aria-pressed')).toBe('true'));
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Dettaglio: Bilanciato' })).toBeNull());
    expect(within(cardEl).getByRole('button', { name: 'Porta avanti' }).getAttribute('aria-pressed')).toBe('true');
  });
});
