// Disposable UXDD session. All data stays in this tab until refresh.
import { accounts, stocks, strategies, summary, weight, type Book, type Strategy, type Stock } from './portfolio';
import { day } from './content';
import { tape } from './tape.svelte';
import { pct, fmt, type Snapshot } from './market';
import { initialTopics, interests, type Topic } from './topics';

export const chatExamples = [
  {key:'challenge', kind:'종목 상담', title:'정정 공시로 바뀐 전제', subject:'한빛전력', question:'정정 공시에서 기존 가설의 반대 근거를 확인해 줘.'},
  {key:'market', kind:'장세 분석', title:'반등이 어디까지 번졌을까?', subject:'시장', question:'반등이 어디까지 번졌을까?'},
  {key:'chat', kind:'종목 상담', title:'한빛전력 납품 일정', subject:'한빛전력', question:'한빛전력 납품 일정에서 무엇이 달라졌어?'},
  {key:'chat-update', kind:'계좌', title:'연습 계좌 수량 확인', subject:'한빛전력', question:'한빛전력 최종 수량이 12주야.'},
  {key:'chat-source', kind:'자료', title:'방송 발언의 정정 구간', subject:'새봄소재', question:'새봄소재 첫 납품에 대한 정정 발언을 확인해 줘.'}
];
export type Navigate = (target:string)=>void;
export type Source = {id:string; title:string; company:string; location:string; text:string; speaker:string; kind?:string; targets?:string[]};
export type Revision = {
  claim:string; test:string; source:string; edition:string; judgment:string;
};
export type Thread = {
  id:string; subject:string; edition:string; account:string; source:string;
  turns:{question:string; reply:string; method:string}[];
  topic?:string; version?:number; clip?:Omit<Source,'id'>;
  sample?:string; title?:string; isolated?:boolean;
};
export type Observation = {
  account:string; stock:Stock; price:number; direction:'이상'|'미만';
  reason:string; thread:string; topic:string; version:number; edition:string;
};
export const stockNames = Object.keys(stocks) as Stock[];
export const closing: Partial<Record<Stock,number>> = {
  '한빛전력':110000,'한결반도체':190000,'삼성전자':82000,'다온은행':100000
};
export const price = (n:number) => n.toLocaleString('ko-KR')+'원';
export const editable = (b:Book) => b.id==='manual'||b.id.startsWith('local-');
export const liveLabel = (s:Snapshot) => '12.15 '+s.time+(s.region==='kr'?' 국내':' 미국')+' 시황';
const reportLine=(s:Snapshot,subject:string)=>{
  const m=s.members.find(item=>item.name===subject);
  return m?m.name+' '+pct(m.change)+' · '+m.sector+' · 거래대금 '+fmt(m.turnover)+(s.region==='kr'?'억 원':'백만 달러'):s.summary;
};
export const editionLabel = (key:string) => tape.contexts[key]?liveLabel(tape.contexts[key]):key==='next' ? '12.16 장전 1판'
  : !key||key==='none' ? '시장판 미연결' : '12.15 '+day[key as keyof typeof day].edition;

class Desk {
  readonly blank = new URLSearchParams(location.search).get('start')==='empty';
  ready = $state(!this.blank);
  today = $state('mid');
  units = $state([8,6]);
  personal = $state<Book[]>([]);
  books = $derived([...(this.blank ? [] : accounts(this.units)), ...this.personal]);
  ownedBooks = $derived(this.books.filter(b=>b.owner==='me'));
  mine = $derived(this.ownedBooks.filter(editable));
  selected = $state('');
  changes = $state<Record<string,string[]>>({});
  plans = $state<Partial<Record<string,Strategy>>>({});
  drafts = $state<Record<string,{plan:Strategy; thread:string; snapshot:string}>>({});
  observations = $state<Observation[]>([]);
  topics = $state<Topic[]>(this.blank ? [] : structuredClone(initialTopics));
  following = $state<string[]>(this.blank ? [] : [...interests]);
  sources = $state<Source[]>([]);
  references = $state<Record<string,string[]>>({});
  attach(topic:string,id:string){
    if(!this.findSource(id)||!this.topics.some(t=>t.id===topic))return;
    const list=this.references[topic]??[];
    if(!list.includes(id))this.references[topic]=[id,...list];
  }
  referenced(topic:string,id:string){
    return this.references[topic]?.includes(id)||this.versions[topic]?.some(v=>v.source===id);
  }
  versions = $state<Record<string,Revision[]>>({});
  selectedVersion = $state<{topic:string;version:number}>();
  threads = $state<Thread[]>([]);
  principles = $state<{text:string;active:boolean}[]>([]);
  methods = $state<string[]>([]);
  method = $state('제품 기본');
  comparison = $state<Record<string,{own:string; speaker:string; verdict:string}>>({});
  mentors = $state(!this.blank);
  requests = $state<Record<string,string>>({});
  findSource(id:string){return this.sources.find(s=>s.id===id)}
  // Consultations may reference a read-only account. Editors use the writable subset.
  ownedBook(id:string){return this.ownedBooks.find(b=>b.id===id)}
  account(id:string){return this.mine.find(b=>b.id===id)}
  plan(id:string){return this.plans[id] ?? strategies[id]}
  exposure(b:Book,s:Strategy){
    const a=summary([b]);
    return s.sector+' '+weight(a.allocation.find(row=>row.name===s.sector)?.amount??0,a.total);
  }
  addSource(data:Omit<Source,'id'>){
    const previous=this.sources.find(s=>(!data.kind||s.title===data.title) && s.company===data.company && s.text===data.text && s.location===data.location && s.speaker===data.speaker);
    if(previous)return previous.id;
    const id='record-'+(this.sources.length+1);
    this.sources.unshift({...data,id});
    return id;
  }
  begin(subject:string,account='',source='',edition=tape.capture(tape.current)){
    if(account)this.selected=this.account(account)?.id??'';
    const id='conversation-'+(this.threads.length+1);
    this.threads.unshift({id,subject,account,source,edition:this.ready||tape.contexts[edition]?edition:'none',turns:[]});
    return this.threads[0];
  }
  isMarket(t:Thread){
    const kind=t.clip?.kind??this.findSource(t.source)?.kind;
    return t.subject==='시장'||t.subject==='국내 시장'||t.subject==='미국 시장'||
      !!kind&&['업종','글로벌 지표','ETF 자금','브리핑','지수','시장 폭'].includes(kind);
  }
  answer(t:Thread,question:string){
    const b=this.ownedBook(t.account);
    const s=b && this.plan(b.id);
    const original=t.clip??this.findSource(t.source);
    const atOpen=t.edition==='open';
    const market=this.isMarket(t);
    const thesis=t.topic&&t.version?this.versions[t.topic]?.[t.version-1]:undefined;
    const action=/비중|매수|손절|추가|늘리|사도|매도|수익|더 사|확대/.test(question);
    const counter=/반대|반증|반례|틀릴/.test(question);
    let reply='';
    if(t.sample==='challenge')reply='2분기 납품 예정액은 120억 원에서 90억 원으로 줄었습니다. 30억 원은 3분기로 이연됐고, 확정 납품액이 100억 원 미만으로 발표될 때 기존 가설을 재검토합니다.';
    else if(t.sample==='chat-update')reply='연습 계좌의 한빛전력 보유 수량을 현재 '+this.units[0]+'주에서 12주로 바꾸는 검토안을 준비했습니다. 아래 카드에서 변경 내용을 확인하고 승인하기 전까지 실제 잔고와 다른 종목은 바뀌지 않습니다.';
    else if(original?.kind)reply='「'+original.title+'」 · '+original.location+' 기준입니다. '+(original.kind==='뉴스'?'기사의 설명을 공시·실적 등 원자료와 대조해야 합니다.':original.kind==='브리핑'?'브리핑의 해석과 실제 관측값을 구분하고 원자료를 확인하세요.':'같은 기간과 집계 범위의 이전 값이 있어야 추세를 판단할 수 있습니다.');
    else if (original) reply='「'+original.title+'」의 '+original.location+'을 확인했습니다. '+(original.speaker?'발언과 실제 결과를 분리하고 같은 기간의 공시로 확인해야 합니다.':'원문에 적힌 계획과 실제로 확인된 결과를 나눠 보세요.');
    else if(t.edition==='none')reply='연결한 시장판이 없어 방향은 미확인입니다. 확인할 원문을 연결하거나 시장판을 먼저 가져오세요.';
    else if(market&&tape.contexts[t.edition])reply=tape.contexts[t.edition].summary;
    else if(market)reply=t.edition==='next'?'어제 마감 기준 상승 종목은 47%입니다. 오늘의 확산 여부는 개장 후 확인합니다.':day[t.edition as keyof typeof day].lead;
    else if(t.subject==='한빛전력')reply=atOpen?'장전 기준 예정액은 120억 원입니다. 납품 계획과 확정 실적은 구분해야 합니다.':'2분기 납품 예정액은 120억 원에서 90억 원으로 줄었습니다. 확정 납품액이 발표되기 전에는 실제 매출을 확정할 수 없습니다.';
    else if(t.subject==='한결반도체')reply=atOpen?'미국 반도체주 반등과 국내 장비 발주는 구분해야 합니다.':'거래대금 집계가 늦고 신규 발주도 확인되지 않았습니다.';
    else if(t.subject==='삼성전자')reply='재고 감소만으로 수요 회복을 판단하기 어렵습니다. 같은 기간의 주문 증가와 출하량을 확인해야 합니다.';
    else reply=t.subject+'에 대한 새로운 기업 근거가 없습니다. 시장 움직임만으로 이 기업의 변화를 확정하기 어렵습니다.';
    if(!original&&!market&&tape.contexts[t.edition])reply=reportLine(tape.contexts[t.edition],t.subject)+'\n'+reply;
    if(original)reply+='\n발췌 · '+original.text.slice(0,125)+(original.text.length>125?'…':'');
    if(thesis)reply+='\n가설 v'+t.version+' · '+thesis.claim+' / 확인 기준 · '+thesis.test;
    if(counter&&t.sample!=='challenge')reply+=' 반증하려면 '+(t.subject==='한빛전력'&&!original&&!thesis?'같은 계약의 2분기 확정 납품액이 100억 원 미만인지 확인하세요.':'기존 주장이 성립하지 않는 사례와 원자료의 누락을 먼저 확인하세요.');
    if(t.turns.length && /달라|변경|장중|정정/.test(question) && atOpen && t.subject==='한빛전력' && this.today!=='open'){
      reply+='\n12.15 장중 1판과 대조 · 장전 120억 원 → 정정 후 90억 원. 30억 원이 다음 분기로 이연됐습니다.';
    }
    if(b){
      const held=summary([b]).rows.find(r=>r.stock===t.subject);
      reply+='\n'+b.name+' · '+(held?held.stock+' '+held.qty+'주 · 계좌의 '+weight(held.amount,summary([b]).total):'해당 종목 보유 기록 없음');
      if(action){
        reply+='\n'+(b.id==='manual'?'지난달 계좌 +8.2%, 비교지수 +9.0%로 시장보다 0.8%p 낮습니다.':'같은 기간의 계좌와 시장 수익률 자료가 부족합니다.')+' 시장 반등에 참여한 효과와 종목 선택의 효과를 나눠 보세요.';
        reply+=s?'\n'+s.title+' · '+s.policy+' 현재 '+this.exposure(b,s)+', '+s.review+' '+s.threshold+'% '+s.direction+' 재검토. 마감 기준은 아직 미확인입니다.':' 적용 중인 전략이 없습니다.';
        for(const c of this.observations.filter(c=>c.account===b.id&&c.stock===t.subject))reply+='\n관찰 조건 · '+c.stock+' 종가 '+price(c.price)+' '+c.direction;
      }
    }
    const principles=this.principles.filter(rule=>rule.active).map(rule=>rule.text);
    if(principles.length&&!t.isolated)reply+='\n내 투자 원칙 · '+principles.join(' / ');
    t.turns.push({question,reply,method:this.method});
  }
  // The user may cite the dated edition without registering its text a second time.
  editionSource(t:Thread):Source|undefined {
    if(t.clip)return {...t.clip,id:'edition'};
    if(t.edition==='none')return;
    const view=tape.contexts[t.edition];
    if(view)return {id:'edition',title:t.subject+' · '+editionLabel(t.edition),company:t.subject,
      text:reportLine(view,t.subject),location:editionLabel(t.edition),speaker:''};
    const edition=day[t.edition as keyof typeof day];
    let text=edition?.lead??'전일 마감 상승 종목 47% · 상위 10개 제외 45%.';
    if(t.subject==='한빛전력')text+=t.edition==='open'
      ?' 내년 2분기 납품 예정액 120억 원. 확정액은 분기 말 확인.'
      :' 정정 공시의 2분기 납품 예정액 90억 원. 확정액 미공개.';
    return {id:'edition',title:t.subject+' · '+editionLabel(t.edition),company:t.subject,
      text,location:editionLabel(t.edition)+' · '+(edition?.time??'08:20')+' 시황',speaker:''};
  }
  issueFor(t:Thread){
    return this.topics.find(q=>q.id===t.topic);
  }
  save(question:string,company:string,revision:Revision,topic?:Topic){
    if(!topic){
      const id='topic-'+(this.topics.length+1);
      this.topics.unshift({id,question,targets:[company]});
      topic=this.topics[0];
    }
    if(company!=='시장'&&!topic.targets.includes(company))topic.targets.push(company);
    if(company==='시장')topic.targets=topic.targets.map(n=>n==='시장'?'국내 시장':n);
    this.versions[topic.id]=[...(this.versions[topic.id]??[]),revision];
    topic.observation=revision.claim;
    topic.next=revision.test;
    return topic.id;
  }
}
export const desk = new Desk();
