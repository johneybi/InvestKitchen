import { isId, isObject } from './researchThesis';
import { isEvent } from './mentorHistory';
import type { MentorHistoryPage } from './mentorHistory';

export const methodLabels = {
  candidate: '후보', approved: '승인', conditional: '조건부', review: '재검토', stopped: '중지', superseded: '대체',
};
export const decisionLabels = {
  propose: '후보 등록', edit: '후보 수정', hold: '보류', limit: '범위 한정',
  approve: '분석법 승인', approve_conditional: '조건부 승인', review: '재검토 전환',
  stop: '중지', replace: '대체',
};
export type MethodAction = keyof typeof decisionLabels;
export const scopeLabels = { roles: '역할', horizons: '기간', sectors: '업종', regimes: '국면' };
export const scopeKeys = Object.keys(scopeLabels) as (keyof typeof scopeLabels)[];
export type Scope = Record<keyof typeof scopeLabels, string[]>;
type Case = {
  session_id: string; case_event_id: string; claim_id: string; subject_ref: string;
  kind: 'support' | 'counterexample'; reason: string; as_of: string;
};
export type Change = {
  status: keyof typeof methodLabels;
  action: MethodAction;
  reason: string;
  definition: {
    title: string; procedure: string[]; scope: Scope;
    gate: { metric: string; months: number; reason: string };
    mentor_roles: Record<string, string[]>;
    exceptions: { flag: string; reason: string }[];
  };
  evidence: { case: Case; history: MentorHistoryPage['items'][number] }[];
  independent_pair: string[];
  false_positives: { application_id: string; reason: string }[];
  replacement: { method_id: string; version: number } | null;
};
export type MethodEdition = {
  contract_version: 1;
  method_id: string;
  version: number;
  saved_at: string;
  change: Change;
  approval: { request_id: string; by: string; at: string; content_hash: string };
};
export type MethodList = { contract_version: 1; as_of: string; items: MethodEdition[]; next_after: string | null };
export type MethodProposal = {
  request_id: string; base_version: number; action: MethodAction; reason: string;
  definition?: unknown; scope?: Scope; false_positives?: unknown; replacement?: unknown;
};
export type MethodPreview = {
  method_id: string; base_version: number; proposed: Change; review_id: string;
  content_hash: string; expires_at: number; review_path: string;
};
export type MethodReceipt = { status: 'applied' | 'already_applied'; method_id: string; version: number };

const string = (value: unknown): value is string => typeof value === 'string';
const strings = (value: unknown) => Array.isArray(value) && value.every(string);
const positive = (value: unknown): value is number => Number.isSafeInteger(value) && Number(value) > 0;
const instant = (value: unknown) => string(value) && Number.isFinite(Date.parse(value));
const hash = (value: unknown) => string(value) && /^[0-9a-f]{64}$/.test(value);
const choice = (value: unknown, options: object) => string(value) && Object.hasOwn(options, value);
const reasonRow = (value: unknown, field: string) => isObject(value) && isId(value[field]) && string(value.reason);

function isChange(value: unknown): value is Change {
  if (!isObject(value) || !choice(value.status, methodLabels) || !choice(value.action, decisionLabels) ||
      !string(value.reason) || !isObject(value.definition)) return false;
  const { definition } = value;
  const scope = definition.scope;
  const gate = definition.gate;
  return string(definition.title) && strings(definition.procedure) && isObject(scope) &&
    scopeKeys.every((key) => strings(scope[key])) && isObject(gate) &&
    isId(gate.metric) && positive(gate.months) && string(gate.reason) &&
    isObject(definition.mentor_roles) && Object.values(definition.mentor_roles).every(strings) &&
    Array.isArray(definition.exceptions) && definition.exceptions.every((row) => reasonRow(row, 'flag')) &&
    Array.isArray(value.evidence) && value.evidence.every((row) => {
      if (!isObject(row) || !isObject(row.case) || !isEvent(row.history)) return false;
      return row.case.claim_id === row.history.claim_id && isId(row.case.session_id) &&
        isId(row.case.case_event_id) && string(row.case.subject_ref) && instant(row.case.as_of) &&
        ['support', 'counterexample'].includes(String(row.case.kind)) && string(row.case.reason);
    }) &&
    strings(value.independent_pair) && value.independent_pair.length === 2 &&
    Array.isArray(value.false_positives) && value.false_positives.every((row) => reasonRow(row, 'application_id')) &&
    (value.replacement === null || (isObject(value.replacement) &&
      isId(value.replacement.method_id) && positive(value.replacement.version)));
}

export function isMethod(value: unknown): value is MethodEdition {
  if (!isObject(value) || value.contract_version !== 1 || !isId(value.method_id) ||
      !positive(value.version) || !instant(value.saved_at) || !isChange(value.change) || !isObject(value.approval)) return false;
  const { approval } = value;
  return isId(approval.request_id) && string(approval.by) && approval.at === value.saved_at && hash(approval.content_hash);
}

export function isMethodList(value: unknown): value is MethodList {
  return isObject(value) && value.contract_version === 1 && instant(value.as_of) &&
    (value.next_after === null || isId(value.next_after)) &&
    Array.isArray(value.items) && value.items.every(isMethod);
}

export function isMethodPreview(value: unknown): value is MethodPreview {
  return isObject(value) && isId(value.method_id) && (value.base_version === 0 || positive(value.base_version)) &&
    isChange(value.proposed) && string(value.review_id) && /^[A-Za-z0-9_-]{32,64}$/.test(value.review_id) &&
    value.review_path === '/analysis-method-review/' + value.review_id && hash(value.content_hash) && positive(value.expires_at);
}

export function isMethodReceipt(value: unknown): value is MethodReceipt {
  return isObject(value) && (value.status === 'applied' || value.status === 'already_applied') &&
    isId(value.method_id) && positive(value.version);
}
