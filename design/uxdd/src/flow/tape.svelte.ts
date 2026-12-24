import { snapshot, type Region, type Snapshot } from './market';

export type Brief = {id:string; market:Snapshot; method:string; heading:string; notes:string[]};
class Tape {
  tick=$state(0);
  auto=$state(false);
  region=$state<Region>('kr');
  tab=$state('종합');
  current=$derived(snapshot(this.tick,this.region));
  reports=$state<Brief[]>([]);
  draft=$state<Brief>();
  contexts=$state<Record<string,Snapshot>>({});
  capture(view:Snapshot){
    const key='quote-'+(view.region)+'-'+view.time;
    this.contexts[key]??=view;
    return key;
  }
  advance(){if(this.tick<1499)this.tick++;else this.auto=false}
  prepare(method:string){
    const s=this.current;
    const best=s.leaders[0],worst=s.leaders.at(-1)!;
    const kr=s.region==='kr';
    const notes=[
      s.summary,
      best.name+' 업종이 '+best.change.toFixed(2)+'%로 가장 강했고, '+worst.name+' 업종은 '+worst.change.toFixed(2)+'%였습니다.',
      kr?'상위 10개를 제외한 상승 비율이 과반을 회복하는지 확인합니다. 업종 내 대형주를 제외한 종목의 거래대금도 함께 대조합니다.':'시간외 선물과 국내 관련 업종의 반응을 분리해 확인합니다.'
    ];
    if(method!=='제품 기본')notes.push('내 점검 질문 · '+method);
    this.draft={id:'report-'+(this.reports.length+1),market:s,method,notes,
      heading:(kr?'국내':'미국')+' 시장 · '+best.name+' 강세, '+worst.name+' 약세'};
  }
  save(){
    const draft=this.draft;
    if(!draft)return;
    this.reports.unshift(draft);
    this.draft=undefined;
    return draft.id;
  }
}
export const tape=new Tape();
