// UXDD only. A deterministic, time-indexed synthetic feed; prices, flows and stories are fictitious.
export type Region='kr'|'us';
export const fmt=(n:number,d=0)=>n.toLocaleString('ko-KR',{minimumFractionDigits:d,maximumFractionDigits:d});
export const signed=(n:number,d=0)=>(n>0?'+':'')+fmt(n,d);
export const pct=(n:number)=>signed(n,2)+'%';
export const tone=(n:number)=>n>0?'rise':n<0?'fall':'flat-value';
export type SentimentMetric={
  label:string;
  basis:string;
  decimals:number;
  unit:'pt'|'배'|'점';
  path:[number,number,number,number,number];
};
export const sentimentByRegion:Record<Region,SentimentMetric[]>={
  kr:[
    {label:'VKOSPI',basis:'코스피200 옵션 가격에 반영된 향후 30일간의 기대 변동성을 연율로 표시해요.',
      decimals:1,unit:'pt',path:[25.2,24.1,23.6,24.2,24.8]},
    {label:'코스피200 풋콜',basis:'같은 거래일의 코스피200 풋옵션 거래량을 콜옵션 거래량으로 나눈 값이에요. 1.00이면 두 거래량이 같아요.',
      decimals:2,unit:'배',path:[0.97,1.05,1.12,1.04,1.08]},
    {label:'국내 공포·탐욕',basis:'국내 증시의 추세, 상승 참여도, 변동성, 거래량을 0~100점으로 요약하는 시안이에요. 화면의 점수는 합성 예시예요.',
      decimals:0,unit:'점',path:[51,49,45,46,43]}
  ],
  us:[
    {label:'VIX',basis:'S&P 500 지수 옵션 가격에 반영된 향후 30일간의 기대 변동성을 연율로 표시해요.',
      decimals:1,unit:'pt',path:[17.4,17.8,19.2,18.9,18.6]},
    {label:'S&P 500 풋콜',basis:'같은 거래일의 Cboe S&P 500 지수 옵션 풋 거래량을 콜 거래량으로 나눈 값이에요. 1.00이면 두 거래량이 같아요.',
      decimals:2,unit:'배',path:[0.89,0.91,1.03,0.96,0.92]},
    {label:'피어앤그리드',basis:'CNN의 미국 주식시장 심리 지수예요. 시장 폭, 변동성, 풋콜 비율 등을 포함한 7개 지표를 0~100점으로 요약해요.',
      decimals:0,unit:'점',path:[61,58,52,54,56]}
  ]
};
export const sentimentValue=(metric:SentimentMetric,value=metric.path[4])=>fmt(value,metric.decimals);

export const stamp=(n:number)=>new Date((11*3600+20*60+n*10)*1000).toISOString().slice(11,19);
const move=(step:number,seed:number)=>Math.sin(step*.63+seed)-Math.sin(seed);
const round=(n:number)=>Math.round(n*100)/100;
const paths=[
 [4000,4009,4012,4008,4019,4023,4018,4028,4025,4037,4041,4033,4039,4045,4040,4049.60],
 [880,882,884,881,879,883,881,880,878,879,875,877,875,874,878,876.48],
 [6000,5992,6003,6019,6016,6020,6027,6017,6034,6048,6041,6039,6044.4],
 [20000,20033,20080,20145,20110,20190,20120,20200,20167,20210,20198,20212],
 [44000,43871,43850,44015,44115,44000,44078,44128,44090,44061.6]
];
export function indices(n:number,region:Region){
  return (region==='kr'?[0,1]:[2,3,4]).map(i=>{
    const base=paths[i];
    const size=Math.min(48,n);
    const path=region==='kr'?[...base,...Array.from({length:size},(_,j)=>
      round(base.at(-1)!+move(Math.round((j+1)*n/size),i*2)*(i===0?4:.9)))]:base;
    const point=path.at(-1)!;
    const change=round((point/base[0]-1)*100);
    const up=[72,51,302,1385,17][i]+(i<2?Math.round(move(n,3*i)*3):0);
    const flat=[7,5,11,52,1][i], count=[160,140,500,3000,30][i];
    const foreign=[3240,-760,0,0,0][i]+Math.round(move(n,3+i)*65);
    const inst=[860,-310,0,0,0][i]+Math.round(move(n,i)*35);
    const fund=[420,-115,0,0,0][i]+Math.round(move(n,i)*8);
    // Independent synthetic observations. Other investor categories are not shown.
    const retail=[-3850,940,0,0,0][i]+Math.round(move(n,9+i)*22);
    const flows=[foreign,inst,fund,retail];
    return {name:['코스피','코스닥','S&P 500','나스닥','다우'][i],path,point,change,up,flat,count,
      down:count-up-flat,flows,turnover:(i===0?132470:83550)+n*(i===0?31:24),
      week:[3.08,-1.28,1.64,2.08,.27][i],month:[5.41,2.35,3.86,5.13,1.18][i]};
  });
}
export type IndexQuote=ReturnType<typeof indices>[number];

type SectorInput<T>=[name:string,rate:number,week:number,month:number,turnover:number,streak:number,...stocks:[T,T,T]];
// Foreign and institutional flows belong to individual stocks, independently of cap weights.
type DomesticQuote=[name:string,foreign:number,institution:number];
const domestic:SectorInput<DomesticQuote>[]=[
 ['반도체',3.21,7.12,11.52,36520,4,['삼성전자',1970,1250],['한결반도체',930,180],['미래반도체',-40,-100]],
 ['전력기기',1.76,5.85,9.7,11400,3,['한빛전력',657,150],['한강전선',-164,-282],['동진변압기',47,-50]],
 ['금융',0.65,1.27,5.24,13400,2,['다온은행',307,29],['우리손보',382,-93],['해솔금융',-79,206]],
 ['소재',-0.92,-2.88,1.84,9100,1,['새봄소재',-480,-120],['한길화학',310,315],['우리금속',-300,30]],
 ['자동차',0.27,-1.6,4.31,16270,2,['한울모터스',185,140],['보람부품',350,262],['미래차체',-105,-247]],
 ['헬스케어',-1.53,-3.21,-2.9,14420,1,['이음바이오',-535,-381],['하늘제약',-62,75],['솔빛메디컬',-163,-176]],
 ['조선',2.14,3.65,8.73,12670,3,['바다중공업',272,290],['국제선박',-112,-190],['동해엔진',362,618]],
 ['인터넷',-1.14,-2.4,-4.24,11080,2,['들꽃포털',-430,-93],['마루플랫폼',-240,-185],['이음게임',140,186]],
 ['이차전지',-2.42,-7.1,-13.52,18360,5,['새길배터리',-867,-470],['해솔셀',210,-55],['하나전극',-342,-85]],
 ['유통',-0.31,0.58,1.61,4280,1,['미소백화점',68,24],['오늘마켓',-241,73],['푸른유통',-7,113]],
 ['로봇',1.02,6.57,13.6,7040,2,['다온로봇',480,290],['미래기어',-579,-90],['새봄자동화',-221,-106]],
 ['건설',-0.58,-1.1,-0.87,5200,2,['새한건설',-180,82],['누리주택',190,-150],['맑은토목',38,-122]]
];
const overseas:SectorInput<string>[]=[
 ['반도체',2.30,5.2,12.45,28350,3,'엔비디아','브로드컴','마이크론'],
 ['소프트웨어',1.34,2.6,6.74,13200,2,'마이크로소프트','오라클','어도비'],
 ['플랫폼',.79,1.5,2.6,8800,2,'알파벳','메타','넷플릭스'],
 ['소비재',-.42,-1.22,2.52,7800,1,'아마존','테슬라','나이키'],
 ['금융',-.68,-1.12,-2.3,4100,2,'JP모건','골드만삭스','비자'],
 ['산업재',.97,2.65,6.5,3950,3,'GE','캐터필러','보잉'],
 ['전력',1.57,3.24,7.8,3240,4,'이튼','버티브','듀크에너지'],
 ['에너지',-1.91,-3.92,-7.05,2890,2,'엑슨모빌','셰브런','코노코필립스'],
 ['헬스케어',-.38,-2.16,1.45,3900,1,'릴리','존슨앤드존슨','화이자']
];
// Synthetic prior-close capitalizations only, in 억 원 (KR) or USD millions (US).
// Separate from turnover and the larger, independent breadth sample.
const sectorCaps:Record<Region,Record<string,number>>={
  kr:{반도체:980000,전력기기:520000,금융:780000,소재:435000,자동차:700000,헬스케어:560000,
    조선:490000,인터넷:625000,이차전지:580000,유통:370000,로봇:398000,건설:355000},
  us:{반도체:920000,소프트웨어:880000,플랫폼:830000,소비재:730000,금융:610000,
    산업재:540000,전력:420000,에너지:500000,헬스케어:595000}
};
// Preserve sector totals when dividing money into whole reporting units.
function portions(total:number){
  const first=Math.round(total*.5),second=Math.round(total*.3);
  return [first,second,total-first-second];
}
export function sectors(n:number,region:Region){
  const k=region==='kr'?n:0;
  return (region==='kr'?domestic:overseas).map(([name,rate,week,month,value,streak,...listings],i)=>{
    const change=round(rate+.16*move(k,i+1));
    const turnover=value+k*(12-i);
    const amounts=portions(turnover);
    const stocks=listings.map((listing,j)=>{
      const [company,foreign,inst]=typeof listing==='string'?[listing,0,0] as const:listing;
      const seed=3*i+j;
      const share=[.5,.3,.2][j];
      const adjustment=[1.05,-.86,-1.335][j]*Math.sign(rate);
      const diff=round(change+adjustment);
      const previousCap=sectorCaps[region][name]*share;
      const marketCap=previousCap*(1+diff/100);
      const ref=[78100,205000,102000,85800,52300,36200,22500,54000,33100,61400,43600,16800][i];
      const price=region==='kr'?Math.round(ref*(1+diff/100)*(1+j*.18)/100)*100:round(ref/420*(1+diff/100)*(1+j*.18));
      return {name:company,sector:name,previousCap,marketCap,change:diff,week:week+adjustment,month:month+adjustment,price,
        foreign:foreign+Math.round(8*move(k,2*seed)),inst:inst+Math.round(7*move(k,2*seed+1)),
        turnover:amounts[j],
        streak:Math.max(1,streak-j)};
    });
    const foreign=stocks.reduce((total,m)=>total+m.foreign,0);
    const inst=stocks.reduce((total,m)=>total+m.inst,0);
    return {name,change,week,month,turnover,foreign,inst,streak,stocks};
  });
}
export type Sector=ReturnType<typeof sectors>[number];
export type Member=Sector['stocks'][number];
export const focusNews=[
 ['11:16','반도체','메모리 가격 반등, 장비 발주도 따라올까','재고가 줄었지만 신규 주문과 출하량은 아직 확인되지 않았습니다.','삼성전자'],
 ['11:08','조선','조선사 수주 잔고 증가, 엔진 공급사로 매수세 확산','인도 예정 시점과 실제 수익 인식 시점은 다릅니다.','바다중공업'],
 ['10:54','이차전지','원재료 가격 하락과 재고 부담이 동시에 부각','공급 단가 반영 시차와 재고 평가액을 대조할 필요가 있습니다.','새길배터리'],
 ['10:39','로봇','자동화 설비 투자 계획 발표로 관련주 거래 증가','계획 발표 이후 실제 계약 금액은 미공개입니다.','다온로봇'],
 ['10:20','전력기기','한빛전력, 2분기 납품 예정액 120억 → 90억 정정','30억 원이 다음 분기로 이연됐습니다. 총계약액은 변하지 않았습니다.','한빛전력','delivery'],
 ['09:50','헬스케어','임상 일정 변경 공시 이후 업종 내 등락 엇갈려','변경 범위가 개별 회사에 국한되는지 확인이 필요합니다.','이음바이오']
];
export const usNews=[
 ['05:50','반도체','미국 반도체 +2.30% · 설비투자 기대 재부각','국내 장비 발주로 이어졌는지는 아직 미확인입니다.','엔비디아'],
 ['05:27','전력','데이터센터 전력망 투자 확대 계획','변압기 공급사와 국내 고객사별 납기 변화를 함께 확인합니다.','이튼'],
 ['04:32','소프트웨어','클라우드 매출 발표 후 소프트웨어 대형주 강세','매출 대비 자본 지출과 감가상각비의 변화를 점검합니다.','마이크로소프트'],
 ['03:13','에너지','유가 하락 속 에너지 대형주 동반 약세','유가 변화와 정제마진은 구분해서 봅니다.','엑슨모빌']
];
export function macro(n:number){
  return [
    ['달러·원',fmt(1378.6+move(n,1)*.45,2),round(-.20+.02*move(n,1))],
    ['나스닥 선물',fmt(20242+move(n,2)*8),round(.15+.04*move(n,2))],
    ['S&P 500 선물',fmt(6055+move(n,3)*2),round(.12+.03*move(n,3))],
    ['미 10년물','4.18%',-.03],['VIX','16.34',-3.14],['WTI','$72.85',-1.32],
    ['금','$2,708',.45],['달러인덱스','103.20',-.24],['미국 반도체','5,245.60',2.30],['EWY','$69.14',1.24]
  ] as [string,string,number][];
}
// This fixture has one record per story. Only the explicit filing key links a correction.
export const newsKind=(row:string[])=>row[5]==='delivery'?'정정 공시':'뉴스';
export function breadthFromCounts(up:number,size:number,top:readonly number[]){
  if(size<=0||up<0||up>size)return;
  const breadth=Math.round(100*up/size);
  if(top.length!==10||size<=10||!top.every(Number.isFinite))return {breadth};
  const topUp=top.filter(change=>change>0).length;
  if(up<topUp||up-topUp>size-top.length)return {breadth};
  return {breadth,topUp,outside:Math.round(100*(up-topUp)/(size-top.length))};
}
export function snapshot(n:number,region:Region) {
  const quotes=indices(n,region);
  const groups=sectors(n,region);
  const members=groups.flatMap(s=>s.stocks);
  const sample=region==='kr'?quotes:quotes.slice(0,1);
  const up=sample.reduce((sum,q)=>sum+q.up,0);
  const size=sample.reduce((sum,q)=>sum+q.count,0);
  const foreign=quotes[0].flows[0]+quotes[1].flows[0];
  const leaders=[...groups].sort((a,b)=>b.change-a.change);
  // A separate mock cap-ranked sample, distinct from the sector table and turnover leaders.
  const top=region==='kr'?[2.3,1.4,1.2,1.7,0.3,-0.6,1.8,0.9,0.4,round(.2+move(n,6))]:[];
  const {breadth,topUp,outside}=breadthFromCounts(up,size,top)!;
  const participation=outside==null?'제외 표본 미확인':'상위 10개 제외 '+outside+'%';
  const time=region==='kr'?stamp(n):'06:00:00';
  const lead=quotes.map(q=>q.name+' '+pct(q.change)).join(' · ');
  const summary=lead+'. '+(region==='kr'?'국내 표본 '+size+'개 중 '+up+'개 상승('+breadth+'%), 시총 '+participation+'. 외국인 합산 '+signed(foreign)+'억 원.':'S&P 500 표본 상승 비율 '+breadth+'%.');
  return {region,time,quotes,groups,members,up,size,foreign,leaders,breadth,topUp,outside,participation,lead,summary};
}
export type Snapshot=ReturnType<typeof snapshot>;
