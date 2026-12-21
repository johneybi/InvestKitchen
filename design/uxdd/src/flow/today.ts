import { desk, type Source, type Navigate } from './desk.svelte';
import { documents } from './evidence';
import { fmt, newsKind, signed, pct, sentimentValue, type Member, type Sector, type Snapshot, type SentimentMetric } from './market';
import { tape, type Brief } from './tape.svelte';

export type Item=Omit<Source,'id'>;
const item=(kind:string,company:string,title:string,at:string,text:string,targets=[company]):Item=>({
  kind,company,title,location:'12.15 · '+at+' · '+kind+' · 합성 자료',text,speaker:'',targets
});
const scope=(s:Snapshot)=>s.region==='kr'?'국내 시장':'미국 시장';
const flow=(s:Snapshot,g:Sector|Member)=>'거래대금 '+fmt(g.turnover)+(s.region==='kr'?'억 원 · 외국인 '+signed(g.foreign)+'억 · 기관 '+signed(g.inst)+'억':'백만 달러');

export function newsItem(row:string[]){
  const [time,sector,title,body,company]=row;
  return item('뉴스',company,title,time+' KST · 합성 '+newsKind(row)+' · '+sector,body,[company,sector]);
}
export function indexItem(s:Snapshot,i:number){
  const q=s.quotes[i];
  return item('지수',scope(s),q.name+' '+fmt(q.point,2)+' · '+pct(q.change),s.time+' KST · '+q.name,
    '전일 종가 '+fmt(q.path[0],2)+' · 상승 '+fmt(q.up)+' · 보합 '+fmt(q.flat)+' · 하락 '+fmt(q.down)+
    (s.region==='kr'?'\n외국인 '+signed(q.flows[0])+'억 · 기관 '+signed(q.flows[1])+'억 · 개인 '+signed(q.flows[3])+'억':''));
}
export const breadthItem=(s:Snapshot)=>item('시장 폭',scope(s),scope(s)+' · 상승 종목 '+s.breadth+'%',s.time+' KST',s.summary);
export function groupItem(s:Snapshot,g:Sector){
  return item('업종',g.name,g.name+' · '+pct(g.change),s.time+' KST · '+scope(s),
    '5일 '+pct(g.week)+' · 20일 '+pct(g.month)+' · '+flow(s,g)+'\n'+g.stocks.map(m=>m.name+' '+pct(m.change)).join(' · '),
    [g.name,...g.stocks.map(m=>m.name)]);
}
export const stockItem=(s:Snapshot,m:Member)=>item('종목',m.name,m.name+' · '+pct(m.change),s.time+' KST · '+m.sector,
  (s.region==='kr'?fmt(m.price)+'원':'$'+fmt(m.price,2))+' · '+flow(s,m)+'\n5일 '+pct(m.week)+' · 20일 '+pct(m.month),[m.name,m.sector]);
export const globalItem=(label:string,value:string,delta:number,at:string)=>item('글로벌 지표',label,label+' '+value,
  at+' KST · 확인 시각','전일 대비 '+(label==='미 10년물'?signed(delta,2)+'%p':pct(delta)));
export function sentimentItem(s:Snapshot,metric:SentimentMetric){
  return item('시장 심리',scope(s),metric.label+' '+sentimentValue(metric)+' '+metric.unit,
    scope(s)+' 최근 마감',metric.basis+'\n최근 5거래일 합성 값 · '+
    metric.path.map(value=>sentimentValue(metric,value)).join(' → '),[scope(s),metric.label]);
}
export const briefItem=(report:Brief)=>item('브리핑',scope(report.market),report.heading,
  report.market.time+' KST · '+report.method,report.notes.join('\n'));

export const stored=(d:Item)=>desk.sources.find(s=>s.location===d.location&&s.title===d.title&&s.company===d.company&&s.text===d.text);
export const matches=(d:Item)=>desk.topics.filter(t=>t.targets.some(n=>(d.targets??[d.company]).includes(n)));
export const related=(d:Item)=>{
  const targets=d.targets??[d.company];
  const existing=stored(d);
  const personal=desk.sources.filter(s=>s.id!==existing?.id&&targets.includes(s.company)).map(s=>({key:s.id,title:s.title,where:s.location}));
  const library=desk.blank?[]:documents.filter(r=>targets.includes(r.company)&&r.category.includes('자료 보관함'))
    .map(r=>({key:r.id==='delivery'?'source':'doc-'+r.id,title:r.headline,where:r.kind}));
  return [...personal,...library];
};
export function discuss(d:Item,go:Navigate,view:Snapshot){
  const source=stored(d);
  const t=desk.begin(d.company,'',source?.id??'',tape.capture(view));
  t.clip=d;
  desk.answer(t,'「'+d.title+'」에서 확인된 사실과 더 확인할 점을 구분해 줘.');
  go(t.id);
}
