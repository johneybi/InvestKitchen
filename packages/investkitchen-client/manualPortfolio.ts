import { isObject } from './researchThesis';

export type AccountTarget = { portfolio_id: string; account_id: string };
export type AccountList = { accounts: AccountTarget[]; can_update: boolean };
export type ObservationTime = { value: string; precision: 'source_exact' | 'date_only' };
export type RecordedTime = { value: string; precision: ObservationTime['precision'] | 'session' | 'inferred' | 'unknown' };
export type RowSelector = { position_id: string; cash_id?: never } | { cash_id: string; position_id?: never };
export type ObservationRow = { position_id: string; quantity: number } | { cash_id: string; amount: number };
export type AccountState = AccountTarget & {
  display_name: string;
  checkpoint_id: string;
  version: string;
  checkpoint_at: RecordedTime;
  observed_at: RecordedTime | null;
  positions: Array<{ position_id: string; quantity: number | null; symbol: string | null;
    display_name: string | null; venue: string | null; currency: string | null; state: string;
    observed_at: RecordedTime | null }>;
  cash: Array<{ cash_id: string; amount: number | null; currency: string; cash_kind: string;
    observed_at: RecordedTime | null }>;
  correction?: { source_id: string; snapshot_effective_at: ObservationTime; rows: RowSelector[] };
};
export type PortfolioProposal = {
  base_version: string;
  source_id: string;
  snapshot_effective_at: ObservationTime;
  rows: ObservationRow[];
  batch: boolean;
};
type Difference = RowSelector & { change_type: string; field_changes: Array<{ field: string; current: unknown; observed: unknown }> };
type Unconfirmed = RowSelector & { reason: 'conflicting_values' | 'not_observed'; fields?: string[];
  rows?: Array<{ collection: 'position_observations' | 'cash_amounts'; index: number }> };
type PreviewCommon = AccountTarget & {
  base_version: string;
  source_id: string;
  snapshot_effective_at: ObservationTime;
  differences: Difference[];
  unconfirmed: Unconfirmed[];
  resolved: Array<RowSelector & { fields: string[] }>;
};
export type PortfolioReview = PreviewCommon & {
  status: 'review_required'; review_id: string; content_hash: string; review_path: string; expires_at: number;
};
export type PortfolioPreview = (PreviewCommon & { status: 'no_changes' }) | PortfolioReview;
export type PortfolioReceipt = AccountTarget & {
  status: 'applied'; review_id: string; content_hash: string; checkpoint_id: string; accepted_at: ObservationTime;
  read_back: { matches: true; checkpoint_id: string };
};

const idPattern = /^[a-z0-9][a-z0-9._:-]{0,159}$/i;
const hashPattern = /^[a-f0-9]{64}$/;
const sourcePattern = /^[a-z0-9_-]{1,64}$/i;
const reviewPattern = /^[a-z0-9_-]{32,64}$/i;
const nullableText = (value: unknown) => typeof value === 'string' || value === null;
const nullableNumber = (value: unknown) => value === null || (typeof value === 'number' && Number.isFinite(value));
const strings = (value: unknown) => Array.isArray(value) && value.every((item) => typeof item === 'string');

export function isTarget(value: unknown): value is AccountTarget & Record<string, unknown> {
  return isObject(value) && typeof value.portfolio_id === 'string' && idPattern.test(value.portfolio_id) &&
    typeof value.account_id === 'string' && idPattern.test(value.account_id);
}

export const targetKey = (target: AccountTarget) => JSON.stringify([target.portfolio_id, target.account_id]);
export const selectorKey = (row: RowSelector | ObservationRow) =>
  'position_id' in row ? `position:${row.position_id}` : `cash:${row.cash_id}`;
export const accountPath = (target: AccountTarget) =>
  `/api/v1/manual-portfolios/${encodeURIComponent(target.portfolio_id)}/${encodeURIComponent(target.account_id)}`;

function isSelector(value: unknown): value is RowSelector & Record<string, unknown> {
  return isObject(value) && (typeof value.position_id === 'string' && !('cash_id' in value) ||
    typeof value.cash_id === 'string' && !('position_id' in value));
}

function isObservationTime(value: unknown): value is ObservationTime {
  if (!isObject(value) || typeof value.value !== 'string' || Number.isNaN(Date.parse(value.value))) return false;
  return value.precision === 'date_only' && /^\d{4}-\d{2}-\d{2}$/.test(value.value) ||
    value.precision === 'source_exact' && /T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value.value);
}

function isRecordedTime(value: unknown): value is RecordedTime {
  return isObservationTime(value) || isObject(value) && typeof value.value === 'string' &&
    !Number.isNaN(Date.parse(value.value)) &&
    (value.precision === 'session' || value.precision === 'inferred' || value.precision === 'unknown');
}

export function isAccountList(value: unknown): value is AccountList {
  return isObject(value) && typeof value.can_update === 'boolean' && Array.isArray(value.accounts) &&
    value.accounts.every(isTarget) && new Set(value.accounts.map(targetKey)).size === value.accounts.length;
}

export function isAccountState(value: unknown): value is AccountState {
  if (!isTarget(value)) return false;
  const correction = value.correction;
  return typeof value.display_name === 'string' && typeof value.version === 'string' && hashPattern.test(value.version) &&
    typeof value.checkpoint_id === 'string' && isRecordedTime(value.checkpoint_at) &&
    (value.observed_at === null || isRecordedTime(value.observed_at)) &&
    Array.isArray(value.positions) && value.positions.every((row) => isObject(row) &&
      typeof row.position_id === 'string' && nullableNumber(row.quantity) && typeof row.state === 'string' &&
      nullableText(row.symbol) && nullableText(row.display_name) && nullableText(row.venue) && nullableText(row.currency) &&
      (row.observed_at === null || isRecordedTime(row.observed_at))) &&
    Array.isArray(value.cash) && value.cash.every((row) => isObject(row) &&
      typeof row.cash_id === 'string' && nullableNumber(row.amount) &&
      typeof row.currency === 'string' && typeof row.cash_kind === 'string' &&
      (row.observed_at === null || isRecordedTime(row.observed_at))) &&
    (correction === undefined || isObject(correction) && typeof correction.source_id === 'string' &&
      sourcePattern.test(correction.source_id) && isObservationTime(correction.snapshot_effective_at) &&
      Array.isArray(correction.rows) && correction.rows.every(isSelector));
}

export function matchesPreview(value: unknown, target: AccountTarget, proposal: PortfolioProposal): value is PortfolioPreview {
  if (!isTarget(value) || targetKey(value) !== targetKey(target) ||
      value.base_version !== proposal.base_version || value.source_id !== proposal.source_id ||
      !isObservationTime(value.snapshot_effective_at) ||
      value.snapshot_effective_at.value !== proposal.snapshot_effective_at.value ||
      value.snapshot_effective_at.precision !== proposal.snapshot_effective_at.precision) return false;
  const selected = new Set(proposal.rows.map(selectorKey));
  if (!Array.isArray(value.differences) || !value.differences.every((row: unknown) =>
    isSelector(row) && selected.has(selectorKey(row)) && typeof row.change_type === 'string' &&
    Array.isArray(row.field_changes) && row.field_changes.length > 0 && row.field_changes.every((field: unknown) =>
      isObject(field) && typeof field.field === 'string' && 'current' in field && 'observed' in field)) ||
    !Array.isArray(value.unconfirmed) || !value.unconfirmed.every((row: unknown) => isSelector(row) &&
      (row.reason === 'not_observed' || row.reason === 'conflicting_values') &&
      (row.fields === undefined || strings(row.fields)) && (row.rows === undefined || Array.isArray(row.rows) &&
        row.rows.every((item: unknown) => isObject(item) &&
          (item.collection === 'position_observations' || item.collection === 'cash_amounts') &&
          typeof item.index === 'number' && Number.isSafeInteger(item.index) && item.index > 0))) ||
    !Array.isArray(value.resolved) || !value.resolved.every((row: unknown) => isSelector(row) &&
      selected.has(selectorKey(row)) && strings(row.fields))) return false;
  const withheld = new Set((value.unconfirmed as Unconfirmed[]).map(selectorKey));
  if ((value.differences as Difference[]).some((row) => withheld.has(selectorKey(row)))) return false;
  if (value.status === 'no_changes') return value.differences.length === 0;
  return value.status === 'review_required' && value.differences.length > 0 &&
    typeof value.review_id === 'string' && reviewPattern.test(value.review_id) &&
    typeof value.content_hash === 'string' && hashPattern.test(value.content_hash) &&
    value.review_path === `/portfolio-update-review/${value.review_id}` &&
    typeof value.expires_at === 'number' && Number.isSafeInteger(value.expires_at);
}

export function matchesReceipt(value: unknown, review: PortfolioReview): value is PortfolioReceipt {
  return isTarget(value) && targetKey(value) === targetKey(review) &&
    value.status === 'applied' && value.review_id === review.review_id && value.content_hash === review.content_hash &&
    typeof value.checkpoint_id === 'string' && isObservationTime(value.accepted_at) &&
    isObject(value.read_back) && value.read_back.matches === true && value.read_back.checkpoint_id === value.checkpoint_id;
}

export function observationInput(value: string, precision: ObservationTime['precision']): ObservationTime | undefined {
  const raw = precision === 'date_only' ? value : `${value}${value.length === 16 ? ':00' : ''}+09:00`;
  const time = { value: raw, precision };
  return isObservationTime(time) ? time : undefined;
}

export function rowInput(key: string, input: string): ObservationRow | undefined {
  const [type, ...rest] = key.split(':');
  const id = rest.join(':');
  if (!id || !/^-?\d+(?:\.\d+)?$/.test(input.trim())) return undefined;
  const n = Number(input);
  if (Math.abs(n) > Number.MAX_SAFE_INTEGER || (n === 0 && /[1-9]/.test(input))) return undefined;
  if (type === 'position' && n >= 0) return { position_id: id, quantity: n };
  if (type === 'cash') return { cash_id: id, amount: n };
}
