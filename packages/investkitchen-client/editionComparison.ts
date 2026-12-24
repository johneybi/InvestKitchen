import { editionIdPattern } from './editionSelection';
import type { MarketEdition } from './marketEdition';

type Candidate = MarketEdition['candidates'][number];
type PlacedCandidate = { position: number; candidate: Candidate };

type BaselineRequest =
  | { kind: 'ready'; editionId: string }
  | { kind: 'not-intraday' | 'missing-baseline' | 'invalid-baseline' };

export type EditionComparison =
  | { kind: 'ready'; rows: { candidateId: string; before?: PlacedCandidate; after?: PlacedCandidate }[] }
  | { kind: 'mismatched-baseline' | 'ambiguous-candidates' };

export function baselineRequest(edition: MarketEdition): BaselineRequest {
  if (edition.kind !== 'intraday') return { kind: 'not-intraday' };
  const id = edition.baseline_edition_id;
  if (id === undefined) return { kind: 'missing-baseline' };
  if (typeof id !== 'string' || !editionIdPattern.test(id) || id === edition.edition_id ||
      !edition.market || !edition.trade_date) return { kind: 'invalid-baseline' };
  return { kind: 'ready', editionId: id };
}

function byCandidate(edition: MarketEdition) {
  return new Map(edition.candidates.map((candidate, index) => [
    candidate.candidate_id, { position: index + 1, candidate },
  ]));
}

export function compareEditions(intraday: MarketEdition, baseline: MarketEdition): EditionComparison {
  const pin = baselineRequest(intraday);
  if (pin.kind !== 'ready' || baseline.edition_id !== pin.editionId || baseline.kind !== 'preopen' ||
      baseline.market !== intraday.market || baseline.trade_date !== intraday.trade_date) {
    return { kind: 'mismatched-baseline' };
  }

  const before = byCandidate(baseline);
  const after = byCandidate(intraday);
  if (before.size !== baseline.candidates.length || after.size !== intraday.candidates.length) {
    return { kind: 'ambiguous-candidates' };
  }

  const ids = new Set([...after.keys(), ...before.keys()]);
  return {
    kind: 'ready',
    rows: Array.from(ids, (candidateId) => ({ candidateId, before: before.get(candidateId), after: after.get(candidateId) })),
  };
}
