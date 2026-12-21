// UXDD only. Positions, valuations, trades and people are fictional.
// The sample is a single KRW snapshot. Amounts are in units of 10,000 KRW.
export const people = [
  {id:'me', name:'나'},
  {id:'sy', name:'서윤'},
  {id:'dh', name:'도현'}
];
export const stocks = {
  '삼성전자': ['반도체', 8],
  '한결반도체': ['반도체', 20],
  '미래반도체': ['반도체', 10],
  '한빛전력': ['전력기기', 10],
  '새봄소재': ['소재', 5],
  '다온은행': ['금융', 10],
  '가상 지수펀드': ['분산형 펀드', 10]
} as const;
export type Stock = keyof typeof stocks;
type Position = [Stock, number];
// Each account has its own mandate, even when two owners use the same account name.
export type Strategy = {
  title: string; policy: string; sector: (typeof stocks)[Stock][0] | '현금';
  threshold: number; direction: '이상' | '미만'; review: string;
};
export const strategies: Partial<Record<string,Strategy>> = {
  manual: {title:'전력기기 집중도 관리', policy:'전력기기 비중을 바꾸기 전에 수주 가설과 업종 쏠림을 함께 점검한다.',
    sector:'전력기기',threshold:25,direction:'이상',review:'12월 15일 마감'},
  main: {title:'반도체 사이클 투자', policy:'메모리 주문과 재고 흐름을 기준으로 편입 종목을 검토한다. 같은 업종의 종목은 합산해 관리한다.',
    sector:'반도체',threshold:65,direction:'이상',review:'주간 마감'},
  pension: {title:'지수펀드 장기 적립', policy:'매달 지수펀드를 적립하고 분기마다 현금과 펀드의 비중을 다시 맞춘다.',
    sector:'분산형 펀드',threshold:75,direction:'미만',review:'분기 말'},
  broker: {title:'수주 산업 분산 투자', policy:'수주 잔고가 늘어나는 기업을 여러 업종에 나눠 담고 전력기기 쏠림을 확인한다.',
    sector:'전력기기',threshold:55,direction:'이상',review:'주간 마감'},
  isa: {title:'배당금 재투자', policy:'배당금으로 보유 종목을 추가할 때 금융주 비중을 먼저 확인한다.',
    sector:'금융',threshold:75,direction:'이상',review:'월말'},
  long: {title:'장기 분산 운용', policy:'지수펀드와 개별 기업을 함께 보유하고 정기 매수에 쓸 현금을 남긴다.',
    sector:'현금',threshold:10,direction:'미만',review:'월말'}
};
export type Book = {
  id: string; owner: string; name: string; cash: number; positions: Position[];
  trades: {stock: Stock; text: string}[];
};
export function accounts(q: number[]): Book[] {
  return [
    {id:'manual',owner:'me',name:'연습 계좌',cash:50,
      positions:[['한빛전력',q[0]],['한결반도체',q[1]]],trades:[]},
    {id:'main',owner:'me',name:'위탁 계좌',cash:100,
      positions:[['삼성전자',40],['한빛전력',5],['미래반도체',3]],
      trades:[{stock:'삼성전자',text:'12.11 · 매수 10주'}]},
    {id:'pension',owner:'me',name:'연금 계좌',cash:50,
      positions:[['가상 지수펀드',20]],trades:[]},
    {id:'broker',owner:'sy',name:'위탁 계좌',cash:30,
      positions:[['삼성전자',10],['한빛전력',24],['새봄소재',10]],
      trades:[{stock:'삼성전자',text:'12.10 · 매도 2주'}]},
    {id:'isa',owner:'sy',name:'절세 계좌',cash:20,
      positions:[['삼성전자',5],['다온은행',14]],
      trades:[{stock:'삼성전자',text:'12.09 · 매수 5주'}]},
    {id:'long',owner:'dh',name:'장기 계좌',cash:80,
      positions:[['다온은행',32],['가상 지수펀드',30],['새봄소재',20]],trades:[]}
  ];
}
export function summary(books: Book[]) {
  const positions = new Map<Stock,number>();
  const sectors = new Map<string,number>();
  let total = 0, cash = 0;
  for (const book of books) {
    cash += book.cash;
    for (const [stock,qty] of book.positions) {
      if (qty>0) positions.set(stock, (positions.get(stock) ?? 0)+qty);
    }
  }
  const rows = Array.from(positions, ([stock,qty]) => {
    const [sector,price] = stocks[stock];
    const amount = price*qty;
    sectors.set(sector, (sectors.get(sector) ?? 0)+amount);
    total += amount;
    return {stock,qty,amount,sector};
  }).sort((a,b)=>b.amount-a.amount);
  const allocation = Array.from(sectors, ([name,amount])=>({name,amount})).sort((a,b)=>b.amount-a.amount);
  allocation.push({name:'현금',amount:cash});
  return {rows, allocation, total:total+cash, cash};
}
export const money = (n:number) => n.toLocaleString('ko-KR')+'만 원';
export const weight = (n:number,d:number) => d>0 ? (n*100/d).toFixed(1)+'%' : '—';
export const pathFor = (id:string) => id==='me' ? 'account' : 'owner-'+id;
export const planFor = (id:string) => id==='manual' ? 'plan' : 'plan-'+id;
export const ledgerFor = (id:string) => id==='manual' ? 'history' : 'trades-'+id;
export const bookFor = (id:string) => id==='pension'?'pension':'book-'+id;
export function selectedBook(route:string,books:Book[]){
  return books.find(b=>bookFor(b.id)===route || ledgerFor(b.id)===route ||
    planFor(b.id)===route || (b.id==='manual' && route==='update'));
}
export function ownerOf(route:string,books:Book[]){
  return selectedBook(route,books)?.owner ?? people.find(p=>pathFor(p.id)===route)?.id;
}
