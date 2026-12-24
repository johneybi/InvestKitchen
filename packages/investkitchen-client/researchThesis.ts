export interface EvidenceRef {
  source_id: string;
  source_version: string;
}

export interface Source extends EvidenceRef {
  available_at: string;
  text: string;
}

export interface ThesisSummary {
  thesis_id: string;
  subject_id: string;
  horizon: string;
  as_of: string;
  version: number;
}

export interface ThesisRecord extends ThesisSummary {
  schema_version: 1;
  thesis: string;
  evidence_refs: EvidenceRef[];
  condition_ids: string[];
}

export interface AccountContext {
  account_id: string;
  strategy_ref: { strategy_id: string; version: number };
  condition_ids: string[];
  judgments: { judgment_id: string; as_of: string; text: string }[];
}

export type AccountEdition = AccountContext & { thesis_version: number };

export interface AuditValue {
  metric: string;
  unit: string | null;
  period: string | null;
  value: string;
  basis: 'reported';
  ref: EvidenceRef;
}

export const evidenceLabels = {
  new: '신규', retained: '유지', missing: '누락', correction: '정정',
  duplicate: '중복', superseded: '정정 전 판본',
} as const;
export const premiseLabels = {
  new: '신규', maintained: '유지', weakened: '약화', changed: '변경', undetermined: '판단 보류',
} as const;
export const coverageLabels = {
  completed: '완료', timed_out: '시간 초과', failed: '실행 실패', partial: '부분 확인',
  search_failed: '검색 실패', not_found_in_searched_scope: '검색 범위에서 못 찾음',
} as const;

export interface ThesisComparison {
  schema_version: 1;
  origin: 'analyst_local' | 'chat_comparison';
  request_id: string;
  input_sha256: string;
  base_version: number;
  as_of: string;
  status: 'first_research' | 'compared' | 'partial';
  observations: (EvidenceRef & { disposition: keyof typeof evidenceLabels })[];
  baseline_missing: EvidenceRef[];
  sources: (EvidenceRef & { published_at: string })[];
  coverage: (EvidenceRef & { role: string | null; status: keyof typeof coverageLabels })[];
  conditions: {
    condition_id: string;
    status: keyof typeof premiseLabels;
    refs: EvidenceRef[];
    counterevidence_refs: EvidenceRef[];
    next_check: string;
  }[];
  measurements: {
    previous: AuditValue[];
    current: AuditValue[];
    changes: {
      metric: string;
      unit: string;
      period: string;
      value: string;
      basis: 'current_minus_previous';
      previous: AuditValue;
      current: AuditValue;
    }[];
  };
}

export interface ThesisEdition {
  thesis: ThesisRecord;
  evidence: {
    status: 'available' | 'missing_evidence';
    resolved_evidence: EvidenceRef[];
    missing_evidence: EvidenceRef[];
    sources: Source[];
  };
  comparison?: ThesisComparison;
  account_context?: AccountEdition | null;
}

export interface SearchFilters {
  subject_id?: string;
  horizon?: string;
  from?: string;
  to?: string;
  after?: string;
  limit?: number;
}

export interface ThesisList {
  items: ThesisSummary[];
  next_after: string | null;
}

export interface ThesisChanges {
  thesis?: { record: ThesisRecord; sources: Source[]; comparison?: ThesisComparison };
  account_context?: AccountContext;
}

export type ChangeGroup = keyof ThesisChanges;

export interface ThesisProposal {
  base_version: number;
  changes: ThesisChanges;
  selected_groups: ChangeGroup[];
}

interface Comparison<T> {
  before: T | null;
  after: T;
}

export interface ThesisPreview {
  thesis_id: string;
  base_version: number;
  review_id: string;
  content_hash: string;
  expires_at: number;
  selected_groups: ChangeGroup[];
  deferred_groups: ChangeGroup[];
  changes: {
    thesis?: Comparison<ThesisEdition>;
    account_context?: Comparison<AccountEdition>;
  };
}

export interface ThesisApproval {
  status: 'applied' | 'already_applied';
  thesis_id: string;
  version: number;
  selected_groups: ChangeGroup[];
  deferred_groups: ChangeGroup[];
}

export const isId = (value: unknown): value is string =>
  typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/.test(value) && value === value.trim();

export const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

function strings(value: Record<string, unknown>, ...keys: string[]) {
  return keys.every((key) => typeof value[key] === 'string');
}

function version(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

function arrayOf<T>(value: unknown, check: (item: unknown) => item is T): value is T[] {
  return Array.isArray(value) && value.every(check);
}

function isSummary(value: unknown): value is ThesisSummary {
  return isObject(value) && isId(value.thesis_id) && isId(value.subject_id) &&
    strings(value, 'horizon', 'as_of') && version(value.version);
}

function isRef(value: unknown): value is EvidenceRef {
  return isObject(value) && isId(value.source_id) && isId(value.source_version);
}

function isSource(value: unknown): value is Source {
  return isRef(value) && isObject(value) && strings(value, 'available_at', 'text');
}

function isAccount(value: unknown): value is AccountEdition {
  return isObject(value) && isId(value.account_id) && version(value.thesis_version) &&
    isObject(value.strategy_ref) && isId(value.strategy_ref.strategy_id) && version(value.strategy_ref.version) &&
    arrayOf(value.condition_ids, isId) && Array.isArray(value.judgments) &&
    value.judgments.every((row: unknown) => isObject(row) && isId(row.judgment_id) && strings(row, 'as_of', 'text'));
}

export function isThesisEdition(value: unknown): value is ThesisEdition {
  if (!isObject(value) || !isRecord(value.thesis)) return false;
  const evidence = value.evidence;
  return isObject(evidence) && (evidence.status === 'available' || evidence.status === 'missing_evidence') &&
    arrayOf(evidence.resolved_evidence, isRef) && arrayOf(evidence.missing_evidence, isRef) &&
    arrayOf(evidence.sources, isSource) &&
    (value.account_context == null || isAccount(value.account_context)) &&
    (value.comparison === undefined || (isAudit(value.comparison) && value.comparison.as_of === value.thesis.as_of &&
      value.comparison.base_version === value.thesis.version - 1));
}

function isRecord(value: unknown): value is ThesisRecord {
  return isSummary(value) && isObject(value) && value.schema_version === 1 && typeof value.thesis === 'string' &&
    arrayOf(value.evidence_refs, isRef) && arrayOf(value.condition_ids, isId);
}

function nullableText(value: unknown) {
  return value === null || typeof value === 'string';
}

function isAuditValue(value: unknown): value is AuditValue {
  return isObject(value) && strings(value, 'metric', 'value') && nullableText(value.unit) &&
    nullableText(value.period) && value.basis === 'reported' && isRef(value.ref);
}

function label(value: unknown, dictionary: object): boolean {
  return typeof value === 'string' && Object.hasOwn(dictionary, value);
}

function isAudit(value: unknown): value is ThesisComparison {
  if (!isObject(value) || value.schema_version !== 1 || !isId(value.request_id) ||
      typeof value.input_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(value.input_sha256) ||
      !Number.isSafeInteger(value.base_version) || typeof value.as_of !== 'string' ||
      (value.origin !== 'analyst_local' && value.origin !== 'chat_comparison') ||
      !['first_research', 'compared', 'partial'].some(status => status === value.status) ||
      !arrayOf(value.baseline_missing, isRef) || !Array.isArray(value.observations) || !Array.isArray(value.sources) ||
      !Array.isArray(value.conditions) || !Array.isArray(value.coverage) || !isObject(value.measurements)) return false;
  const audit = value.measurements;
  return value.observations.every(row => isRef(row) && isObject(row) && label(row.disposition, evidenceLabels)) &&
    value.sources.every(row => isRef(row) && isObject(row) && typeof row.published_at === 'string') &&
    value.coverage.every(row => isRef(row) && isObject(row) && nullableText(row.role) && label(row.status, coverageLabels)) &&
    value.conditions.every(row => isObject(row) && isId(row.condition_id) && label(row.status, premiseLabels) &&
      arrayOf(row.refs, isRef) && arrayOf(row.counterevidence_refs, isRef) && typeof row.next_check === 'string') &&
    arrayOf(audit.previous, isAuditValue) && arrayOf(audit.current, isAuditValue) && Array.isArray(audit.changes) &&
    audit.changes.every(row => isObject(row) && strings(row, 'metric', 'unit', 'period', 'value') &&
      row.basis === 'current_minus_previous' && isAuditValue(row.previous) && isAuditValue(row.current));
}

export function parseComparisonProposal(input: string): ThesisProposal {
  const file: unknown = JSON.parse(input);
  const proposal = isObject(file) && Object.hasOwn(file, 'proposal') ? file.proposal : file;
  if (!isObject(proposal) || !Number.isSafeInteger(proposal.base_version) ||
      !Array.isArray(proposal.selected_groups) || proposal.selected_groups.join() !== 'thesis' ||
      !isObject(proposal.changes) || Object.keys(proposal.changes).join() !== 'thesis') {
    throw new Error('가설 비교의 승인 초안 JSON을 입력하세요.');
  }
  const draft = proposal.changes.thesis;
  if (!isObject(draft) || !isRecord(draft.record) || !isAudit(draft.comparison) || !arrayOf(draft.sources, isSource) ||
      draft.record.version - 1 !== proposal.base_version || draft.comparison.base_version !== proposal.base_version ||
      draft.comparison.as_of !== draft.record.as_of) {
    throw new Error('승인 초안의 비교 결과와 판본을 확인하세요.');
  }
  return { base_version: draft.record.version - 1, selected_groups: ['thesis'],
    changes: { thesis: { record: draft.record, sources: draft.sources, comparison: draft.comparison } } };
}

export function isThesisList(value: unknown): value is ThesisList {
  return isObject(value) && arrayOf(value.items, isSummary) &&
    (value.next_after === null || isId(value.next_after));
}

function groups(value: unknown): value is ChangeGroup[] {
  return Array.isArray(value) && value.every((group) => group === 'thesis' || group === 'account_context') &&
    new Set(value).size === value.length;
}

function isComparison<T>(value: unknown, check: (item: unknown) => item is T): value is Comparison<T> {
  return isObject(value) && (value.before === null || check(value.before)) && check(value.after);
}

export function isPreview(value: unknown): value is ThesisPreview {
  return isObject(value) && isId(value.thesis_id) && Number.isSafeInteger(value.base_version) &&
    typeof value.review_id === 'string' && /^[A-Za-z0-9_-]{32,64}$/.test(value.review_id) &&
    typeof value.content_hash === 'string' && /^[a-f0-9]{64}$/.test(value.content_hash) &&
    version(value.expires_at) && groups(value.selected_groups) && groups(value.deferred_groups) &&
    isObject(value.changes) &&
    (value.changes.thesis === undefined || isComparison(value.changes.thesis, isThesisEdition)) &&
    (value.changes.account_context === undefined || isComparison(value.changes.account_context, isAccount)) &&
    [...value.selected_groups, ...value.deferred_groups].every((group) => Boolean((value.changes as Record<string, unknown>)[group]));
}

export function isApproval(value: unknown): value is ThesisApproval {
  return isObject(value) && (value.status === 'applied' || value.status === 'already_applied') &&
    isId(value.thesis_id) && version(value.version) && groups(value.selected_groups) && groups(value.deferred_groups);
}
