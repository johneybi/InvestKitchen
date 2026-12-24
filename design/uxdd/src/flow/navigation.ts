// Navigation destinations are separate from the feature catalogue.
export const starts = ['today', 'new', 'research', 'account', 'knowledge'];
export const nav: string[][][] = [
  [], [],
  [['research','연구 주제'], ['watch','관심 목록']],
  [],
  [['knowledge','최근 변화'], ['materials','자료 보관함'], ['mentors','멘토'], ['methods','분석법'], ['principles','내 투자 원칙']],
  [['settings','상태·연결'], ['models','AI 모델·구독'], ['extensions','확장 기능'], ['data','데이터 관리'], ['developer','개발자']]
];

export const guides: Record<string, number> = {
  new:5, 'chat-update':7, 'chat-source':8, pension:14, history:14, plan:16,
  source:19, materials:19, mentors:18, methods:20, principles:28, models:22, extensions:34, data:31, developer:23
};
