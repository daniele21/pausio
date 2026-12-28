import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderStudio, testDemoApi } from '../test/renderStudio';
import type { Command } from './lookModel';
import { EMPTY_DRAFT, applySoundDraft, soundRows } from './soundModel';

const S = 'password-manager';
const URL = `/studio?demo=1&project=${S}&step=sound&node=so-a-did-dyn`;

async function openEditor(user: ReturnType<typeof renderStudio>['user']) {
  const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Dinamico' });
  await user.click(await within(sheet).findByRole('button', { name: 'Modifica…' }));
  const editor = await screen.findByRole('dialog', { name: 'Modifica “Dinamico”' });
  await within(editor).findByRole('heading', { name: /Eventi sonori/ });
  return editor;
}

const add = (id: string, bus: string, start: number, gain: number): Command => ({
  type: 'audio.add',
  payload: { clip: { id, asset_sha256: 'f'.repeat(64), filename: `${id}.wav`, start_ms: start, duration_ms: 600, gain_db: gain, bus } },
});

describe('sound model', () => {
  const commands: Command[] = [
    add('m1', 'music', 0, -20),
    add('a1', 'sfx', 2000, -10),
    { type: 'audio.clip.mix', payload: { clip_id: 'a1', gain_db: -12, muted: false } },
    add('a2', 'sfx', 9000, -14),
    { type: 'audio.remove', payload: { clip_id: 'a2' } },
    { type: 'audio.mixer.configure', payload: { voice_gain_db: 0, voice_muted: false, fx_gain_db: -6, fx_muted: false } },
  ];

  it('lists present placements with their effective gain', () => {
    expect(soundRows(commands).map((r) => [r.id, r.music, r.gainDb])).toEqual([
      ['m1', true, -20],
      ['a1', false, -12],
    ]);
  });

  it('writes the new gain on the add row and on later mixes, drops removed placements, keeps the rest', () => {
    const next = applySoundDraft(commands, { ...EMPTY_DRAFT, gains: { a1: -6 }, musicOn: false });
    expect(next).toEqual([
      { type: 'audio.add', payload: { clip: { ...(commands[1].payload.clip as object), gain_db: -6 } } },
      { type: 'audio.clip.mix', payload: { clip_id: 'a1', gain_db: -6, muted: false } },
      commands[3],
      commands[4],
      commands[5],
    ]);
    expect(applySoundDraft(commands, { ...EMPTY_DRAFT, removed: new Set(['a1']), musicGainDb: -24 })).toEqual([
      { type: 'audio.add', payload: { clip: { ...(commands[0].payload.clip as object), gain_db: -24 } } },
      commands[3],
      commands[4],
      commands[5],
    ]);
    expect(applySoundDraft(commands, EMPTY_DRAFT)).toEqual(commands);
  });
});

describe('SoundEditor', () => {
  it('turns the background music off with one commands replace', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    const commands = ((await api.getNode(S, 'so-a-did-dyn')).payload as { commands: Command[] }).commands;
    expect(soundRows(commands).filter((r) => r.music)).toHaveLength(1);
    await user.click(within(editor).getByRole('checkbox', { name: 'Sottofondo attivo' }));
    const expected = { kind: 'commands', mode: 'replace', commands: commands.filter((c) => (c.payload.clip as { bus?: string }).bus !== 'music') };
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['so-a-did-dyn'], expected, undefined, true));
    expect(within(editor).getAllByText('Sottofondo: tolto').length).toBeGreaterThan(0);
    await within(editor).findByText(/Verificata da Pausio/);
    await user.click(within(editor).getByRole('button', { name: 'Crea nuova proposta' }));
    await waitFor(() => expect(derive).toHaveBeenCalledWith(S, ['so-a-did-dyn'], expected, undefined));
    await waitFor(async () => {
      const created = (await api.getTree(S)).nodes.find((n) => n.derived_from === 'so-a-did-dyn');
      expect(created).toMatchObject({ stage: 'sound', parent_id: 'lk-a-did', origin: 'author', title: 'Dinamico · comandi' });
      expect(created?.metrics.has_music).toBe(false);
    });
  });

  it('changes an event gain and removes another, exactly', async () => {
    const api = testDemoApi();
    const derive = vi.spyOn(api, 'derive');
    const { user } = renderStudio(URL, api);
    const editor = await openEditor(user);
    const commands = ((await api.getNode(S, 'so-a-did-dyn')).payload as { commands: Command[] }).commands;
    const [first, second] = soundRows(commands).filter((r) => !r.music);
    fireEvent.change(within(editor).getByRole('slider', { name: 'Volume di Effetto a 0:02,4' }), { target: { value: '-6' } });
    await user.click(within(editor).getByRole('button', { name: 'Togli Effetto a 0:18,5' }));
    const expected = {
      kind: 'commands',
      mode: 'replace',
      commands: commands
        .filter((c) => (c.payload.clip as { id: string }).id !== second.id)
        .map((c) => ((c.payload.clip as { id: string }).id === first.id ? { type: c.type, payload: { clip: { ...(c.payload.clip as object), gain_db: -6 } } } : c)),
    };
    await waitFor(() => expect(derive).toHaveBeenLastCalledWith(S, ['so-a-did-dyn'], expected, undefined, true));
    const preview = within(editor).getByRole('complementary', { name: 'Anteprima e verifica' });
    expect(within(preview).getByText('Effetto a 0:02,4: −10 dB → −6 dB')).toBeTruthy();
    expect(within(preview).getByText('Togli: Effetto a 0:18,5')).toBeTruthy();
    // Undo inside the editor: «Rimetti» restores the event.
    await user.click(within(editor).getByRole('button', { name: 'Rimetti Effetto a 0:18,5' }));
    expect(within(preview).queryByText('Togli: Effetto a 0:18,5')).toBeNull();
  });

  it('«Ascolta» seeks the single player', async () => {
    const { user } = renderStudio(URL);
    const editor = await openEditor(user);
    expect(screen.getAllByText('Anteprima simulata · demo')).toHaveLength(1);
    await user.click(within(editor).getByRole('button', { name: 'Ascolta Effetto a 0:18,5' }));
    expect(within(editor).getByRole('button', { name: 'Pausa' })).toBeTruthy();
    expect(within(editor).getByText(/0:17 \/ 0:52/)).toBeTruthy();
  });

  it('offers no editor when a sound proposal has nothing placed', async () => {
    renderStudio(`/studio?demo=1&project=${S}&step=sound&node=so-a-min-none`);
    const sheet = await screen.findByRole('dialog', { name: 'Dettaglio: Senza suoni aggiunti' });
    expect(await within(sheet).findByText(/Non ci sono suoni piazzati da regolare/)).toBeTruthy();
    expect(within(sheet).queryByRole('button', { name: 'Modifica…' })).toBeNull();
  });
});
