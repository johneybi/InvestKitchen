import {reports, type Report} from '../library';

// Only the company name is real. The memo and the speaker are synthetic.
export const chip: Report = {
  id:'memory', company:'삼성전자', mark:'chip', topic:'반도체', kind:'합성 자료 · 산업 메모',
  day:15, time:'10:00', headline:'메모리 주문과 재고를 함께 볼 이유',
  summary:'가상 사례에서는 유통 재고가 줄었지만 신규 주문 자료는 없다.',
  impact:'메모리 수요 검토', next:'같은 기간의 주문과 출하량 확인', when:'다음 발표',
  category:['기업·산업·테마','자료 보관함','멘토·방송'],
  evidence:[
    {label:'가상 조사 메모', location:'12.15 · 연구 노트 2항',text:'유통 재고 감소. 다음 분기 주문 자료 미제공.',highlight:'유통 재고 감소'},
    {label:'가상 멘토 B', location:'12.15 · 합성 방송 05분 10초',text:'업종 반등만으로 주문 회복을 판단하기는 일러요. 출하량도 같이 봐야 합니다.',highlight:'출하량'}
  ],
  record:{name:'합성 연구 메모',date:'12.15',claim:'수요 개선 여부 확인',condition:'주문과 출하가 함께 늘었는지 확인'},
  reference:'가상 예시'
};
export const documents = [...reports,chip];
