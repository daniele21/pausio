import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderStudio, testDemoApi } from '../test/renderStudio';
import { captionCues, captionEdit, lookElements, withoutElements, type Command } from './lookModel';

const S = 'password-manager';
const URL = `/studio?demo=1&project=${S}&step=look&node=lk-a-did`;

async function openEditor(user: ReturnType<typeof renderStudio>['user']) {
  const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Didattico' });
  await user.click(await within(sheet).findByRole('button', { name: 'Modifica…' }));
  const editor = await screen.findByRole('dialog', { name: 'Modifica “Didattico”' });
  await within(editor).findByRole('tablist', { name: 'Cosa modifichi' });
  return editor;
}

const sources: Command = {
  type: 'caption.sources.set',
  payload: {
    style: 'compact_vivo',
    sources: [
      { sha256: 'a', cues: [{ id: 'c1', start_ms: 0, end_ms: 900, text: 'Ciao' }, { id: 'c2', start_ms: 900, end_ms: 1800, text: 'a tutti' }] },
      { sha256: 'b', cues: [{ id: 'c3', start_ms: 100, end_ms: 700, text: 'oggi' }] },
    ],
  },
};

describe('look model', () => {
  it('flattens the cues of the last caption.sources.set like the server cue_index and applies later corrections', () => {
    const cues = captionCues([sources, { type: 'caption.correct', payload: { caption_id: 'c2', text: 'a voi', keep_word_timing: true } }]);
    expect(cues?.map((c) => [c.index, c.id, c.assetId, c.text])).toEqual([
      [0, 'c1', 'a', 'Ciao'],
      [1, 'c2', 'a', 'a voi'],
      [2, 'c3', 'b', 'oggi'],
    ]);
    expect(captionCues([{ type: 'style.profile.apply', payload: {} }])).toBeNull();
  });

  it('one corrected cue is caption_text; several are the same caption.correct commands appended', () => {
    const cues = captionCues([sources]) ?? [];
    expect(captionEdit(cues, { 2: ' Oggi ' }).edit).toEqual({ kind: 'caption_text', cue_index: 2, text: 'Oggi' });
    expect(captionEdit(cues, { 0: 'Salve', 2: 'Oggi' }).edit).toEqual({
      kind: 'commands',
      mode: 'append',
      commands: [
        { type: 'caption.correct', payload: { caption_id: 'c1', text: 'Salve', keep_word_timing: true } },
        { type: 'caption.correct', payload: { caption_id: 'c3', text: 'Oggi', keep_word_timing: true } },
      ],
    });
    expect(captionEdit(cues, { 0: 'Ciao {b}' })).toMatchObject({ edit: null, error: expect.stringContaining('graffe') });
    expect(captionEdit(cues, { 0: 'Ciao' })).toEqual({ edit: null, error: null, changed: 0 });
  });

  it('removing an element drops its add, update and remove commands and nothing else', () => {
    const commands: Command[] = [
      sources,
      { type: 'scene.template.add', payload: { scene: { id: 's1', template: 'floating_insight', start_ms: 0, duration_ms: 2000, content: { title: 'Uno' } } } },
      { type: 'graphic.overlay.add', payload: { graphic: { id: 'g1', segment_id: 'k1', start_ms: 100, end_ms: 900, text: 'Due' } } },
      { type: 'scene.template.update', payload: { scene: { id: 's1', template: 'floating_insight', start_ms: 0, duration_ms: 2500, content: { title: 'Uno!' } } } },
      { type: 'style.outro.set', payload: { template: 'A', text: 'Seguimi' } },
      { type: 'video.transform.add', payload: { effect: { id: 'e1', segment_id: 'k1', start_ms: 0, end_ms: 800, kind: 'slow_push' } } },
      { type: 'video.transform.remove', payload: { effect_id: 'e1' } },
    ];
    expect(lookElements(commands).map((e) => e.key)).toEqual(['scene.template:s1', 'graphic.overlay:g1', 'outro']);
    expect(withoutElements(commands, new Set(['scene.template:s1', 'outro']))).toEqual([commands[0], commands[2], commands[5], commands[6]]);
  });
});

describe('LookEditor', () => {
  it('corrects one cue with caption_text (dry run, then the new proposal)', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    expect(within(editor).getByRole('tab', { name: 'Sottotitoli' }).getAttribute('aria-selected')).toBe('true');
    const cue = within(editor).getByRole('textbox', { name: 'Sottotitolo 1' });
    fireEvent.change(cue, { target: { value: 'Quante password ricicli ogni anno?' } });
    const expected = { kind: 'caption_text', cue_index: 0, text: 'Quante password ricicli ogni anno?' };
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['lk-a-did'], expected, undefined, true));
    await within(editor).findByText(/Verificata da Pausio/);
    await user.click(within(editor).getByRole('button', { name: 'Crea nuova proposta' }));
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['lk-a-did'], expected, undefined));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: /Modifica/ })).toBeNull());
    const created = (await api.getTree(S)).nodes.find((n) => n.derived_from === 'lk-a-did');
    expect(created).toMatchObject({ stage: 'look', parent_id: 'cu-a-nat', origin: 'author', title: 'Didattico · sottotitoli' });
    const payload = (await api.getNode(S, created?.node_id ?? '')).payload as { commands: Command[] };
    expect(payload.commands.at(-1)).toEqual({ type: 'caption.correct', payload: { caption_id: 'cap-1', text: expected.text, keep_word_timing: true } });
  });

  it('several cues go into one proposal; invalid text is blocked before any request', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    fireEvent.change(within(editor).getByRole('textbox', { name: 'Sottotitolo 1' }), { target: { value: 'Prima {riga}' } });
    expect(await within(editor).findByText(/Le parentesi graffe/, { selector: '.ps-banner__text' })).toBeTruthy();
    expect((within(editor).getByRole('button', { name: 'Crea nuova proposta' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(editor).getByRole('textbox', { name: 'Sottotitolo 1' }), { target: { value: 'Prima riga' } });
    fireEvent.change(within(editor).getByRole('textbox', { name: 'Sottotitolo 2' }), { target: { value: 'Seconda riga' } });
    await waitFor(() =>
      expect(derive).toHaveBeenLastCalledWith(
        S,
        ['lk-a-did'],
        {
          kind: 'commands',
          mode: 'append',
          commands: [
            { type: 'caption.correct', payload: { caption_id: 'cap-1', text: 'Prima riga', keep_word_timing: true } },
            { type: 'caption.correct', payload: { caption_id: 'cap-2', text: 'Seconda riga', keep_word_timing: true } },
          ],
        },
        undefined,
        true,
      ),
    );
    expect(derive.mock.calls.some((call) => JSON.stringify(call[2]).includes('{riga}'))).toBe(false);
    // One kind of change per proposal: the other tabs are locked until this one is reset.
    await user.click(within(editor).getByRole('tab', { name: 'Stile' }));
    expect(within(editor).getByText('Hai già una modifica in «Sottotitoli»')).toBeTruthy();
    expect(within(editor).getByRole('radio', { name: /Clean Tech/ }).matches(':disabled')).toBe(true);
    await user.click(within(editor).getByRole('button', { name: 'Annulla la modifica in «Sottotitoli»' }));
    expect(within(editor).getByRole('radio', { name: /Clean Tech/ }).matches(':disabled')).toBe(false);
  });

  it('applies another style with brand', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    await user.click(within(editor).getByRole('tab', { name: 'Stile' }));
    expect(within(editor).getByRole('radio', { name: 'Ibrida Avorio (attuale)' })).toHaveProperty('checked', true);
    await user.click(within(editor).getByRole('radio', { name: /Clean Tech/ }));
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['lk-a-did'], { kind: 'brand', style_profile: 'clean_tech' }, undefined, true));
    expect(within(editor).getByText('Ibrida Avorio → Clean Tech')).toBeTruthy();
    await within(editor).findByText(/Verificata da Pausio/);
    await user.click(within(editor).getByRole('button', { name: 'Crea nuova proposta' }));
    await waitFor(async () => expect((await api.getTree(S)).nodes.find((n) => n.derived_from === 'lk-a-did')?.metrics.style_label).toBe('Clean Tech'));
  });

  it('removes an element with commands replace and leaves additions to the Director', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    const commands = ((await api.getNode(S, 'lk-a-did')).payload as { commands: Command[] }).commands;
    await user.click(within(editor).getByRole('tab', { name: 'Elementi' }));
    const remove = within(editor).getAllByRole('button', { name: /^Togli: Scena/ })[0];
    await user.click(remove);
    const kept = commands.filter((c) => !(c.type === 'scene.template.add' && (c.payload.scene as { id: string }).id === 'scena-1'));
    expect(kept.length).toBe(commands.length - 1);
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['lk-a-did'], { kind: 'commands', mode: 'replace', commands: kept }, undefined, true));
    expect(within(editor).getByRole('button', { name: /^Rimetti: Scena/ })).toBeTruthy();
    await user.click(within(editor).getByRole('button', { name: 'Chiedi al Director un elemento…' }));
    expect(await screen.findByRole('dialog', { name: 'Chiedi al Director' })).toBeTruthy();
  });

  it('explains why captions cannot be edited when the look has no explicit cues', async () => {
    const api = testDemoApi();
    const original = api.getNode.bind(api);
    vi.spyOn(api, 'getNode').mockImplementation(async (session, nodeId, sections) => {
      const detail = await original(session, nodeId, sections);
      if (nodeId === 'lk-a-did') detail.payload = { ...detail.payload, commands: (detail.payload.commands as Command[]).filter((c) => !c.type.startsWith('caption.')) };
      return detail;
    });
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    await user.click(within(editor).getByRole('tab', { name: 'Sottotitoli' }));
    expect(within(editor).getByText('Qui non ci sono testi da correggere')).toBeTruthy();
    expect(within(editor).queryByRole('textbox', { name: /Sottotitolo/ })).toBeNull();
    await user.click(within(editor).getByRole('button', { name: 'Chiedi al Director…' }));
    expect(await screen.findByRole('dialog', { name: 'Chiedi al Director' })).toBeTruthy();
  });

  it('switches tabs with the arrow keys', async () => {
    const { user } = renderStudio(URL);
    const editor = await openEditor(user);
    within(editor).getByRole('tab', { name: 'Sottotitoli' }).focus();
    await user.keyboard('{ArrowRight}');
    expect(document.activeElement).toBe(within(editor).getByRole('tab', { name: 'Stile' }));
    expect(within(editor).getByRole('tabpanel', { name: 'Stile' })).toBeTruthy();
    await user.keyboard('{End}');
    expect(within(editor).getByRole('tab', { name: 'Elementi' }).getAttribute('aria-selected')).toBe('true');
  });
});
