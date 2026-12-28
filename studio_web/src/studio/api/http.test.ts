import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { HttpProductionApi, createHttpApi } from './http';

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('HTTP adapter', () => {
  it('sends GET query strings with the Studio client header', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(200, { schema_version: 3, unchanged: true, tree_version: 3 }));
    const api = new HttpProductionApi(fetchMock);
    await api.getTree('demo project', 3);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/v3/tree?session=demo+project&since_version=3');
    expect(init).toMatchObject({ method: 'GET', headers: { 'X-Pausio-Client': 'studio' } });

    await api.getNode('s', 'n1', ['text', 'clips']);
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v3/node?session=s&node_id=n1&sections=text%2Cclips');
  });

  it('posts JSON bodies matching the contract', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(200, {}));
    const api = new HttpProductionApi(fetchMock);
    await api.setStatus('s', [{ node_id: 'a', status: 'kept', expected_status_version: 2 }]);
    await api.approveFinals('s', [{ leaf_node_id: 'l', composed_digest: 'd' }]);
    await api.createRequest('s', 'look', null, 'proposals', 'nota');
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/v3/status');
    expect(init.headers).toMatchObject({ 'X-Pausio-Client': 'studio', 'Content-Type': 'application/json' });
    expect(JSON.parse(init.body)).toEqual({ session: 's', changes: [{ node_id: 'a', status: 'kept', expected_status_version: 2 }] });
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v3/finals/approve');
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({ session: 's', stage: 'look', target_node_id: null, kind: 'proposals', note: 'nota' });
  });

  it('turns the server error body into ApiError', async () => {
    const body = { error: 'La proposta è cambiata.', code: 'stale_version', latest: { status_version: 3 } };
    const api = new HttpProductionApi(vi.fn().mockResolvedValue(jsonResponse(409, body)));
    const error = await api.setStatus('s', []).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: 'stale_version', message: 'La proposta è cambiata.' });
    expect(error.body.latest).toEqual({ status_version: 3 });
  });

  it('never fakes success: 501, 429 and network failures surface as errors', async () => {
    const notImplemented = new HttpProductionApi(vi.fn().mockResolvedValue(new Response('', { status: 501 })));
    await expect(notImplemented.listProjects()).rejects.toMatchObject({ status: 501, code: 'not_implemented' });
    const limited = new HttpProductionApi(vi.fn().mockResolvedValue(new Response('', { status: 429 })));
    await expect(limited.listProjects()).rejects.toMatchObject({ status: 429, code: 'rate_limited' });
    const offline = new HttpProductionApi(vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(offline.listProjects()).rejects.toMatchObject({ status: 0, code: 'internal' });
  });

  it('builds same-origin media URLs', () => {
    const api = createHttpApi(vi.fn());
    expect(api.mediaUrl('s', { node_id: 'n', kind: 'preview' })).toBe('/api/v3/media?session=s&node_id=n&kind=preview');
    expect(api.mediaUrl('s', { leaf_node_id: 'l', kind: 'export' })).toBe('/api/v3/media?session=s&leaf_node_id=l&kind=export');
  });

  it('prepares takes with one call to the v3 endpoint (the server chains the kinds)', async () => {
    const result = { started: true, steps: [{ kind: 'transcript', asset_ids: ['a1'] }], takes: [], preparation: {} };
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(200, result));
    const api = new HttpProductionApi(fetchMock);
    await expect(api.prepareTakes('s')).resolves.toEqual(result);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v3/takes/prepare');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ session: 's' });
    await api.prepareTakes('s', ['a1'], ['transcript']);
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ session: 's', asset_ids: ['a1'], kinds: ['transcript'] });
    const busy = new HttpProductionApi(vi.fn().mockResolvedValue(jsonResponse(409, { error: 'Un’altra elaborazione è in corso.', code: 'busy' })));
    await expect(busy.prepareTakes('s')).rejects.toMatchObject({ status: 409, code: 'busy' });
  });

  it('posts author proposals, settings and undo with the contract field names', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(200, {}));
    const api = new HttpProductionApi(fetchMock);
    const draft = { title: 'Senza suoni aggiunti', summary: 'Solo la voce originale.', rationale: 'Scelta.', tradeoffs: '', settings: { music: null, intensity: 'off' }, commands: [] };
    await api.propose('s', 'sound', 'lk-1', [draft]);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v3/propose');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ session: 's', stage: 'sound', parent_id: 'lk-1', proposals: [draft] });
    await api.propose('s', 'story', null, [draft], { dryRun: true, answersRequestId: 'rq-1' });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toMatchObject({ parent_id: null, dry_run: true, answers_request_id: 'rq-1' });
    await api.saveSettings('s', 7, { auto_requests: false });
    expect(fetchMock.mock.calls[2][0]).toBe('/api/v3/settings');
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({ session: 's', expected_tree_version: 7, settings: { auto_requests: false } });
    await api.undo('s', 12);
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({ session: 's', expected_event_seq: 12 });
  });

  it('grants the project Director on every take and revokes it', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse(200, { active: true }));
    const api = createHttpApi(fetchMock);
    await api.directorAccess?.grantDirector('s', ['a', 'b']);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/library/grant-session');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ session: 's', assets: ['a', 'b'], text: true, prepare: true, director: 'full', project: true });
    await api.directorAccess?.revokeDirector('s');
    expect(fetchMock.mock.calls[1][0]).toBe('/api/library/revoke-session');
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({});
  });
});
