export const menu = [
  ['today', '오늘'],
  ['chat', 'AI 대화'],
  ['interest', '관심 목록'],
  ['research', '리서치'],
  ['accounts', '내 계좌'],
  ['knowledge', '지식'],
] as const;

export const phases = [
  ['preopen', '장전'],
  ['intraday', '장중'],
  ['close', '마감'],
] as const;

type Page = typeof menu[number][0] | 'settings' | 'status';
export type Phase = typeof phases[number][0];
export type MarketView = {
  materials?: boolean;
  comparison?: boolean;
  source?: string;
};
export type Route = MarketView & {
  page: Page;
  date?: string;
  phase?: Phase;
  edition?: string;
  candidate?: string;
  context?: { kind: 'account' | 'thesis' | 'source'; ref: string; version?: number };
};

const day = /^\d{4}-\d\d-\d\d$/;
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const sourceId = /^[A-Za-z0-9_-]{1,64}$/;
const symbol = /^KRX:[0-9A-Z]{6}$/;
const contextPart = /^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$/;
export const exampleDate = '2026-06-05';
export const exampleMode = () => import.meta.env.DEV || new URLSearchParams(location.search).get('mode') === 'example';

export function marketDate() {
  const fields = new Intl.DateTimeFormat('en', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts();
  return ['year', 'month', 'day'].map((key) => fields.find(({ type }) => type === key)?.value).join('-');
}

export function readRoute(hash: string): Route {
  const [path, query] = hash.replace(/^#\//, '').split('?', 2);
  const page = menu.find(([key]) => key === path)?.[0] ??
    (path === 'settings' || path === 'status' ? path : 'today');
  if (page !== 'today' && page !== 'chat') return { page };
  const params = new URLSearchParams(query);
  const kind = params.get('context');
  const ref = params.get('ref') ?? '';
  const version = Number(params.get('version'));
  let context: Route['context'];
  if (page === 'chat') {
    if (kind === 'account' && contextPart.test(ref)) context = { kind, ref };
    if (kind === 'source' && contextPart.test(ref)) context = { kind, ref };
    if (kind === 'thesis' && contextPart.test(ref) && Number.isSafeInteger(version) && version > 0) context = { kind, ref, version };
  }
  const date = params.get('date') ?? '';
  const editionId = params.get('edition') ?? '';
  const edition = uuid.test(editionId) ? editionId : undefined;
  const candidate = params.get('candidate') ?? '';
  const materials = params.get('materials');
  const source = params.get('source') ?? '';
  return {
    page,
    date: day.test(date) ? date : undefined,
    phase: phases.find(([key]) => key === params.get('phase'))?.[0],
    edition,
    candidate: edition && symbol.test(candidate) ? candidate : undefined,
    ...(!edition && context && { context }),
    ...(edition && (materials === '0' || materials === '1') && { materials: materials === '1' }),
    ...(edition && params.get('comparison') === '1' && { comparison: true }),
    ...(edition && sourceId.test(source) && { source }),
  };
}

export function href(route: Route): string {
  const params = new URLSearchParams();
  for (const key of ['date', 'phase', 'edition', 'candidate'] as const) {
    const value = route[key];
    if (value) params.set(key, value);
  }
  if (route.edition && (route.page === 'today' || route.page === 'chat')) {
    if (route.materials !== undefined) params.set('materials', route.materials ? '1' : '0');
    if (route.comparison) params.set('comparison', '1');
    if (route.source && sourceId.test(route.source)) params.set('source', route.source);
  }
  if (route.page === 'chat' && route.context) {
    params.set('context', route.context.kind);
    params.set('ref', route.context.ref);
    if (route.context.version) params.set('version', String(route.context.version));
  }
  return '#/' + route.page + (params.size ? '?' + params : '');
}
