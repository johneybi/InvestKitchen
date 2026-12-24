import type { ApiTransport } from '../../../packages/investkitchen-client/apiClient';

type NativeReply = { status: number; body: string };
type Invoke = (method: string, args: Record<string, unknown>) => Promise<NativeReply>;

export function createNativeTransport(invoke: Invoke): ApiTransport {
  async function send(method: string, path: string, body: unknown, signal: AbortSignal) {
    signal.throwIfAborted();
    const reply = await invoke('local_request', { method, path, body });
    signal.throwIfAborted();
    return new Response(reply.status === 204 ? null : reply.body, { status: reply.status });
  }
  return {
    profile: 'product',
    get(path, { signal }) { return send('GET', path, null, signal); },
    postLocal(path, data, signal) { return send('POST', path, data, signal); },
    localSession(operation, credentials, signal) {
      const suffix = operation === 'refresh' || operation === 'logout' ? '/' + operation : '';
      return send(operation === 'status' ? 'GET' : 'POST', '/api/v1/local-session' + suffix,
        operation === 'login' ? credentials : null, signal);
    },
  };
}
