import type { ApiTransport } from '../../../packages/investkitchen-client/apiClient';
import type { MarketEdition } from '../../../packages/investkitchen-client/marketEdition';
import { exampleDate } from './routes';

const id = '00000000-0000-4000-8000-000000000001';
const cutoff = exampleDate + 'T08:30:00+09:00';
const common = {
  status: 'ok' as const, market: 'KR', trade_date: exampleDate, kind: 'preopen',
  edition_id: id, revision: 1, source_cutoff_at: cutoff, published_at: cutoff, accepted_at: cutoff,
};

const edition: MarketEdition = {
  ...common,
  title: '장전 시장판 예시',
  summary: '전력 설비 발주와 반도체 부품 재고를 점검합니다.',
  candidates: [
    { candidate_id: 'KRX:EX0001', name: '한빛전력', status: 'watch',
      reason: '변전 설비 발주 일정이 공개됐습니다.', recheck: '확정 계약과 납품 시점을 확인하세요.',
      evidence: [{ type: 'fact', text: '변전 설비 입찰이 예고됐습니다.', source_ids: ['example-1'] }] },
    { candidate_id: 'KRX:EX0002', name: '미래반도체', status: 'watch',
      reason: '부품 재고가 줄었습니다.', recheck: '다음에 발표되는 출하량을 확인하세요.',
      evidence: [{ type: 'fact', text: '전 분기 대비 재고가 감소했습니다.', source_ids: ['example-1'] }] },
  ],
  sources: [{ source_id: 'example-1', publisher: '예시 자료', title: '산업 관측 예시',
    known_at: cutoff, excerpt: '설비 입찰 일정과 분기별 재고 변화가 공개됐습니다.' }],
};

export function createExampleTransport(): ApiTransport {
  return {
    profile: 'fixture',
    async get(path, { signal }) {
      signal.throwIfAborted();
      const url = new URL(path, 'http://example.invalid');
      if (url.pathname === '/api/v1/market-editions/' + id) return Response.json(edition);
      if (url.pathname === '/api/v1/market-editions') {
        const trade_date = url.searchParams.get('trade_date');
        const kind = url.searchParams.get('kind');
        if (trade_date === exampleDate && (!kind || kind === 'preopen')) return Response.json(common);
        return Response.json({ status: 'not_published', market: 'KR', trade_date, kind });
      }
      return new Response(null, { status: 404 });
    },
  };
}
