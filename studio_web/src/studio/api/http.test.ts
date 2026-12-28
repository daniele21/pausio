import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { HttpProductionApi, HttpTakesApi, createHttpApi } from './http';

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

  it('starts take preparation through the existing library job endpoint', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(202, { status: 'running' }));
    const takes = new HttpTakesApi(fetchMock);
    await takes.prepareTakes('s', ['a1'], 'transcript');
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/library/job');
    expect(JSON.parse(init.body)).toMatchObject({ kind: 'transcript', session: 's', assets: ['a1'], language: 'it' });
  });
});
