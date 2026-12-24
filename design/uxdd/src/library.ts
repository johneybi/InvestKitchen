// A fixed review session, not a feed of live disclosures.
export const asOfDay = 15;
export const categories = ['기업·산업·테마', '멘토·방송', '자료 보관함', '분석법', '내 투자 원칙'] as const;
type Source = {
  label: string;
  location: string;
  text: string;
  highlight: string;
  copies?: string[];
};
export type Report = {
  id: string;
  company: string;
  mark: string;
  topic: string;
  kind: string;
  day: number;
  time: string;
  headline: string;
  impact: string;
  summary: string;
  next: string;
  when: string;
  category: (typeof categories)[number][];
  candidate?: boolean;
  conflict?: boolean;
  delivery?: { original: number; revised: number; threshold: number };
  evidence: [Source, ...Source[]];
  record: { name: string; date: string; claim: string; condition: string };
  reference: string;
};

const delivery = { original: 120, revised: 90, threshold: 100 };

export const reports: Report[] = [
  {
    id: 'delivery', company: '한빛전력', mark: 'power', topic: '전력망', kind: '정정 공시', day: 15, time: '10:24',
    category: ['기업·산업·테마', '자료 보관함'],
    headline: '내년 2분기 납품 예정액, 120억 → 90억 원',
    impact: '가설 2판 · 근거 약화',
    summary: '납기가 밀리면서 가설을 뒷받침하던 근거가 약해졌어요. 100억 원 이상을 납품했는지는 분기 말 확정 납품액이 나와야 알 수 있어요.',
    next: '같은 계약의 2분기 확정 납품액이 100억 원 이상인지 확인해요.',
    when: '2027.06.30 분기 마감 후', delivery,
    evidence: [
      { label: '인용 당시', location: '12.04 09:10 · 한빛전력 공급계약 공시 1판 · 3항',
        text: '2027년 2분기 납품 예정액은 120억 원이다. 검수 일정에 따라 실제 납품액은 달라질 수 있다.', highlight: '120억 원' },
      { label: '정정 공시', location: '12.15 10:20 · 한빛전력 공급계약 공시 2판 · 3항',
        text: '고객사 요청으로 30억 원의 납기를 3분기로 옮긴다. 2027년 2분기 납품 예정액을 90억 원으로 정정한다. 총계약액은 변동이 없다.', highlight: '90억 원' },
    ],
    record: { name: '리서치 · 납품 가설 2판', date: '12.05', claim: '한빛전력의 내년 2분기 확정 납품액은 100억 원 이상일 것이다.',
      condition: '분기가 끝난 뒤 같은 계약의 확정액이 100억 원 미만이면 이 가설을 거둔다. 예정액만 달라졌을 때는 확정 자료를 기다린다.' },
    reference: 'F19 · F26 / 독립 검증 예시. 예정액 120억 → 90억 원, 확정액 기준 100억 원은 기획서의 B사 사례를 그대로 사용했어요. 시안에서는 정정 전후를 읽을 수 있어요. 독립 검증은 실행하지 않아요.',
  },
  {
    id: 'issue', company: '새봄소재', mark: 'material', topic: '배터리 소재', kind: '후속 공시', day: 15, time: '09:32',
    category: ['기업·산업·테마', '자료 보관함'],
    headline: '고객사 인증 완료, 첫 납품일은 미공개',
    impact: '미해결 쟁점 · 1개 조건 남음',
    summary: '신규 라인의 고객사 인증은 끝났어요. 초도 물량을 언제 공급할지는 공개되지 않아 상반기 공급이 얼마나 늘어날지는 여전히 알 수 없어요.',
    next: '고객사에 처음 납품한 날짜와 판매 가능한 물량을 확인해요.',
    when: '다음 실적 발표', evidence: [
      { label: '인용 당시', location: '12.03 14:00 · 새봄소재 증설 설명회 · 5쪽',
        text: '신규 라인은 준공 후 고객사 인증을 받아야 상업 공급을 시작할 수 있다.', highlight: '고객사 인증' },
      { label: '후속 공시', location: '12.15 09:30 · 새봄소재 사업 진행 공시 · 2항',
        text: '12월 14일 신규 라인의 고객사 인증을 완료했다. 첫 납품일과 물량은 협의 중이다.', highlight: '첫 납품일과 물량은 협의 중' },
    ],
    record: { name: '리서치 · 증설 쟁점', date: '12.08', claim: '신규 라인이 내년 상반기 공급 부족을 해소할 수 있을까?',
      condition: '인증 완료와 첫 상업 납품을 따로 확인한다. 인증을 받아도 초도 납품이 늦어지면 상반기 공급은 늘지 않을 수 있다.' },
    reference: 'F30 · Q25 / 고객사 인증만 확인된 시점이에요. 첫 납품을 확인하기 전까지 같은 쟁점을 열어 두는 사례예요.',
  },
  {
    id: 'inventory', company: '미래반도체', mark: 'chip', topic: '반도체', kind: '해석 차이', day: 15, time: '08:40',
    category: ['기업·산업·테마', '자료 보관함'], conflict: true,
    headline: '재고 증가, 수요 둔화일까 선제 생산일까?',
    impact: '재고 가설 1판 · 해석 차이',
    summary: '완제품 재고가 늘었다는 점은 같아요. 회사는 주문에 대비했다고 설명하지만 산업 보고서는 고객사 발주가 줄었을 가능성을 짚어요.',
    next: '실제 출하량과 주문 취소 내역을 확인해 어느 설명과 더 잘 맞는지 살펴봐요.',
    when: '12월 출하 실적 발표', evidence: [
      { label: '회사 설명', location: '12.09 15:00 · 미래반도체 기업 설명회 · 8쪽',
        text: '11월 말 완제품 재고가 전월보다 증가했다. 다음 달 주문에 대비해 생산을 앞당겼다.', highlight: '생산을 앞당겼다' },
      { label: '산업 분석', location: '12.15 08:30 · 반도체 산업 주간 보고서 · 4쪽',
        text: '고객사 발주가 줄면서 완제품 재고가 늘었을 가능성이 있다. 출하량은 공개되지 않았다.', highlight: '고객사 발주가 줄면서' },
    ],
    record: { name: '리서치 · 재고 가설 1판', date: '12.10', claim: '11월 재고 증가는 12월 주문에 대비한 일시적인 현상일 것이다.',
      condition: '출하가 늘지 않고 주문 취소가 확인되면 선제 생산이라는 설명을 재검토한다.' },
    reference: 'F30 · Q24 / 기획서의 해석 차이 사례예요. 같은 사실을 다르게 설명할 때 두 원문과 어떤 설명이 맞는지 가려낼 자료를 함께 봐요.',
  },
  {
    id: 'broadcast', company: '새봄소재', mark: 'material', topic: '배터리 소재', kind: '멘토 A · 발언 정정', day: 14, time: '16:12',
    category: ['멘토·방송', '자료 보관함'], conflict: true,
    headline: '첫 납품으로 알려진 물량은 인증용 샘플',
    impact: '증설 가설 2판 · 재인용 2건',
    summary: '멘토 A가 상업 납품으로 설명했던 물량을 인증용 샘플로 정정했어요. 같은 방송을 옮긴 요약 두 건도 이 발언에 근거해요.',
    next: '첫 상업 납품이 있었는지 회사가 공개한 출하 내역과 대조해요.',
    when: '다음 공급 공지', evidence: [
      { label: '원발언', location: '12.07 · 멘토 A 산업 방송 · 12분 14초',
        text: '새봄소재가 첫 상업 납품을 시작한 것으로 봅니다. 추가 물량은 확인해야 합니다.', highlight: '첫 상업 납품',
        copies: ['12.07 · 방송 요약 3문단', '12.08 · 소재 산업 동향 2쪽'] },
      { label: '정정 발언', location: '12.14 · 멘토 A 후속 방송 · 03분 20초',
        text: '지난 방송에서 납품이라고 말씀드린 물량은 인증용 샘플이었습니다. 상업 공급 시점은 확인하지 못했습니다.', highlight: '인증용 샘플' },
    ],
    record: { name: '리서치 · 증설 가설 2판', date: '12.08', claim: '새봄소재의 신규 라인에서 내년 상반기 공급이 늘어 가격 압력이 완화될 것이다.',
      condition: '실제로 판매 가능한 물량과 가동률이 늘어야 한다. 준공이나 샘플 발송만으로 공급 증가를 확정하지 않는다.' },
    reference: 'F18 · Q22 / 같은 방송의 재인용 두 건과 정정판을 묶는 사례예요. 멘토 발언은 이 시안을 위해 쓴 가상 대사예요.',
  },
  {
    id: 'method', company: '수주 분석법', mark: 'robot', topic: '전력망', kind: '분석법 후보', day: 14, time: '13:20',
    category: ['분석법'], candidate: true,
    headline: '수주잔고에서 납품 지연분을 따로 볼까?',
    impact: '분석법 보완 · 효과 미검증',
    summary: '신규 계약이 늘어도, 기존 물량이 밀려도 수주잔고는 커져요. 두 경우를 가려낼 질문을 기존 분석법에 추가할지 검토해요.',
    next: '신규 수주액과 이월액을 나눌 수 있는 독립 사례를 한 건 더 찾아요.',
    when: '다른 기업에 적용하기 전', evidence: [
      { label: '지지 사례', location: '12.03 · 다온전기 수주 보고서 · 4쪽',
        text: '신규 수주가 늘면서 잔고가 증가했다. 기존 계약은 기한 내 납품했다.', highlight: '신규 수주가 늘면서' },
      { label: '반례', location: '12.10 · 이음기전 실적 자료 · 7쪽',
        text: '신규 계약 규모는 전분기와 같다. 검수 지연으로 이월된 물량이 잔고 증가의 대부분이다.', highlight: '검수 지연으로 이월된 물량' },
    ],
    record: { name: '분석법 · 보완 후보', date: '12.14', claim: '잔고 증가분을 신규 주문과 납기 이월로 나누고, 구분할 자료가 없으면 판단을 보류한다.',
      condition: '지지 사례 1건, 반례 1건. 재사용 심사에 필요한 독립 지지 사례 2건 중 1건이 부족하다. 자동 적용은 꺼져 있다.' },
    reference: 'F20 · Q27 / 수주잔고 사례와 분석법 재사용 조건을 조합했어요. 후보 검토와 적용 승인은 별개예요.',
  },
  {
    id: 'principle', company: '내 투자 원칙', mark: 'bio', topic: '배터리 소재', kind: '직접 등록한 후보', day: 11, time: '15:40',
    category: ['내 투자 원칙'], candidate: true,
    headline: '신규 설비는 고객사 인증까지 확인하기',
    impact: '원칙 후보 · 적용 전',
    summary: '직접 남긴 기준이에요. 모든 증설에 쓸지, 고객사 인증이 필요한 신규 라인에만 쓸지 적용 범위를 검토해요.',
    next: '기존 인증을 이어 쓸 수 있는 증설을 예외로 둘지 정해요.',
    when: '원칙을 채택하기 전', evidence: [
      { label: '내 기록', location: '12.11 · 직접 등록한 원칙 후보 · 1문단',
        text: '신규 설비는 고객사 인증까지 확인한다. 준공 발표만으로 판매가 시작됐다고 보지 않는다.', highlight: '고객사 인증까지 확인' },
    ],
    record: { name: '내 투자 원칙 · 검토 후보', date: '12.11', claim: '새로운 고객사 인증이 필요한 설비라면 인증 시점과 공급 시작일을 분리해 묻는다.',
      condition: '적용 대상과 예외를 결정하기 전이다. 상담에 적용되거나 계좌 전략에 반영되지 않았다.' },
    reference: 'F28 / 직접 등록한 기준의 적용 범위를 확인하는 예시예요. 대화에만 남아 있는 초안이나 AI의 제안은 포함하지 않아요.',
  },
];

export const sample: Report = {
  id: 'sample', company: '합성 자료실', mark: 'sensor', topic: '계약 이행', day: 15, time: '11:00',
  kind: '직접 입력 예시', headline: '계약 연장 계획과 실제 체결을 구분하기',
  category: [], candidate: true, impact: '자료 후보 · 저장 전',
  summary: '연장할 계획이라는 문장만 확인했어요. 계약이 연장됐다는 공시는 아직 없어요.',
  next: '후속 공시에서 실제 체결 여부와 계약 기간을 확인해요.', when: '후속 공시 발표',
  evidence: [{ label: '선택 구간', location: '12.15 · 합성 자료실 · 2행',
    text: '합성 공시.\n계약 연장 계획을 공표했다.\n후속 공시를 기다린다.', highlight: '계약 연장 계획을 공표했다.' }],
  record: { name: '자료 후보 · 직접 입력', date: '12.15', claim: '계약 연장 계획을 공표했다.', condition: '시안에만 추가한 예시다. 원문 저장이나 가설 변경을 승인하지 않았다.' },
  reference: 'F08 / 웹 1의 합성 원문과 선택 구간을 사용했어요. 실제 제품의 저장·승인 단계는 이 시안에 연결하지 않았어요.',
};
