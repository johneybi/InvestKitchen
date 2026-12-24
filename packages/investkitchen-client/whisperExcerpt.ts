import { isObject } from './researchThesis';

export type TranscriptQuery = {
  claim_id: string;
  as_of: string;
  relation: 'statement' | 'origin';
  edition_id?: string;
};

type MediaRange = { start_ms: number; end_ms: number };
type Speaker = { status: 'confirmed'; role: 'mentor' | 'viewer' | 'other'; name: string } |
  { status: 'uncertain' | 'unknown'; role: null; name: null };
type Sentence = MediaRange & { text: string; speaker: Speaker };
type Edition = {
  run_id: string;
  utterance_id: string;
  revision_id: string;
  available_at: string;
  status: 'running' | 'completed' | 'failed' | 'stopped' | 'interrupted';
  before: Sentence | null;
  focus: Sentence;
  after: Sentence | null;
  start_char: number;
  end_char: number;
  last_confirmed: MediaRange;
};
export type TranscriptExcerpt = {
  contract_version: 1;
  claim_id: string;
  as_of: string;
  event_id: string;
  source_claim_id: string;
  knowledge_version_id: string;
  origin_id: string;
  snapshot_sha256: string;
  observation_only: true;
  quote: string;
  edition: Edition;
  t07: null | { edition_id: string; revision: number; matching_source_ids: string[]; shared_origin_count: 0 | 1 };
};

const count = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
const text = (value: unknown): value is string => typeof value === 'string';

function mediaRange(value: unknown): value is MediaRange {
  return isObject(value) && count(value.start_ms) && count(value.end_ms) && value.start_ms < value.end_ms;
}

function sentence(value: unknown): value is Sentence {
  if (!isObject(value) || !text(value.text) || !isObject(value.speaker)) return false;
  const { status, role, name } = value.speaker;
  const attributed = status === 'confirmed' ? ['mentor', 'viewer', 'other'].some((entry) => entry === role) && text(name) :
    (status === 'uncertain' || status === 'unknown') && role === null && name === null;
  return mediaRange(value) && attributed;
}

export function isTranscriptExcerpt(value: unknown): value is TranscriptExcerpt {
  if (!isObject(value) || value.contract_version !== 1 || value.observation_only !== true ||
      ![value.as_of, value.claim_id, value.event_id, value.source_claim_id, value.knowledge_version_id,
        value.origin_id, value.snapshot_sha256].every(text) || !text(value.quote) || !isObject(value.edition)) return false;
  const edition = value.edition;
  if (![edition.run_id, edition.utterance_id, edition.revision_id, edition.available_at].every(text) ||
      !['running', 'completed', 'failed', 'stopped', 'interrupted'].some((status) => edition.status === status) ||
      !sentence(edition.focus) || !(edition.before === null || sentence(edition.before)) ||
      !(edition.after === null || sentence(edition.after)) || !mediaRange(edition.last_confirmed) ||
      !count(edition.start_char) || !count(edition.end_char) || edition.start_char >= edition.end_char ||
      Array.from(edition.focus.text).slice(edition.start_char, edition.end_char).join('') !== value.quote) return false;
  const comparison = value.t07;
  return comparison === null || (isObject(comparison) && text(comparison.edition_id) && count(comparison.revision) &&
    Array.isArray(comparison.matching_source_ids) && comparison.matching_source_ids.every(text) &&
    comparison.shared_origin_count === Number(comparison.matching_source_ids.length > 0));
}

export const speakerLabels = { mentor: '멘토', viewer: '시청자', other: '기타 화자' };
export const transcriptStatuses = {
  running: '전사 진행 중', completed: '전사 완료', failed: '전사 실패', stopped: '전사 정지', interrupted: '전사 중단',
};

export function speakerLabel(speaker: Speaker) {
  if (speaker.status === 'confirmed') return speakerLabels[speaker.role] + ' · ' + speaker.name;
  return speaker.status === 'uncertain' ? '화자 불확실' : '화자 미확인';
}

export function mediaTime(milliseconds: number) {
  const seconds = Math.floor(milliseconds / 1000);
  const clock = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, '0')).join(':');
  return clock + '.' + String(milliseconds % 1000).padStart(3, '0');
}
