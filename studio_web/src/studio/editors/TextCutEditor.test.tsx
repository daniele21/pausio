import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '../api/client';
import type { ProposeResult, WordRef } from '../api/v3';
import { renderStudio, testDemoApi } from '../test/renderStudio';

const S = 'password-manager';
const TAKE_01 = '74ee5a187d2a2b658edad85532be5d79087b15d62f09b03094bd4a9085261ef7';
const TAKE_02 = '4f0295bf0f5aefd05ec1a7c32af2c348e334cfaa610a913dd2b045a4519da586';
const URL = `/studio?demo=1&project=${S}&step=cut&node=cu-a-nat`;

async function openEditor(user: ReturnType<typeof renderStudio>['user']) {
  const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Naturale' });
  await user.click(await within(sheet).findByRole('button', { name: 'Modifica…' }));
  const editor = await screen.findByRole('dialog', { name: 'Modifica “Naturale”' });
  await within(editor).findByRole('listbox', { name: 'Testo: parole e pause' });
  return editor;
}

async function wordsOf(api: ReturnType<typeof testDemoApi>): Promise<WordRef[]> {
  return (await api.getNode(S, 'cu-a-nat', ['words'])).sections.words ?? [];
}

describe('TextCutEditor', () => {
  it('cuts the selected words on their exact word clock, validates with a dry run, creates the sibling and offers «Annulla»', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const undo = vi.spyOn(api, 'undo');
    const before = (await api.getTree(S)).nodes.find((n) => n.node_id === 'cu-a-nat');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    expect(within(editor).getByText("Le modifiche creano una nuova proposta; l'originale resta.")).toBeTruthy();
    const ehm = (await wordsOf(api)).find((w) => w.text === 'ehm,' && w.asset_id === TAKE_02) as WordRef;

    await user.click(within(editor).getAllByRole('option', { name: /^ehm,/ })[0]);
    await user.click(within(editor).getByRole('button', { name: 'Taglia' }));
    const expected = { kind: 'cut_range', asset_id: TAKE_02, start_ms: ehm.start_ms, end_ms: ehm.end_ms, cut_kind: 'editorial' };
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['cu-a-nat'], expected, undefined, true));
    expect(await within(editor).findByText(/Verificata da Pausio/)).toBeTruthy();
    // Preview of what will change: removed text, duration before → after, the extra join.
    const preview = within(editor).getByRole('complementary', { name: 'Anteprima e verifica' });
    expect(within(preview).getByText('«ehm,»')).toBeTruthy();
    expect(within(preview).getByText(/0:52 → 0:52 \(−0,4 s\)/)).toBeTruthy();
    expect(within(preview).getByText('+1 da ascoltare')).toBeTruthy();

    await user.click(within(editor).getByRole('button', { name: 'Crea nuova proposta' }));
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['cu-a-nat'], expected, undefined));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /Modifica/ })).toBeNull());
    expect(screen.queryByRole('dialog', { name: 'Dettaglio: Naturale' })).toBeNull();

    const tree = await api.getTree(S);
    const created = tree.nodes.find((n) => n.derived_from === 'cu-a-nat');
    expect(created).toMatchObject({ origin: 'author', actor: 'studio', parent_id: 'st-a', stage: 'cut', status: 'proposed', title: 'Naturale · taglio' });
    // Selected on the board.
    await waitFor(() => expect(document.querySelector(`[data-card-id="${created?.node_id}"]`)?.className).toContain('is-highlighted'));

    const toasts = document.querySelector('.ps-toasts') as HTMLElement;
    expect(within(toasts).getByText(/Nuova proposta creata/)).toBeTruthy();
    const result = (await derive.mock.results.at(-1)?.value) as ProposeResult;
    await user.click(within(toasts).getByRole('button', { name: 'Annulla' }));
    await waitFor(() => expect(undo).toHaveBeenCalledWith(S, result.tree_version));
    await waitFor(async () => expect((await api.getTree(S)).nodes.find((n) => n.node_id === created?.node_id)?.status).toBe('discarded'));
    // The original never changed.
    expect((await api.getTree(S)).nodes.find((n) => n.node_id === 'cu-a-nat')).toMatchObject({ status: before?.status, status_version: before?.status_version });
  });

  it('works from the keyboard: arrows move, Shift extends, Canc stages the cut', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    const words = await wordsOf(api);
    const list = within(editor).getByRole('listbox');
    list.focus();
    await user.keyboard('{ArrowRight}');
    expect(list.getAttribute('aria-activedescendant')).toMatch(/-0$/);
    await user.keyboard('{Shift>}{ArrowRight}{ArrowRight}{/Shift}');
    const selected = within(list)
      .getAllByRole('option')
      .filter((o) => o.getAttribute('aria-selected') === 'true')
      .map((o) => o.textContent);
    expect(selected).toEqual(['Quante', 'password', 'hai']);
    await user.keyboard('{Delete}');
    await waitFor(() =>
      expect(derive).toHaveBeenCalledWith(S, ['cu-a-nat'], { kind: 'cut_range', asset_id: TAKE_02, start_ms: words[0].start_ms, end_ms: words[2].end_ms, cut_kind: 'editorial' }, undefined, true),
    );
    expect(words.slice(0, 3).map((w) => w.text)).toEqual(['Quante', 'password', 'hai']);
  });

  it('restores a removed piece with restore_cut and changes speed/mute with speed', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    await user.click(within(editor).getByRole('option', { name: /^Già tolto: pausa di 1,1 s/ }));
    await user.keyboard('{Enter}');
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['cu-a-nat'], { kind: 'restore_cut', cut_id: 'c1' }, undefined, true));
    expect(await within(editor).findByText(/Verificata da Pausio/)).toBeTruthy();

    const troppe = (await wordsOf(api)).find((w) => w.text === 'troppe.') as WordRef;
    await user.click(within(editor).getAllByRole('option', { name: /^troppe\./ })[0]);
    expect(within(editor).getByText(/sostituisci quella in sospeso/)).toBeTruthy();
    await user.click(within(editor).getByRole('button', { name: 'Velocità…' }));
    await user.click(within(editor).getByRole('radio', { name: '1,25×' }));
    await user.click(within(editor).getByRole('checkbox', { name: 'Audio muto' }));
    await user.click(within(editor).getByRole('button', { name: 'Applica' }));
    await waitFor(() =>
      expect(derive).toHaveBeenLastCalledWith(S, ['cu-a-nat'], { kind: 'speed', asset_id: TAKE_02, start_ms: troppe.start_ms, end_ms: troppe.end_ms, speed_pct: 125, muted: true }, undefined, true),
    );
  });

  it('never cuts where word timing is unknown', async () => {
    const api = testDemoApi();
    const original = api.getNode.bind(api);
    vi.spyOn(api, 'getNode').mockImplementation(async (session, nodeId, sections) => {
      const detail = await original(session, nodeId, sections);
      if (detail.sections.words) detail.sections.words = detail.sections.words.filter((w) => w.asset_id !== TAKE_01);
      if (detail.sections.evidence) detail.sections.evidence = { takes: [{ asset_id: TAKE_02, transcript: true }, { asset_id: TAKE_01, transcript: false }] };
      return detail;
    });
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    expect(within(editor).getByText('Alcune frasi non hanno parole allineate')).toBeTruthy();
    await user.click(within(editor).getAllByRole('option', { name: /^Frase senza parole allineate/ })[0]);
    expect(within(editor).getByText('parole non allineate: taglio non consentito qui')).toBeTruthy();
    expect((within(editor).getByRole('button', { name: 'Taglia' }) as HTMLButtonElement).disabled).toBe(true);
    await user.keyboard('{Delete}');
    expect(derive).not.toHaveBeenCalled();
    // Speed on the whole phrase stays possible (no new edge inside a word).
    expect((within(editor).getByRole('button', { name: 'Velocità…' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('shows the server dry-run errors inline and keeps «Crea nuova proposta» disabled', async () => {
    const api = testDemoApi();
    vi.spyOn(api, 'derive').mockResolvedValue({
      dry_run: true,
      created: [],
      errors: [{ index: 0, field: 'clips[1]', message: 'Il nuovo taglio a 5120 ms del take cade dentro una parola verificata: sposta il bordo fuori dalla parola.' }],
      tree_version: 42,
    });
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    await user.click(within(editor).getAllByRole('option', { name: /^ehm,/ })[0]);
    await user.click(within(editor).getByRole('button', { name: 'Taglia' }));
    expect(await within(editor).findByText('Pausio non accetta questa modifica')).toBeTruthy();
    expect(within(editor).getByText(/cade dentro una parola verificata/)).toBeTruthy();
    expect(within(editor).getByText('clips[1]')).toBeTruthy();
    expect((within(editor).getByRole('button', { name: 'Crea nuova proposta' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the indexed errors when the creation itself is refused', async () => {
    const api = testDemoApi();
    const real = api.derive.bind(api);
    vi.spyOn(api, 'derive').mockImplementation((session, ids, edit, title, dryRun) => {
      if (dryRun) return real(session, ids, edit, title, dryRun);
      return Promise.reject(new ApiError(400, { error: 'Porta avanti prima la proposta di partenza.', code: 'validation', details: [{ index: 0, field: 'node_ids[0]', message: 'Porta avanti prima la proposta di partenza.' }] }));
    });
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    await user.click(within(editor).getAllByRole('option', { name: /^ehm,/ })[0]);
    await user.click(within(editor).getByRole('button', { name: 'Taglia' }));
    await within(editor).findByText(/Verificata da Pausio/);
    await user.click(within(editor).getByRole('button', { name: 'Crea nuova proposta' }));
    expect(await within(editor).findByText('Pausio non ha creato la proposta')).toBeTruthy();
    expect(within(editor).getByText('node_ids[0]')).toBeTruthy();
    expect(screen.getByRole('dialog', { name: 'Modifica “Naturale”' })).toBeTruthy();
  });

  it('traps focus, closes with Esc when clean and asks before discarding unsaved changes', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    let editor = await openEditor(user);
    // Focus starts on «Chiudi» and Tab never leaves the drawer.
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Chiudi');
    for (let i = 0; i < 25; i += 1) {
      await user.tab();
      expect(editor.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Modifica “Naturale”' })).toBeNull());
    expect(screen.getByRole('dialog', { name: 'Dettaglio: Naturale' })).toBeTruthy();

    editor = await openEditor(user);
    await user.click(within(editor).getAllByRole('option', { name: /^ehm,/ })[0]);
    await user.click(within(editor).getByRole('button', { name: 'Taglia' }));
    await user.keyboard('{Escape}');
    const confirm = await screen.findByRole('dialog', { name: 'Scartare la modifica?' });
    expect(document.activeElement).toBe(within(confirm).getByRole('button', { name: 'Continua a modificare' }));
    await user.click(within(confirm).getByRole('button', { name: 'Continua a modificare' }));
    expect(screen.getByRole('dialog', { name: 'Modifica “Naturale”' })).toBeTruthy();
    expect(within(editor).getByText('Togli')).toBeTruthy();

    await user.click(within(editor).getByRole('button', { name: 'Chiudi' }));
    await user.click(await screen.findByRole('button', { name: 'Scarta la modifica' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Modifica “Naturale”' })).toBeNull());
    expect(derive.mock.calls.every((call) => call[4] === true)).toBe(true);
    expect((await api.getTree(S)).nodes.some((n) => n.derived_from === 'cu-a-nat')).toBe(false);
  });

  it('keeps a single player: the detail sheet releases its own while the editor is open', async () => {
    const { user } = renderStudio(URL);
    await openEditor(user);
    expect(screen.getAllByText('Anteprima simulata · demo')).toHaveLength(1);
  });
});
