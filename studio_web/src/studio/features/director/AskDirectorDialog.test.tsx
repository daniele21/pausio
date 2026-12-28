import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { mockClipboard, renderStudio, testDemoApi } from '../../test/renderStudio';

describe('Chiedi al Director', () => {
  it('stores the request in Pausio and copies the chat message', async () => {
    const api = testDemoApi();
    const spy = vi.spyOn(api, 'createRequest');
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=look', api);
    const clipboard = mockClipboard();
    await user.click(await screen.findByRole('button', { name: 'Chiedi al Director…' }));
    const dialog = screen.getByRole('dialog', { name: 'Chiedi al Director' });
    await user.selectOptions(within(dialog).getByLabelText('Per'), 'cu-a-nat');
    await user.click(within(dialog).getByRole('button', { name: 'Più sobrio' }));
    expect(within(dialog).getByRole('button', { name: 'Più sobrio' }).getAttribute('aria-pressed')).toBe('true');
    await user.type(within(dialog).getByLabelText(/Indicazioni/), ', niente zoom');
    await user.click(within(dialog).getByRole('button', { name: 'Invia richiesta' }));

    expect(spy).toHaveBeenCalledWith('password-manager', 'look', 'cu-a-nat', 'proposals', 'Più sobrio, niente zoom');
    const request = await spy.mock.results[0].value;
    await waitFor(() => expect(clipboard).toHaveBeenCalledWith(request.chat_message));
    expect(await screen.findByText(/Richiesta inviata\. Messaggio copiato/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Chiedi al Director' })).toBeNull());
  });

  it('asks for a new version of a proposal from its detail', async () => {
    const api = testDemoApi();
    const spy = vi.spyOn(api, 'createRequest');
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=look&node=lk-a-did', api);
    mockClipboard();
    await user.click(await screen.findByRole('button', { name: 'Chiedi una nuova versione al Director' }));
    const dialog = screen.getByRole('dialog', { name: 'Chiedi al Director' });
    expect(within(dialog).getByRole('radio', { name: /Una nuova versione di «Didattico»/ })).toHaveProperty('checked', true);
    await user.click(within(dialog).getByRole('button', { name: 'Più corto' }));
    await user.click(within(dialog).getByRole('button', { name: 'Invia richiesta' }));
    expect(spy).toHaveBeenCalledWith('password-manager', 'look', 'lk-a-did', 'variant', 'Più corto');
  });

  it('closes with Esc and returns focus to the opener', async () => {
    const { user } = renderStudio('/studio?demo=1&project=password-manager&step=cut');
    const opener = await screen.findByRole('button', { name: 'Chiedi al Director…' });
    await user.click(opener);
    expect(screen.getByRole('dialog', { name: 'Chiedi al Director' })).toBeTruthy();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Chiedi al Director' })).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});
