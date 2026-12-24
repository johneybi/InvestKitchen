// Local-only examples. The reference points to the same document in Knowledge.
export type Topic = {
  id: string;
  question: string;
  targets: string[];
  observation?: string;
  next?: string;
  source?: 'delivery' | 'mid' | 'memory';
};

export const interests = ['한빛전력', '한결반도체', '전력기기', '국내 시장'];
export const initialTopics: Topic[] = [
  {
    id:'topic-memory', question:'메모리 업종 반등이 실제 수요 회복으로 이어질까?',
    targets:['삼성전자','한결반도체'],
    observation:'가설 · 주문과 출하가 함께 늘면 수요 회복을 지지한다. 재고 감소만으로는 판단을 보류한다.',
    next:'다음 발표에서 같은 기간의 주문량과 출하량을 대조한다. 가상 연구 예시다.',
    source:'memory'
  },
  {
    id: 'topic-delivery',
    question: '전력기기 수주가 예정대로 납품되고 있을까?',
    targets: ['전력기기', '한빛전력'],
    observation: '한빛전력이 30억 원어치 납품을 3분기로 미뤘다. 2분기 납품 가설의 근거가 약해졌다.',
    next: '2027년 2분기 확정 납품액이 100억 원 이상인지 확인한다.',
    source: 'delivery'
  },
  {
    id: 'topic-breadth',
    question: '이번 반등이 대형주 밖으로 번지고 있을까?',
    targets: ['국내 시장'],
    observation: '11시 20분 기준으로 시가총액 상위 10개를 제외하면 상승한 종목은 39%다.',
    next: '마감 때 전체 표본과 상위 10개를 뺀 표본에서 상승 종목 비율이 모두 50%를 넘는지 확인한다.',
    source: 'mid'
  },
  {
    id: 'topic-cycle',
    question: '고객사의 설비투자 지연이 여러 산업에서 나타나고 있을까?',
    targets: ['한빛전력', '한결반도체'],
    observation: '납기가 한 번 바뀐 사실만으로 투자 축소를 판단하기 어렵다. 총계약액도 그대로다.',
    next: '한결반도체의 고객사 발주 일정과 연기 사유를 확인한 뒤 두 사례를 비교한다.',
    source: 'delivery'
  }
];
