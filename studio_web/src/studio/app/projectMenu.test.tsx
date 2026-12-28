import { screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { StudioApi } from '../api/extras';
import { renderStudio, testDemoApi } from '../test/renderStudio';
import { resetGrantAttempts } from './directorGrant';
import { resetSessionMemory } from './sessionMemory';

const S = 'password-manager';
const URL_CUT = `/studio?demo=1&project=${S}&step=cut`;

afterEach(() => {
  resetSessionMemory();
  resetGrantAttempts();
});

/** The demo adapter seen as the real loopback Studio (mode «http»). */
function asLoopbackHttp(api: ReturnType<typeof testDemoApi>): StudioApi {
  return new Proxy(api, { get: (target, prop, receiver) => (prop === 'mode' ? 'http' : Reflect.get(target, prop, receiver)) });
}

async function openProjectMenu(user: ReturnType<typeof renderStudio>['user']) {
  await user.click(await screen.findByRole('button', { name: 'Menu del progetto' }));
  return screen.getByRole('menu', { name: 'Menu del progetto' });
}

describe('project menu', () => {
  it('switches «Chiedi in automatico al Director…» on the server', async () => {
    const api = testDemoApi();
    const save = vi.spyOn(api, 'saveSettings');
    const { user } = renderStudio(URL_CUT, api);
    let menu = await openProjectMenu(user);
    const item = within(menu).getByRole('menuitemcheckbox', { name: /Chiedi in automatico al Director le proposte del passo successivo/ });
    expect(item.getAttribute('aria-checked')).toBe('true');
    await user.click(item);
    const tree = await api.getTree(S);
    expect(save).toHaveBeenCalledWith(S, expect.any(Number), { auto_requests: false });
    await waitFor(async () => expect((await api.getTree(S)).settings.auto_requests).toBe(false));
    expect(tree.settings.auto_requests).toBe(false);
    menu = await openProjectMenu(user);
    expect(within(menu).getByRole('menuitemcheckbox', { name: /Chiedi in automatico/ }).getAttribute('aria-checked')).toBe('false');
  });

  it('offers «Annulla l’ultima azione» with the server label', async () => {
    const api = testDemoApi();
    await api.setStatus(S, [{ node_id: 'cu-a-bal', status: 'kept', expected_status_version: 0 }]);
    const undo = vi.spyOn(api, 'undo');
    const { user } = renderStudio(URL_CUT, api);
    const menu = await openProjectMenu(user);
    const item = within(menu).getByRole('menuitem', { name: /Annulla l’ultima azione/ });
    expect(item.textContent).toContain('Porta avanti “Bilanciato”');
    await user.click(item);
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(1));
    expect((await api.getTree(S)).nodes.find((n) => n.node_id === 'cu-a-bal')?.status).toBe('proposed');
  });
});

describe('AI Director pill', () => {
  it('offers «Attiva l’AI Director per questo progetto» with every take when it is off', async () => {
    const api = testDemoApi();
    api.demoImpl.setConnected(S, false);
    const grant = vi.spyOn(api.directorAccess!, 'grantDirector');
    const { user } = renderStudio(URL_CUT, api);
    await user.click(await screen.findByRole('button', { name: /^AI Director: non attivo/ }));
    await user.click(screen.getByRole('button', { name: "Attiva l'AI Director per questo progetto" }));
    const tree = await api.getTree(S);
    expect(grant).toHaveBeenCalledWith(S, tree.takes.map((t) => t.asset_id));
    await waitFor(async () => expect((await api.getTree(S)).director.active).toBe(true));
  });

  it('on loopback enables the project grant once, renews it for new takes, and respects «Revoca»', async () => {
    const demo = testDemoApi();
    demo.demoImpl.setConnected(S, false);
    const api = asLoopbackHttp(demo);
    const grant = vi.spyOn(demo.directorAccess!, 'grantDirector');
    const { user, queryClient } = renderStudio(`/studio?project=${S}&step=cut`, api);
    await waitFor(() => expect(grant).toHaveBeenCalledTimes(1));
    await waitFor(async () => expect((await demo.getTree(S)).director.active).toBe(true));
    // A new take: the grant no longer covers every take and is renewed by itself.
    await demo.demoImpl.uploadTakeSim(S, new File(['x'], 'nuovo.mp4', { type: 'video/mp4' }));
    await queryClient.invalidateQueries();
    await waitFor(() => expect(grant).toHaveBeenCalledTimes(2));
    const tree = await demo.getTree(S);
    expect(grant.mock.calls[1][1]).toEqual(tree.takes.map((t) => t.asset_id));
    // «Revoca»: remembered for this tab, never re-enabled automatically.
    await user.click(screen.getByRole('button', { name: /^AI Director:/ }));
    await user.click(screen.getByRole('menuitem', { name: /Revoca l’accesso/ }));
    await waitFor(async () => expect((await demo.getTree(S)).director.active).toBe(false));
    await queryClient.invalidateQueries();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(grant).toHaveBeenCalledTimes(2);
    expect(window.sessionStorage.getItem(`pausio.v3.director-revoked.${S}`)).toBe('1');
  });

  it('never auto-grants in the demo', async () => {
    const api = testDemoApi();
    api.demoImpl.setConnected(S, false);
    const grant = vi.spyOn(api.directorAccess!, 'grantDirector');
    renderStudio(URL_CUT, api);
    await screen.findByRole('button', { name: /^AI Director: non attivo/ });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(grant).not.toHaveBeenCalled();
  });
});
