import type { ApiTransport } from '../../../packages/investkitchen-client/apiClient';

const sessionPath = '/api/v1/local-session';
const tokenPattern = /^[a-zA-Z0-9_-]{32,64}$/;
const writePath = /^\/api\/v1\/(?:market-import\/previews|manual-portfolio\/previews|knowledge-source\/previews|web-thesis\/previews|watchlist\/previews|reviews\/[A-Za-z0-9_-]{43}\/decisions)$/;

async function send(path: string, init: RequestInit) {
  return fetch(path, {
    ...init, credentials: 'same-origin', mode: 'same-origin', redirect: 'error', cache: 'no-store',
  });
}

export function createBrowserTransport(): ApiTransport {
  let csrf = '';
  let sessionQueue: Promise<unknown> = Promise.resolve();

  return {
    profile: 'product',
    get(path, { signal }) {
      const url = new URL(path, location.origin);
      if (!path.startsWith('/') || url.origin !== location.origin ||
          (!url.pathname.startsWith('/api/v1/') && url.pathname !== '/healthz')) {
        return Promise.reject(new Error('Only local API paths are supported'));
      }
      return send(url.pathname + url.search, { signal, headers: { Accept: 'application/json' } });
    },
    postLocal(path, data, signal) {
      if (!writePath.test(path)) return Promise.reject(new Error('Unsupported local write path'));
      return send(path, { method: 'POST', signal, body: JSON.stringify(data), headers: {
        Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
      } });
    },
    localSession(operation, credentials, signal) {
      async function perform(): Promise<Response> {
        const headers = new Headers({ Accept: 'application/json' });
        const suffix = operation === 'refresh' || operation === 'logout' ? '/' + operation : '';
        if (operation === 'login') headers.set('Content-Type', 'application/json');
        if (suffix && csrf) headers.set('X-CSRF-Token', csrf);
        const response = await send(sessionPath + suffix, {
          signal,
          headers,
          method: operation === 'status' ? 'GET' : 'POST',
          body: operation === 'login' ? JSON.stringify(credentials) : undefined,
        });
        if (response.status === 401 || (operation === 'logout' && response.ok)) csrf = '';
        if (!response.ok || operation === 'logout') return response;

        const data = await response.json();
        if (typeof data?.csrf !== 'string' || !tokenPattern.test(data.csrf)) {
          csrf = '';
          return new Response(null, { status: 502 });
        }
        const { csrf: next, ...view } = data;
        csrf = next;
        return Response.json(view, { status: response.status });
      }

      const queued = sessionQueue.then(perform);
      sessionQueue = queued.catch(() => {});
      return queued;
    },
  };
}
