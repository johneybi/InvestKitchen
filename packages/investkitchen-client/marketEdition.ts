import type { Source as ThesisSource } from './researchThesis';

interface Evidence {
  type: string;
  text: string;
  source_ids: string[];
}

interface Candidate {
  candidate_id: string;
  name: string;
  status: string;
  reason: string;
  recheck: string;
  evidence: Evidence[];
  evidence_gap?: string;
}

interface Source {
  source_id: string;
  publisher: string;
  title: string;
  known_at: string;
  excerpt: string;
  url?: string;
  document_ref?: string;
}

export interface MarketEdition {
  status: 'ok';
  edition_id: string;
  revision: number;
  market?: string;
  trade_date?: string;
  kind?: string;
  baseline_edition_id?: unknown;
  accepted_at?: string;
  coverage?: 'complete' | 'partial';
  gaps?: string[];
  themes?: string[];
  source_cutoff_at: string;
  published_at?: string;
  title: string;
  summary: string;
  candidates: Candidate[];
  sources: Source[];
}

export function editionEvidence(edition: MarketEdition, sourceIndex?: number): ThesisSource {
  const source = sourceIndex === undefined ? undefined : edition.sources[sourceIndex];
  return {
    source_id: `edition:${edition.edition_id}${source ? `:source:${sourceIndex}` : ''}`,
    source_version: `revision:${edition.revision}`,
    available_at: edition.published_at ?? edition.source_cutoff_at,
    text: source?.excerpt ?? edition.summary,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function hasStrings(record: Record<string, unknown>, keys: string[]): boolean {
  return keys.every((key) => typeof record[key] === 'string');
}

function isEvidence(value: unknown): value is Evidence {
  return isRecord(value) && hasStrings(value, ['type', 'text']) &&
    Array.isArray(value.source_ids) && value.source_ids.every((id) => typeof id === 'string');
}

function isCandidate(value: unknown): value is Candidate {
  return isRecord(value) && hasStrings(value, ['candidate_id', 'name', 'status', 'reason', 'recheck']) &&
    (value.evidence_gap === undefined || typeof value.evidence_gap === 'string') &&
    Array.isArray(value.evidence) && value.evidence.every(isEvidence);
}

function isSource(value: unknown): value is Source {
  return isRecord(value) && hasStrings(value, ['source_id', 'publisher', 'title', 'known_at', 'excerpt']) &&
    (value.url === undefined || typeof value.url === 'string') &&
    (value.document_ref === undefined || typeof value.document_ref === 'string');
}

export function isMarketEdition(value: unknown, expectedId: string): value is MarketEdition {
  return isRecord(value) && value.status === 'ok' && value.edition_id === expectedId &&
    ['market', 'trade_date', 'kind', 'accepted_at'].every((key) => value[key] === undefined || typeof value[key] === 'string') &&
    (value.coverage === undefined || value.coverage === 'complete' || value.coverage === 'partial') &&
    (value.gaps === undefined || (Array.isArray(value.gaps) && value.gaps.every((gap) => typeof gap === 'string'))) &&
    (value.themes === undefined || (Array.isArray(value.themes) && value.themes.every((theme) => typeof theme === 'string'))) &&
    Number.isSafeInteger(value.revision) && hasStrings(value, ['source_cutoff_at', 'title', 'summary']) &&
    (value.published_at === undefined || typeof value.published_at === 'string') &&
    Array.isArray(value.candidates) && value.candidates.every(isCandidate) &&
    Array.isArray(value.sources) && value.sources.every(isSource);
}
