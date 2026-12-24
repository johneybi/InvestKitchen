import { isObject } from './researchThesis';

export type EditionKind = 'preopen' | 'intraday';
export type EditionQuery = { market: 'KR'; trade_date: string; kind?: EditionKind };
export type EditionSelection =
  | { status: 'not_published'; market: 'KR'; trade_date: string; kind: EditionKind | null }
  | { status: 'ok'; market: 'KR'; trade_date: string; kind: EditionKind; edition_id: string;
      revision: number; source_cutoff_at: string; published_at: string; accepted_at: string };

export const editionIdPattern = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

export function matchesEditionSelection(data: unknown, query: EditionQuery): data is EditionSelection {
  if (!isObject(data) || data.market !== query.market || data.trade_date !== query.trade_date) return false;
  if (data.status === 'not_published') return data.kind === (query.kind ?? null);
  return data.status === 'ok' && (data.kind === 'preopen' || data.kind === 'intraday') &&
    (query.kind === undefined || data.kind === query.kind) &&
    typeof data.edition_id === 'string' && editionIdPattern.test(data.edition_id) &&
    typeof data.revision === 'number' && Number.isSafeInteger(data.revision) && data.revision >= 1 &&
    [data.source_cutoff_at, data.published_at, data.accepted_at].every((time) =>
      typeof time === 'string' && Number.isFinite(Date.parse(time)));
}
