import { isObject } from './researchThesis';

export type MentorHistoryQuery = {
  subject_ref?: string;
  claim_id?: string;
  mentor?: string;
  from?: string;
  to?: string;
  horizon?: string;
  as_of: string;
  after?: string;
  limit?: number;
};

type TimePoint = { value: string; precision: string };

export type MentorSource = {
  source_id: string;
  version_id: string;
  evidence_id: string;
  claim_id: string;
  publisher: string | null;
  url: string | null;
  published_at: TimePoint | null;
  locator: string;
  transcript_ref?: string;
  excerpt: string;
  verification: string;
};

export const eventLabels = {
  statement: '발언', source_correction: '원문 정정', view_change: '견해 변경',
  withdrawal: '견해 철회', outcome_evaluation: '사후 결과 평가',
};
export const stateLabels = {
  active: '변경 기록 없음', changed: '후속 견해 있음', withdrawn: '철회됨', corrected: '정정됨',
  recorded: '평가 기록', expired: '유효 기한 만료',
};
export const speakerLabels = { attributed: '기록된 화자', uncertain: '화자 불확실', unknown: '화자 미확인' };

type MentorEvent = {
  event_id: string;
  claim_id: string;
  kind: keyof typeof eventLabels;
  state: keyof typeof stateLabels;
  initial_claim_id: string | null;
  previous_claim_id: string | null;
  subject_refs: string[];
  horizon: string | null;
  event_time: TimePoint | null;
  valid_until: TimePoint | null;
  speaker: string | null;
  speaker_status: keyof typeof speakerLabels;
  statement: string;
  conditions: string[];
  invalidation: string[];
  reason: string | null;
  source: MentorSource;
  source_role: 'original' | 'citation' | 'uncertain';
  cited_claim_id: string | null;
  origin: MentorSource | null;
};

export type MentorHistoryPage = {
  contract_version: 1;
  as_of: string;
  items: MentorEvent[];
  matched_count: number;
  independent_source_count: number;
  unresolved_source_count: number;
  excluded_unknown_time_count: number;
  next_after: string | null;
};

const string = (value: unknown): value is string => typeof value === 'string';
const textOrNull = (value: unknown) => value === null || string(value);
const list = (value: unknown) => Array.isArray(value) && value.every(string);
const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
const time = (value: unknown) => value === null || (isObject(value) && string(value.value) && string(value.precision));
const ownKey = (value: unknown, choices: object) => string(value) && Object.hasOwn(choices, value);

function isSource(value: unknown): value is MentorSource {
  return isObject(value) && [value.source_id, value.version_id, value.evidence_id, value.claim_id,
    value.locator, value.excerpt, value.verification].every(string) &&
    (value.transcript_ref === undefined || (string(value.transcript_ref) &&
      /^https:\/\/whisper-studio\.invalid\/[A-Za-z0-9_-]{1,64}\/[A-Za-z0-9_-]{1,64}\/[0-9a-f]{64}$/.test(value.transcript_ref))) &&
    textOrNull(value.publisher) && textOrNull(value.url) && time(value.published_at);
}

export function isEvent(value: unknown): value is MentorEvent {
  return isObject(value) && [value.event_id, value.claim_id, value.statement].every(string) &&
    ownKey(value.kind, eventLabels) && ownKey(value.state, stateLabels) && ownKey(value.speaker_status, speakerLabels) &&
    [value.initial_claim_id, value.previous_claim_id, value.horizon, value.speaker,
      value.reason, value.cited_claim_id].every(textOrNull) &&
    ['original', 'citation', 'uncertain'].some((role) => role === value.source_role) &&
    time(value.event_time) && time(value.valid_until) && [value.subject_refs, value.conditions, value.invalidation].every(list) &&
    isSource(value.source) && value.source.claim_id === value.claim_id && (value.origin === null || isSource(value.origin));
}

export function isMentorHistory(value: unknown): value is MentorHistoryPage {
  return isObject(value) && value.contract_version === 1 && string(value.as_of) &&
    Array.isArray(value.items) && value.items.every(isEvent) && textOrNull(value.next_after) &&
    [value.matched_count, value.independent_source_count, value.unresolved_source_count, value.excluded_unknown_time_count].every(count);
}
