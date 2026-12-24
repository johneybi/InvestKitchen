<script lang="ts">
  import { X, ExternalLink, Pause, Play, RefreshCw } from '@lucide/svelte';
  import { tick } from 'svelte';
  import { tape } from './tape.svelte';
  import { personal, share } from './personal.svelte';
  import { money, stocks } from './portfolio';

  let {failed,empty}:{failed:boolean;empty:boolean}=$props();
  let panel:HTMLDialogElement;
  let page=$state('지수·종목');
  let canSwitch=$state(false);
  const kr=$derived(tape.region==='kr');
  const view=$derived(tape.current);
  const balance=$derived(personal.balance);
  const pages=$derived(['지수·종목','시장 폭','수급·업종','뉴스·공시','해외 지표','ETF 자금',...(personal.hidden?[]:['내 계좌','연구·기록'])]);
  const links={
    quotes:['KRX 수신 안내','https://openapi.krx.co.kr/contents/OPP/DATA/OPPDATA003.jsp'],
    products:['KRX 분배상품','https://openapi.krx.co.kr/contents/OPP/DATA/OPPDATA002.jsp'],
    index:['금융위 지수시세','https://www.data.go.kr/data/15094807/openapi.do'],
    prices:['금융위 주식시세','https://www.data.go.kr/data/15094808/openapi.do'],
    dart:['OpenDART 공시 검색','https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001'],
    treasury:['미 재무부 일별 금리표','https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?field_tdr_date_value=202501&type=daily_treasury_yield_curve']
  };
  const days=[{day:'2025-01-02',rate:4.57},{day:'2025-01-03',rate:4.60}];
  export async function open(topic='지수·종목',switchable=false){
    canSwitch=switchable;
    page=pages.includes(topic)?topic:pages[0];
    await tick();
    panel.showModal();
    panel.scrollTop=0;
  }
</script>

{#snippet refs(ids:(keyof typeof links)[])}
  <div class="refs">
    {#each ids as id}
      <a href={links[id][1]} target="_blank" rel="noreferrer">{links[id][0]} <ExternalLink size={12}/></a>
    {/each}
  </div>
{/snippet}

<dialog bind:this={panel} class="origins" aria-label="자료 출처와 기준">
  <div class="top"><h2>자료 출처와 기준</h2><button aria-label="출처 닫기" onclick={()=>panel.close()}><X size={18}/></button></div>
  <div class="note">
    <span>합성 예시 · {failed?'시세 미수신':kr?'12.15 '+view.time+' KST':'12.14 미국 종가'} · 외부 시세·계좌 미연결</span>
    {#if canSwitch}
      <div class="note-tools">
        <button disabled={failed} onclick={()=>tape.advance()}><RefreshCw size={12}/> 지금 갱신</button>
        <button disabled={failed} aria-pressed={tape.auto} onclick={()=>tape.auto=!tape.auto}>
          {#if tape.auto}<Pause size={12}/> 자동 갱신 끄기{:else}<Play size={12}/> 10초 재생{/if}
        </button>
        <button onclick={()=>{personal.savedOnly=!personal.savedOnly;panel.close()}}>{personal.savedOnly?'시세 예시 켜기':'저장 자료만 보기'}</button>
      </div>
    {/if}
  </div>
  <div class="mk-options">
    {#each pages as topic}<button aria-pressed={topic===page} onclick={()=>page=topic}>{topic}</button>{/each}
  </div>
  {#if page==='지수·종목'}
    <h3>{kr?'국내 지수와 종목':'미국 지수와 종목'} · {failed?'시세 미수신':kr?'12.15 '+view.time+' KST 예시':'12.14 미국 종가 예시'}</h3>
    <p>{kr?'코스피·코스닥과 종목의 등락은 같은 시장 전일 종가 대비입니다. 점선은 전일 종가입니다.':'미국 현지 거래일의 정규장 마감과 한국 시각을 구분합니다. 장중 선물을 종가로 쓰지 않습니다.'}</p>
    <p>종목 순위는 {failed||empty?'자료 미수신으로 보류합니다.':'예시 '+view.members.length+'개 종목에 한정합니다.'} 60거래일의 고가 이력이 없어 신고가 판정은 보류합니다.</p>
    <h3>실제 연결 후보</h3>
    <p>선택 종목과 지수는 기존 토스증권 읽기 전용 조회에서 지원 종목과 시각을 확인해야 합니다. 전체 순위에는 시장 전체 자료가 따로 필요합니다.</p>
    {#if kr}
      <p>금융위 국내 일별 자료는 다음 영업일 13시 이후 갱신됩니다. 과거 대조에만 사용합니다.</p>
    {:else}
      <p>기존 수집기의 미국 일봉은 과거 비교 후보입니다. 나스닥·다우·S&amp;P 500별 마감값과 시장 폭의 공급 범위는 미확정입니다.</p>
    {/if}
    {#if kr}{@render refs(['quotes','index','prices'])}{/if}
  {:else if page==='시장 폭'}
    <h3>상승 비율 · 같은 시각의 표본</h3>
    {#if failed}<p>시세 미수신으로 계산을 보류했어요.</p>
    {:else}
      <div class="sample">
        <b>{kr?'코스피 160개 + 코스닥 140개':'S&P 500'} · {view.time} KST</b>
        <span>상승 {view.up}개 ÷ {view.size}개 = {view.breadth}%</span>
        {#if kr&&view.topUp!=null}
          <span>시총 상위 10개 제외 · 그중 상승 {view.topUp}개</span>
          <b>({view.up} − {view.topUp}) ÷ ({view.size} − 10) ≈ {view.outside}%</b>
        {/if}
      </div>
    {/if}
    <p>해당 거래일의 구성 종목, 전일 종가와 현재 가격, 시총 순위가 필요합니다. 일부 관심주나 거래대금 상위 목록으로는 전체 시장 폭을 계산할 수 없습니다.</p>
    <p>표본·시점이 맞지 않으면 해당 비율을 보류합니다. 종목 순위 표본과 시장 폭 표본은 따로 관리합니다.</p>
    {#if kr}{@render refs(['products','prices'])}{/if}
  {:else if page==='수급·업종'}
    <h3>투자자별 순매수 · 공급 미확정</h3>
    <p>국내 수급은 투자자별 매수대금에서 매도대금을 뺀 값입니다. 장중 추정치와 마감 확정치를 분리합니다. 연기금은 기관에 포함됩니다.</p>
    <p>투자자별 자료는 KRX 분배상품과 허용된 정보사업자 피드를 확인해야 합니다. 장중 추정치를 받지 못하면 종가 자료에만 기준일을 표시합니다.</p>
    <h3>업종 지도 · {kr?'국내':'미국'} 표본</h3>
    <p>섹터맵은 {kr?'국내 36':'미국 27'}개 합성 종목을 사용합니다. 제목과 간격을 제외한 칸의 면적은 가상 시가총액에 비례하며 색은 전일 종가 대비 등락률입니다. 업종을 확대하면 선택 업종 안에서 비중을 계산합니다.</p>
    <p>섹터 강도는 전일 시가총액을 가중치로 적용한 업종 등락률 순입니다. {kr?'종목 수급 상위는 전체 표본에서 종목별 외국인·기관의 당일 누적 순매수를 합쳐 양수인 상위 5개를 표시합니다. 업종 수급은 각 종목의 합계입니다.':'미국 표본은 투자자별 순매수가 없어 종목별 거래대금 순위를 표시합니다.'} 실제 비교에는 동일 시점의 가격·상장주식 수·업종 분류와 기업행사 반영 기준이 필요합니다.</p>
    {@render refs(['products','quotes'])}
  {:else if page==='뉴스·공시'}
    <h3>기사와 정정 공시는 따로 추적합니다</h3>
    <p>이 화면의 제목과 시간은 예시입니다. 기사 공급처는 미정입니다. 직접 등록한 자료는 지식에 남습니다. 실제 뉴스에는 발행처, 원문 링크, 최초 발행과 수정 시각이 필요합니다. 같은 원문을 옮긴 기사는 한 건으로 묶습니다.</p>
    <p>공시 후보는 금융감독원 OpenDART입니다. 접수번호로 원문을 열고 정정 전후의 같은 항목을 대조합니다. 목록만으로 금액을 확정하지 않습니다.</p>
    <p>회사 식별자가 연결된 공시와 같은 업종의 기사를 구별합니다. 멘토 의견은 발언 시각과 원문 구간을 보존합니다.</p>
    {@render refs(['dart'])}
  {:else if page==='해외 지표'}
    <h3>시장별 기준 시각</h3>
    <p>환율과 지수 선물은 관측 시각, 원유와 금은 상품·월물, 미국 주식은 현지 거래일과 종가를 확인합니다. 실시간 환율·선물·변동성 지수는 공급 미확정입니다.</p>
    <h3>원자료 대조 예시 · 미 국채 10년물</h3>
    <div class="sample">
      {#each days as d}<span>{d.day} · {d.rate.toFixed(2)}%</span>{/each}
      <b>전일 대비 +{(days[1].rate-days[0].rate).toFixed(2)}%p</b>
    </div>
    <p>미 재무부 일별 수익률표의 10 Yr 열에서 확인한 과거 두 관측입니다. 오늘 시세와 브리핑에는 포함하지 않습니다.</p>
    {@render refs(['treasury'])}
  {:else if page==='ETF 자금'}
    <h3>설정·환매 자료 미연결</h3>
    <p>국내 상장 ETF별 일별 설정액과 환매액, 기준일, 통화가 있어야 기간별 순유입액을 합산할 수 있습니다.</p>
    <p>거래대금, 옵션 계약량, 가격에 따른 순자산 증감은 순유입액으로 사용하지 않습니다. 원자료가 없어 순위를 표시하지 않습니다.</p>
  {:else if page==='내 계좌'&&!personal.hidden}
    <h3>저장 잔고 · {personal.chosen?.name??'나 · 전체 계좌'}</h3>
    <p>수량과 현금은 직접 확인한 잔고를 사용합니다. 이 예시의 평가 단가는 12.15 11:20에 고정되어 있습니다. 장중 등락과 개인 수익률은 다릅니다.</p>
    {#if personal.books.length&&personal.valued}
      <div class="sample">
        {#each balance.rows as r}
          <span>{r.stock}　{r.qty}주 × {money(stocks[r.stock][1])} = {money(r.amount)} · {share(r.amount,balance.total)}</span>
        {/each}
        <b>평가액 {money(balance.total-balance.cash)} + 현금 {money(balance.cash)} = {money(balance.total)}</b>
      </div>
    {:else}<p>잔고나 평가 기준이 부족해 전체 평가액을 계산하지 않습니다.</p>{/if}
  {:else if page==='연구·기록'&&!personal.hidden}
    <h3>지금 확인할 변화</h3>
    <p>원문 개정과 읽은 판, 보유 종목, 연결한 가설 및 적용 중인 계좌 기준을 대조합니다. 정정된 예정액으로 실제 납품 조건을 판정하지 않습니다.</p>
    <p>관심 등록, 보관한 지식, 가설 판본, 계좌를 제외한 대화와 요청해 만든 브리핑은 이 탭의 기록입니다. 새로고침하면 입력과 읽음 기록이 초기화됩니다.</p>
  {/if}
</dialog>

<style>
  .origins{width:min(580px,94vw);padding:21px;max-height:88vh;overflow:auto;font-size:14px}
  .top,.refs,.refs a{display:flex;align-items:center;gap:6px}
  .top{justify-content:space-between}
  .refs{flex-wrap:wrap;gap:8px 18px;margin-top:14px}
  a{font-size:13px;color:#285698}
  h3{font-size:15px;margin:16px 0 7px}
  p{margin:7px 0;color:#485970;line-height:1.62}
  .note button{color:#285698;padding:3px 0;text-decoration:underline;font-size:12px}
  .note-tools{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
  .note{display:flex;gap:8px;justify-content:space-between;align-items:center;flex-wrap:wrap;font-size:13px;background:#f1f5fa;border-radius:6px;padding:8px 10px;margin:10px 0}
  .sample{display:grid;gap:5px;border-left:3px solid #7596c4;padding:5px 12px;margin:10px 0;font-size:13px}
</style>
