import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderStudio, testDemoApi } from '../test/renderStudio';

function focusedCardId() {
  return (document.activeElement as HTMLElement | null)?.dataset.cardId;
}

describe('keyboard shortcuts', () => {
  it('J/K move between cards, Space keeps, Enter opens, Esc closes', async () => {
    const api = testDemoApi();
    const spy = vi.spyOn(api, 'setStatus');
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut', api);
    await screen.findByRole('region', { name: 'Storia A' });

    await user.keyboard('j');
    expect(focusedCardId()).toBe('cu-a-nat');
    await user.keyboard('j');
    expect(focusedCardId()).toBe('cu-a-bal');
    await user.keyboard('k');
    expect(focusedCardId()).toBe('cu-a-nat');
    await user.keyboard('j');

    await user.keyboard(' ');
    expect(spy).toHaveBeenCalledWith('password-manager', [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);

    await user.keyboard('{Enter}');
    expect(await screen.findByRole('dialog', { name: 'Dettaglio: Bilanciato' })).toBeTruthy();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(focusedCardId()).toBe('cu-a-bal'));
  });

  it('[ and ] change step, but not while typing', async () => {
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut');
    await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' });
    await user.keyboard(']');
    expect(await screen.findByRole('heading', { name: 'Che aspetto ha?' })).toBeTruthy();
    expect(new URLSearchParams(window.location.search).get('step')).toBe('look');
    await user.keyboard('[[');
    expect(await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' })).toBeTruthy();

    await user.keyboard('[[[[');
    expect(await screen.findByRole('heading', { name: 'Il materiale è pronto?' })).toBeTruthy();
    await user.click(screen.getByLabelText('A chi parli'));
    await user.keyboard(']j');
    expect(screen.getByRole('heading', { name: 'Il materiale è pronto?' })).toBeTruthy();
    expect((screen.getByLabelText('A chi parli') as HTMLInputElement).value).toMatch(/\]j$/);
  });

  it('browser back/forward follow the URL', async () => {
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut');
    await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' });
    await user.click(screen.getByRole('button', { name: /^5\. Suono/ }));
    expect(await screen.findByRole('heading', { name: 'Come suona?' })).toBeTruthy();
    window.history.back();
    expect(await screen.findByRole('heading', { name: 'Che ritmo diamo a ogni storia?' })).toBeTruthy();
  });
});
