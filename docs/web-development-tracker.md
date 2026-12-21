# 인베스트 키친 개발 추적표

[제품 요구사항](product-plan.md#web-ia) · [기능 상세 명세](web-feature-spec.md) · [구현 계획](web-implementation-plan.md) · [기존 T01~T35 근거](investment-workflow-tracker.ko.md) · [운영 방식별 판정](#edition-results) · [갱신 방법](#updates)

**2026-12-15 UXDD 검토안**　[본인 계좌가 먼저 보이는 홈](#personal-home-review)은 다음 설계 목표다.[기본 동선 대조](#uxdd-flow)에서 첫 사용과 반복 사용을 구분했다. [사람별 계좌 합산·섹터 비교](web-feature-spec.md#f14)와 [종목 모아보기](web-feature-spec.md#f27)는 합성 시안 단계다. [계좌 읽기](#web-04-01)의 기존 통과 범위에는 다인 권한·합산 검증이 포함되지 않는다. [기업별 누적 기록](#web-05-06)의 제품 구현과 인수도 별도다. 아래 집계는 유지한다.

**2026-12-14 기준**　총 90개 중 테스트 통과 19개, 개발 중 2개, 계획 67개, 보류 2개다. 웹 화면·Windows 네이티브·Sites·실사용의 근거를 구분한다.

**웹 1**　빈 Windows 프로필에서 [첫 판](#web-07-04)·[수동 계좌](#web-07-05)·[원문과 가설](#web-07-06) 및 관심·검색을 합성 자료로 검증했다. [실제 사용자 시범](product-plan.md#check-1)은 별도로 기록한다.

**분석 기능의 순서**　[자료 감사](#web-02-12)와 [호출 범위](#web-02-13)를 일반 상담에 먼저 연결한다. 이어서 가설 재조회 → [반례 확인](#web-02-06) → [독립 검증](#web-03-05)으로 진행한다. [위험 신호](#web-03-08)는 추가 추론 없이 동작한다. [사후 평가](#web-03-10)와 [비용 비교](#web-06-08)는 별도 기록하고 [토의 실험](#web-03-09)은 일상 경로와 웹 인수에서 제외한다.

**지식 기능의 순서**　[사용한 지식과 제외](#web-02-14) → [상담에서 발견한 후보](#web-02-15) → [쟁점 추적](#web-03-11)·[대상별 기록](#web-05-06) → [원문 인용](#web-05-03) → [직접 조사](#web-05-15) → [승인](#web-05-04)·[발견](#web-05-09) → [다른 기업에 적용](#web-05-13). [멘토 비교](#web-05-08)는 발언이 있을 때의 별도 경로다. [지식 인수 사례 Q21~30](web-analysis-responses.md#knowledge-tests)

<a id="personalization-track"></a>

**개인화 개발 순서**　[시황을 먼저 읽기](#web-01-06) → [업무별 기본 분석](#web-02-16) → [직접 작성과 시험](#web-05-15) → [판본 지정·복귀](#web-05-16) → [기본 제품 인수](#web-07-20). 이후 선택적으로 [방법 묶음](#web-07-18)과 [공식 연결과 개인 확장](#web-07-19)을 시험한다. 기존 [연결 격리](#web-07-11)는 모두 꺼진 경우와 모의 장애부터 확인한다. [설계](personalization.md) · [Q31~50](web-analysis-responses.md#personalization-tests)

**선행 조건 해석**　공통 인용·발견·재사용은 직접 조사로 먼저 완료할 수 있다. 혼합·멘토 사례는 [발언 분류](#web-05-07)와 [의견 비교](#web-05-08)에서 해당 작업의 교차 시험으로 기록한다. 미실시인 선택 경로를 공통 시험의 합격으로 처리하지 않는다.

**범위 관리**　웹 1~2의 실제 사용을 확인할 때까지 다섯 메뉴와 기본 동선을 유지한다. 데이터 결손·승인 마찰·개인 정보 노출 같은 문제는 담당 행과 검증 사례에 반영한다. 증권사별 지원, 개인 프로그램 실행기·상시 수신 API는 현재 범위에 넣지 않는다. [잔고 수동 반입](web-implementation-plan.md#personal-import), [시장·기사 자동 갱신](web-implementation-plan.md#observation-refresh), 공식 키와 [모의 방송](personalization.md#connectors)은 따로 판정한다. 시세 공급과 뉴스 저장 권한을 합성 시험으로 인정하지 않는다.

<a id="mono-tracker"></a>

## 제품 모노레포 전환 · C안

2026-12-21 방향 확정. [전환 계획과 통과 조건](web-implementation-plan.md#product-monorepo) · [소유 경계](architecture.md#repository-ownership). 아래 7단계는 기존 WEB 90개 집계에서 제외한다. 이전의 웹 1 시험은 비교 기준으로만 쓴다.

| 작업 | 선행 | 상태 | 다음에 확인할 결과 | 검증 근거 |
|---|---|---|---|---|
| MONO-M0 범위 확정 | — | 로컬 통과 | 파일별 이전·잔류·분리·보류, 공개 검토와 복구 지점 | 파일별 대조 검증, 1,173 고유 항목 및 M1 허용 34개 blob 확인. 원격 main `b4d643f`, 제품 경계 `56bb4b8`, Analyst `9f8fbf0` 고정 |
| MONO-M1 웹과 클라이언트 | M0 | 로컬 통과 | Windows 단독 빌드, 합성 첫 사용과 권한 차단 | 제품 `f17450a99712fb19990501308fb44937b5ce5c48`, 34개 blob 일치. 새 Windows 단일 checkout Node 22.21.1/Python 3.11.9, npm check 0오류·0경고, 23 단위·5 API 시험, build와 격리 Edge 9+6 시나리오 통과. Analyst 소비자 원본 `9f8fbf0` 보존 |
| MONO-M2 개발 기준 | M1 | 로컬 통과 | 공개 문서·추적표 인계, 하네스·CI 시험 선택과 배포 분리 | `05dfb3401a4792c8f408b2842d09cb5dd06de2e1`: 90 WEB+7 MONO 상태·선행·목표 동일, 하네스 6건·계약 30건·웹 23건·Edge 9+6 통과. 공통 계약은 양쪽 시험 선택, 기존 Core CI와 Synology 릴리스 유지. Linux 네이티브 1,006 통과·24 선택/OS 건너뜀·Compose 2 재시험 통과, Actions 미실행 |
| MONO-M3 Desktop | M2 | 로컬 통과 | 사설 스크립트 없이 네이티브 기동·재기동, 공통 화면 검증 | `fc3efdf7c5546927d9ab0915dddceb99e90f2335`: 공통 Svelte 화면과 별도 Tauri IPC, Rust 1·Desktop 2·웹 23·API 5·Edge 9+6 통과, 숨겨진 WebView2에서 빈 프로필·승인·원문과 가설 두 판·종료 및 재기동·읽기 전용 403 확인. 기존 Analyst 전문 실행기 선택 연동은 별도 유지, 설치판 및 Actions 미검증 |
| MONO-M4 UXDD | M3 | 로컬 통과 | 세 시안 대조, 독립 미리보기와 제품 산출물 격리 | `95408c30` + `0f74b928`: 56개 원본 합성 blob, 3판 차이 기록, 타입 0오류·0경고와 두 preview 진입점·4폭·빈 화면·고정판·외부 요청 0. 제품 재빌드 6/6 해시 동일, Python wheel 200개·클라이언트 소스 archive 319개에 시안 없음. 원본 세 시안 보존, 사용자 인수 별도 |
| MONO-M5 외부 연구 도구 | M4 | 로컬 통과 | 버전 계약의 합성 왕복, 잘못된 입력 거부와 독립 실행 | 제품 `d537b4cf591d154e133e85d9a5e92f4a8047d5e6` / Analyst 독립 검증 `9a42658859dbae35f0f9f26c7f1885032920c1ba`: v1 schema·가설 fixture 4개 정규 JSON 일치, 독립 합성 3판 생성·승인·원판 및 정정 조회, 잘못된 버전/날짜 양쪽 거부, 기존 왕복 및 선택 교차 3건·Analyst 14건 통과. 원본 Analyst `9f8fbf0` 유지, 외부 게시 미실시 |
| MONO-M6 정리와 복구 | M5 | 로컬 통과 | 기능 대조·복구 리허설과 보존 목록 | [회귀·복구 기록](monorepo-verification.md) · `99632806987df18eef3078fa68544993aa926d95`: 신규 단일 checkout Linux 1,008 통과·25 건너뜀, Windows 38 API/계약·6 하네스·웹 23·Desktop 2·Rust 1 및 Edge 9+6·WebView2 3·UXDD 독립 통과. 이전 M1/M3 재현 및 정지 합성 프로필 복구 읽기 일치, 원본 보존. 삭제·외부 게시·병합·사용자 인수·운영 배포 미실시 |

이 제품 추적표는 M2 인계 이후 진행 기록의 기준이다. 각 행에 실제 진행 상태, 검증한 제품 커밋, 시험과 결과, 남은 차단 사유를 적는다. 이전 WEB 90개 상태와 공개 가능한 인수 근거를 승계했다. 로컬 시험 통과만으로 병합·배포·사용자 인수를 완료 처리하지 않는다.

<a id="gates"></a>

## 단계별 인수 기록

단계 번호는 개발 순서다. WEB 번호의 앞 두 자리는 소속 기능을 뜻한다. 같은 메뉴도 여러 단계에 걸쳐 확장한다. 각 단계의 인수 판정은 아래 행에만 기록한다. **미실시**는 시험 결과가 없다는 뜻이다.

| 단계와 작업 목록 | 사용자 확인 기준 | 브라우저 시험 | 사용자 인수 | 근거·날짜 |
|---|---|---|---|---|
| [0 · 웹 기반](#stage-0) | [예시·실제·인증 및 빈 프로필](product-plan.md#check-0) | Windows 합성 동선 부분 통과 | 미실시 | [M1~M3](#windows-web-m1-m3) · 2026-12-13 |
| [1 · 오늘과 포트폴리오](#stage-1) | [첫 판·계좌와 직접 입력](product-plan.md#check-1) | Windows 합성 통과 · 첫 판과 원문, 수동 계좌와 승인 복구, 가설 두 판, 관심·검색 | 미실시 · 3~5일 시범 별도 | [웹 1 검증](#windows-web-stage-1) · 2026-12-14 |
| [2 · AI 대화](#stage-2) | [상담·계좌 격리·사용 내역과 제외](product-plan.md#check-2) · [장세·종목·자료 감사와 호출 수](web-analysis-responses.md#acceptance) | 미실시 | 미실시 | — |
| [3 · 리서치](#stage-3) | [판본·조건 복원, 독립 검증과 쟁점 추적](product-plan.md#check-3) | 미실시 | 미실시 | — |
| [4 · 지식](#stage-4) | [직접 조사·원칙·방법 재사용과 선택한 멘토 비교](product-plan.md#check-4) | 미실시 | 미실시 | — |
| [5 · 사용 이력 기반 개선](#stage-5) | [세 가지 복기 결과·기여와 오탐·실사용 비용](product-plan.md#check-5) | 미실시 | 미실시 | — |

<a id="edition-results"></a>

### 운영 방식별 판정

[제품 인수 기준](product-plan.md#edition-gates) · [기술 결정과 자산 처리](architecture.md#edition-decision) · [구현 순서](web-implementation-plan.md#runtime-plan)

| 대상 | 확인할 경계 | 환경 시험 | 사용자 인수 | 근거·날짜 |
|---|---|---|---|---|
| [멘토·플러그인 0건](#web-07-20) | [기본 동선과 직접 연구](personalization.md#acceptance) · Q31~34·39~41 | 미실시 | 미실시 | — |
| [분석법 파일](#web-07-18) | 검토 질문·선택 계산·외부 파일 · Q36·42 | 미실시 | 미실시 | — |
| [공식 연결 모의 시험](#web-07-19) | 발언 분류 연결 후 방송 원문·권한 해제 · Q37~38 | 미실시 | 미실시 | — |
| [개인 확장 · 잔고](#web-07-19) | [개발 자료·버전 호환·계좌 승인](web-implementation-plan.md#personal-import) · Q43~44 | 미실시 | 미실시 | — |
| [공식 연결 · 본인 키](#web-07-19) | [키 없는 시작과 모의 키 수명](web-implementation-plan.md#plugin-plan) · Q45 | 미실시 | 미실시 | — |
| [개인 확장 · 오늘](#web-07-19) | [지정 파일 자동 갱신·장애 복구](web-implementation-plan.md#observation-refresh) · Q46~47 | 미실시 | 미실시 | — |
| [시장 자료 해석](#web-02-09) | [출처·표본·ETF 실액과 추정](web-implementation-plan.md#today-inputs) · Q48~49 | 미실시 | 미실시 | — |
| [개인 확장 · 기사](#web-07-19) | [열람·보관·정정·전송 제한](web-feature-spec.md#f19) · Q50 | 미실시 | 미실시 | — |
| [Desktop 단독](#web-07-12) | 웹 0~4 핵심 동선과 Windows 오프라인 실행·저장·다음 날 복원 | 미실시 | 미실시 | — |
| [백업과 복원](#web-07-09) | 새 PC 프로필 복구·원본 유지·세션 무효 | 미실시 | 미실시 | — |
| [PC 선택 자료 이전](#web-07-10) | 다른 로컬 공간에서 중복·충돌·비공개 자료 제외 검증 | 미실시 | 미실시 | — |
| [Windows 설치판](#web-07-17) | 단독 인수 이후 설치·업데이트·복귀 | 미실시 | 미실시 | — |
| [Cloud 독립](#web-07-14) | 소유자 전용 저장·재조회·타인 차단 · 계좌 제외 | 미실시 | 미실시 | — |
| [선택 예약](#web-07-15) | 실제 무인 실행 결과와 근거 재조회 | 미실시 | 미실시 | — |
| [Cloud 복구와 자료 이전](#web-07-16) | DB·첨부 복원과 허용 자료의 일회성 이전을 각각 판정 | 미실시 | 미실시 | — |

<a id="personal-home-review"></a>

### 개인용 홈 검증표 · 2026-12-15 기획

[무엇을 보여 주는가](product-plan.md#today-home) · [표시와 예외](web-feature-spec.md#home-rules) · [만드는 순서](web-implementation-plan.md#personal-home)

**통합 홈 · 합성 시안 검증**　Invest Analyst `design/investkitchen-uxdd`의 `57b3513`에서 별도 시황 메뉴를 제거했다. 오늘 홈 (당시 합성 시안)에서 영역별 확대·닫기, 선택 계좌·뉴스 필터 유지, 자료 출처와 저장 자료만 보기, 개인정보 가리기, 뉴스 보관, 구주소 호환을 확인했다. 헤드리스 Edge에서 320·375·1024·1440px의 홈과 확대 창 가로 넘침 0건, Svelte 진단·빌드 통과. [원자료별 검증](web-implementation-plan.md#today-inputs)에서 실제 공급·지연·권한은 미판정이다. ETF 설정·환매 및 60거래일 가격 이력은 시안에서도 미제공이다.

**이전 합성 시안 확인 · 2026-12-15**　Invest Analyst `design/investkitchen-uxdd`의 `f861543`에서 오늘 홈 (당시 합성 시안)을 본인 전체 계좌로 열었다. Windows 헤드리스 Edge로 3개 계좌의 합산·전환, 한빛전력 13주 분해와 취소·17주 갱신, 원문별 읽음, 조회 전용 계좌 상담과 시황 상담의 범위, 가리기 후 새로고침, 가격 누락·일부 계좌 미수신·빈 상태를 확인했다. 1440·1024·375px에서 66개 주소의 가로 넘침은 없었다. 재현 절차는 같은 커밋의 `apps/uxdd/reviews/day-flow.md`에 있다.

**제품 인수는 미판정**　숨김 설정을 제외한 예시 기록은 새로고침하면 초기화된다. 실제 수신·권한 회수·지연 응답·재실행 복원·후속 정정·사용자 평가는 아래 조건으로 검증한다. 제품 작업표의 통과 건수는 그대로 둔다.

| 순서 · 관련 작업 | 통과 기준 | 확인할 근거 |
|---|---|---|
| 1 · [계좌 범위](#web-04-01) | 첫 진입에서 추가 클릭 없이 본인 계좌만 보인다. 다른 명의·동명 계좌·권한 회수·지연 응답·숨김 후 재접속을 대조한다. | 합성 계좌 조합과 화면에 포함된 범위. 숨김 시 보유 표시·개인화 순서·기록 노출 0건 |
| 2 · [갱신](#web-04-02)·[재조회](#web-04-03) | 가격이 없어도 한빛전력 13주를 8주와 5주로 펼친다. 연습 계좌만 8→12주 승인 시 전체 17주, 위탁 5주 유지. 취소 시 13주 유지. | 승인 전후 계좌 버전, 선택하지 않은 행, 새 세션 재조회. 자동 체결 생성 0건 |
| 3 · [시황](#web-01-06)·[누적 지식](#web-05-06)·[조건](#web-04-06) | 예정액 120억→90억 정정과 재인용 두 건을 한 사건으로 읽는다. 읽은 뒤 재방문 시 중복 0건, 후속 정정은 다시 노출. 실제 납품액 조건은 미확인이다. | 원문 개정·연결한 가설 판·관찰 기준·읽음 상태. 사용자 확인 없는 가설 변경 0건 |
| 4 · [운영 전략](#web-04-05)·[성과 대조](#web-04-08) | 초기 자료로 독립 재현한다. 총 1,000만 원·현금 20%·반도체 47%·전력기기 13%. 연습 계좌 32%와 마감 재검토 기준 25%를 비교한다. 장중에는 판정 유보. | 가격·환산·현금·입출금을 하나씩 누락한 결과. 잔고 차액을 손익으로 표시한 건수 0건 |
| 5 · [대화](#web-02-01)·[계좌 브리핑](#web-04-04)·[다음 날](#web-01-04) | 시황·뉴스 상담의 계좌 정보 0건. **이 계좌로 상담**은 선택한 한 계좌만 포함. 다음 날 확정 종가 유무에 따라 충족·미충족·미확인을 구별한다. | 범위 변경 전후 참조와 호출 횟수. 홈 진입·갱신 모델 호출 0회 |
| 사용성 · 위 항목 통합 | 평온한 날, 보유 기업 정정이 있는 날, 일부 계좌가 오래된 날을 비교한다. 사용자가 첫 화면에서 시장 방향·내 주요 보유·잔고 시점·확인할 이유를 찾고 원문이나 갱신으로 이동한다. | PC와 좁은 화면별 첫 행동, 불필요한 이동·재입력, 놓친 변화와 오해를 기록한다. 실제 개인 정보 없이 결과만 남긴다. |

<a id="uxdd-flow"></a>

## 와이어프레임 기본 동선 대조 · 2026-12-15

**기존 시안 · Invest Analyst `design/investkitchen-uxdd`**　`5f93cc8`의 빈 상태와 장전판 검증 이후 `4e3dc33`에서 오늘 홈 (당시 합성 시안)과 시황을 분리했었다. 현재 구주소도 홈을 연다. 빈 상태 (당시 합성 시안)와 기존 장전판 (당시 합성 시안)을 각각 열 수 있다. 아래는 시안 검토 기록이며 [제품 인수 결과](#gates)와 작업 집계를 변경하지 않는다.

| 동선 | 같은 탭에서 확인한 결과 |
|---|---|
| 처음 사용 | 첫 시장판 검토·취소·가져오기, 수동 계좌 만들기, 관심 추가와 원문 직접 등록 |
| [오늘 홈](product-plan.md#ia-today)과 [자료 보관함](web-feature-spec.md#f19) | 합성 UXDD에서 뉴스 → 기존 산업 메모·연구 대조 → 보관 취소 또는 참고자료 연결 → 지식·연구 양방향 재조회, 원래 가설 유지, 명의별 자산 숨김과 계좌 제외 상담을 확인했다. 제품 원천별 권리·식별·접근 권한·영속 저장은 별도 검증한다. |
| [시황](web-feature-spec.md#f02)과 [선택 브리핑](web-feature-spec.md#f01) | 합성 UXDD에서 시점 전환 없는 지수·수급·시장 폭, 뉴스와 업종·종목, 미국과 국내 비교, ETF 순유입, 요청한 시점의 보관·취소·대화 고정을 검토한다. 실제 공급원·갱신·지연 표시·재실행 복원은 미검증이며 기존 웹 1 통과 범위에 포함하지 않는다. |
| 시황과 상담 | 장중에 장전 대화를 다시 열어 정정 전후 비교, 시장판에서 가설 저장, 계좌 범위를 바꾸면 별도 대화 시작 |
| 리서치와 지식 | 등록한 발췌에서 상담 → 가설 두 판 저장·대조, 멘토 발언과 내 판단 비교, 검토 이유 재조회와 점검 질문의 마감판 적용 |
| 계좌 운영 | 초안 저장과 적용을 분리하고 비중 확대 상담에서 시장 대비 성과 자료 유무, 계좌 비중과 운용 기준을 확인. 개인 관찰 조건은 별도 승인 |
| 다음 날 | 12.16 장전판에서 계좌별 충족·미충족·미확인과 당시 상담을 재조회. 가설을 v2로 바꾼 뒤에도 조건에서 당시 v1을 연다. |

**검증 범위**　재현 방법은 같은 커밋의 `apps/uxdd/reviews/day-flow.md`에 있다. 날짜는 합성 전환, 답변은 정해진 예시, 추가 조사는 미전송 요청안, 개인 분석법은 점검 질문 재사용까지다. 새로고침하면 초기화한다. 실제 재시작 후 복원, 권한 검증, 모델 추론, [실사용 시범](product-plan.md#check-1)은 별도다.

<details>
<summary>이전 시안 d515168에서 확인한 누락</summary>

| 확인할 일 | 당시 해볼 수 있던 동작 | 당시 시안에서 빠진 동작과 제약 |
|---|---|---|
| [처음 사용](product-plan.md#check-1) | 준비된 시장판·계좌·원문·가설 열기 | 빈 상태에서 첫 시장판 가져오기, 첫 계좌 등록, 직접 입력한 원문으로 가설 두 판 만들기. 이 세 경로는 [제품 웹 1 합성 시험](#windows-web-stage-1)에서 통과했다. |
| [장전부터 장중까지](#web-02-08) | 장전 2위 한빛전력 상담 → 원판 복귀 → 장중 1위와 정정 공시 확인 | 최근 대화의 고정 예시는 장중판을 연다. 장전 질문을 그 판 그대로 다시 열고 후속 질문하기 |
| [상담과 판단 점검](#web-02-04) | 정해진 질문과 답변, 연습 계좌 배지, 반대 근거 예시, 계좌에서 시장 대비 성과 보기 | 직접 질문하기, 계좌별 대화 분리, 비중 확대 질문에 기존 한도·시장 대비 성과를 함께 제시하기 |
| [지식에서 리서치로](#web-03-03) | 새 연구 질문에 지정 공시 연결, 기존 가설 v2와 v3 대조·보관, 정해진 자료를 보관함에서 재확인 | 방금 등록한 원문을 선택해 내 질문의 근거로 쓰고 상담에서 같은 가설을 저장하기. 새로고침하면 시안의 변경이 사라진다. |
| [포트폴리오](#web-04-05) | 사람별 비교, 섹터 필터, 직접·대화 예시 갱신과 선택 승인, 계좌별 전략 조회. 연습 계좌 갱신 시 전력기기 32.0% → 41.4% | 전략 초안을 저장하고 다른 대화에서 이어 쓰기, 적용 중인 계획과 대조 후 별도 승인하기 |
| [마감과 다음 날](#web-04-06) | 시황·기업 전제·체결을 나눠 복기하고 고정된 시장·기업 조건 열기 | 가설과 별개로 계좌 조건을 승인하고 다음 날 **오늘**에서 같은 조건·출처·상담을 다시 열기. 다른 계좌에서는 숨기고 확정값이 없으면 미확인으로 표시하기 |

**추가 확인**　쟁점 추적은 가능하나 추가 조사는 절차 설명까지만 열린다. 업무별 분석법을 바꿔도 마감판에 적용 내역이 없고 다른 영역을 거쳐 돌아오면 제품 기본으로 초기화된다. [조사](web-feature-spec.md#f13)와 [분석법 재사용](web-feature-spec.md#f33)은 별도로 검토한다.

</details>

## 작업표 읽는 법

- **작업**의 제목을 누르면 구현 계획이 열린다. **명세**의 F번호는 PRD의 해당 사용자 행동이다. **기존 근거**의 T번호는 관련 작업을 가리키며 신규 기능은 별도 구현해야 한다.
- **주관**에서 화면은 공통 화면·Tauri, 서버는 로컬 API와 런타임, 공동은 양쪽 계약과 연동 시험을 뜻한다. [C안](#mono-tracker)에 따라 제품 코드는 InvestKitchen에 모은다. 이전 기록의 저장소와 커밋은 보존하고, 외부 도구까지 변경하면 동일 작업 ID와 검증한 양쪽 커밋을 남긴다.
- **선행**은 직접 의존하는 작업이다. 링크에서 `WEB-`을 생략했다. 같은 단계에서 독립적인 항목은 별도로 검증할 수 있다. **상태**와 **검증·근거**는 해당 행에 명시한 실행 환경 기준이다.
- 번호 범위는 00 공통, 01 오늘, 02 AI 대화, 03 리서치, 04 포트폴리오, 05 지식, 06 검색·설정, 07 공통 계약과 실행 환경이다. 웹 0~5는 화면 순서이며 07 작업은 각 선행 조건부터 따른다. 양방향 동기화·하이브리드 상시 운영은 범위에서 제외했다.

<a id="stage-0"></a>

## 웹 0 · 웹 기반

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-00-01"></a>WEB-00-01 [다섯 메뉴와 화면 복귀](web-implementation-plan.md#shell) | 화면 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F10](web-feature-spec.md#f10) [F14](web-feature-spec.md#f14) [F18](web-feature-spec.md#f18) [F21](web-feature-spec.md#f21) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) | — | 새로고침·뒤로 가기 후 선택 탭 복원, 시점 전환은 오늘에만 노출 | 테스트 통과 | Windows Edge 헤드리스 · 메뉴·시점·새로고침·뒤로 가기 · [M1~M3](#windows-web-m1-m3) |
| <a id="web-07-01"></a>WEB-07-01 [공통 화면·계약과 실행 환경 분리](web-implementation-plan.md#shared-build) | 공동 | [F01](web-feature-spec.md#f01) [F11](web-feature-spec.md#f11) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | — | 화면에서 Tauri·서버 직접 참조 0건, 같은 합성 판을 두 전송기로 읽고 형식 오류 거절 | 개발 중 | 부분 통과 · TS 계약과 클라이언트 공유, 웹·Desktop 빌드 및 단위 시험. 공통 화면과 동일 저장판 양쪽 전송 시험 남음 · [M1~M3](#windows-web-m1-m3) |
| <a id="web-00-02"></a>WEB-00-02 [브라우저 전송과 예시 분리](web-implementation-plan.md#session) | 공동 | [F01](web-feature-spec.md#f01) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) | [07-01](#web-07-01) | 같은 출처에서 서비스 상태 조회, 예시 요청은 제품 쓰기 0건 | 테스트 통과 | Windows Edge 헤드리스 · 제품 동일 출처, 예시의 제품 API 요청 0건 · [M1~M3](#windows-web-m1-m3) |
| <a id="web-07-02"></a>WEB-07-02 [원격 인증과 로컬 API 분리](web-implementation-plan.md#local-runtime) | 서버 | [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [07-01](#web-07-01) | MCP·원격 JWT 설정 없는 로컬 시작, 401·403·Origin·CSRF 및 기존 원격 인증 회귀 확인 | 개발 중 | Windows 웹 1 선행 통과 · 로컬 전용 의존성에서 시작, Origin·CSRF·권한과 T31 OAuth·JWT 회귀 재통과. Linux MCP·로컬 서비스 전체 회귀 미실시 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-00-03"></a>WEB-00-03 [로그인·갱신·로그아웃](web-implementation-plan.md#session) | 공동 | [F14](web-feature-spec.md#f14) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) | [00-02](#web-00-02) | 만료와 권한 부족 구별, 로그아웃 후 이전 데이터 미노출 | 테스트 통과 | Windows API·Edge · 세션 갱신·만료·다른 범위·뒤로 가기 및 다른 탭 로그아웃 · [M1~M3](#windows-web-m1-m3) |
| <a id="web-00-04"></a>WEB-00-04 [화면 이동과 대화 배지](web-implementation-plan.md#scope) | 화면 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F07](web-feature-spec.md#f07) [F08](web-feature-spec.md#f08) [F09](web-feature-spec.md#f09) [F11](web-feature-spec.md#f11) [F17](web-feature-spec.md#f17) [F18](web-feature-spec.md#f18) | [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [00-01](#web-00-01) [00-02](#web-00-02) | 예시에서 종목·가설·계좌로 진입, 해제하면 관련 초안 제거 | 테스트 통과 | Windows Edge · 판·종목, 가설 판본, 계좌, 원문 구간을 대화에 표시하고 해제 즉시 초안 제거 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-06-01"></a>WEB-06-01 [서비스·권한 상태와 복귀](web-implementation-plan.md#session) | 화면 | [F22](web-feature-spec.md#f22) | [T22](investment-workflow-tracker.ko.md#t22) [T29](investment-workflow-tracker.ko.md#t29) | [00-01](#web-00-01) [00-03](#web-00-03) | 연결 끊김과 로그인 만료 분리, 재연결 후 원래 화면 복귀 | 테스트 통과 | Windows Edge · 로컬 상태 표시, 서버 단절·재시작 후 동일 화면 재조회 · [M1~M3](#windows-web-m1-m3) |
| <a id="web-06-02"></a>WEB-06-02 [개발자 기능 지도와 연동 범위](web-implementation-plan.md#map) | 화면 | [F23](web-feature-spec.md#f23) [F24](web-feature-spec.md#f24) | [T01](investment-workflow-tracker.ko.md#t01) [T02](investment-workflow-tracker.ko.md#t02) [T04](investment-workflow-tracker.ko.md#t04) [T05](investment-workflow-tracker.ko.md#t05) [T12](investment-workflow-tracker.ko.md#t12) [T13](investment-workflow-tracker.ko.md#t13) [T14](investment-workflow-tracker.ko.md#t14) [T15](investment-workflow-tracker.ko.md#t15) [T16](investment-workflow-tracker.ko.md#t16) [T23](investment-workflow-tracker.ko.md#t23) [T28](investment-workflow-tracker.ko.md#t28) | [00-01](#web-00-01) | 35개 작업의 근거·판정일 확인, 미채택 연동은 실행 불가 | 계획 | 미실시 |
| <a id="web-07-03"></a>WEB-07-03 [빈 PC 프로필 시작](web-implementation-plan.md#local-runtime) | 공동 | [F01](web-feature-spec.md#f01) [F11](web-feature-spec.md#f11) [F14](web-feature-spec.md#f14) [F22](web-feature-spec.md#f22) | [T24](investment-workflow-tracker.ko.md#t24) [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [07-02](#web-07-02) [00-03](#web-00-03) [06-01](#web-06-01) | 빈 저장소에서 로그인·다시 열기, 기존 자료 덮어쓰기와 필수 외부 호출 0건 | 테스트 통과 | Windows 네이티브 · 빈 임시 프로필 초기화·중복 실행 차단, 세 저장 동선과 재시작, 필수 외부 호출 0건 · [웹 1 검증](#windows-web-stage-1) |

<a id="stage-1"></a>

## 웹 1 · 오늘과 포트폴리오

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-01-01"></a>WEB-01-01 [거래일·시점별 발행판 조회](web-implementation-plan.md#edition) | 서버 | [F01](web-feature-spec.md#f01) [F02](web-feature-spec.md#f02) [F22](web-feature-spec.md#f22) | [T03](investment-workflow-tracker.ko.md#t03) [T07](investment-workflow-tracker.ko.md#t07) [T29](investment-workflow-tracker.ko.md#t29) | [00-03](#web-00-03) | 같은 조건에서 최신 개정 선택, 미발행과 조회 실패 분리 | 테스트 통과 | Windows API · 장전 최신 개정, 장중 및 이전 날짜, 미발행·일시 불가 구분 · [M1~M3](#windows-web-m1-m3) · [웹 1 회귀 재통과](#windows-web-stage-1) |
| <a id="web-01-02"></a>WEB-01-02 [오늘 요약·후보·출처](web-implementation-plan.md#edition) | 화면 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F25](web-feature-spec.md#f25) | [T03](investment-workflow-tracker.ko.md#t03) [T29](investment-workflow-tracker.ko.md#t29) | [01-01](#web-01-01) [00-04](#web-00-04) | 판 ID 입력 없이 열고 장세 질문·종목 상담에 같은 판과 대상 전달 | 테스트 통과 | Windows Edge 헤드리스 · 저장판에서 후보 근거와 출처, 동일 판·대상으로 상담 이동 · [M1~M3](#windows-web-m1-m3) · [웹 1 회귀 재통과](#windows-web-stage-1) |
| <a id="web-01-03"></a>WEB-01-03 [장전·장중 변화와 수신 시각](web-implementation-plan.md#edition) | 공동 | [F02](web-feature-spec.md#f02) [F22](web-feature-spec.md#f22) | [T06](investment-workflow-tracker.ko.md#t06) [T07](investment-workflow-tracker.ko.md#t07) [T22](investment-workflow-tracker.ko.md#t22) | [01-02](#web-01-02) [06-01](#web-06-01) | B의 순위 변화 설명, A의 누락 지표와 지연 안내 | 테스트 통과 | Windows Edge 합성 · 장전 3판 이후에도 지정된 2판의 근거 유지, B 2→1위와 A의 공지 시각, 기준판 404 후 장중판 유지, 날짜 변경·로그아웃 뒤 늦은 응답 차단 · Analyst `1965ff0` · [재현](local-web-windows.ko.md) · [웹 1 회귀 재통과](#windows-web-stage-1) |
| <a id="web-01-06"></a>WEB-01-06 [시황·전망 먼저, 관련 재료 펼치기](web-implementation-plan.md#market-first) | 공동 | [F01](web-feature-spec.md#f01) [F02](web-feature-spec.md#f02) | [T03](investment-workflow-tracker.ko.md#t03) [T29](investment-workflow-tracker.ko.md#t29) | [01-02](#web-01-02) [01-03](#web-01-03) | Q31 · 종목 0건에서도 시황 완결, 순위·원판 복귀, 없는 마감판 생성 0건 | 테스트 통과 | Windows 합성 Q31 · 후보 0·2건의 시황·테마·출처, 근거가 있는 확인 조건, 상담 후 고정판·목록·순번·출처 복귀, 재열람 추론 요청 0건 · Analyst `46480ad` · [시험](../protocol/v1/tests/local_web_headless.mjs) · [웹 1 회귀 재통과](#windows-web-stage-1) |
| <a id="web-03-01"></a>WEB-03-01 [관심 종목·테마 관리](web-implementation-plan.md#interest) | 공동 | [F10](web-feature-spec.md#f10) | [T29](investment-workflow-tracker.ko.md#t29) | [01-02](#web-01-02) | 재로그인 후 목록 유지, 중복 추가와 타 사용자 접근 방지 | 테스트 통과 | Windows API·Edge · 종목과 단독 테마 등록·해제, 재로그인 유지, 중복과 타 사용자 접근 차단 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-06-03"></a>WEB-06-03 [종목·테마 통합 검색](web-implementation-plan.md#interest) | 공동 | [F21](web-feature-spec.md#f21) | [T29](investment-workflow-tracker.ko.md#t29) | [03-01](#web-03-01) | 동명 종목을 시장별 구별, 상세 이동 후 검색어 유지 | 테스트 통과 | Windows API·Edge · 동명 종목 시장별 분리, 유형·시장·시점 필터, 상세 이동 뒤 검색어 유지 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-04-01"></a>WEB-04-01 [계좌 선택과 잔고 읽기](web-implementation-plan.md#portfolio) | 화면 | [F14](web-feature-spec.md#f14) [F15](web-feature-spec.md#f15) | [T24](investment-workflow-tracker.ko.md#t24) | [00-03](#web-00-03) [00-04](#web-00-04) | 대상 일치, 계좌 미등록·읽기 전용·지연 응답 구분 | 테스트 통과 | Windows API·Edge · 허용 계좌와 잔고 일치, 다른 범위 차단, 미등록·읽기 전용·조회 대기 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-00-05"></a>WEB-00-05 [공통 검토 카드와 결과 복구](web-implementation-plan.md#approval) | 공동 | [F07](web-feature-spec.md#f07) [F08](web-feature-spec.md#f08) [F11](web-feature-spec.md#f11) [F15](web-feature-spec.md#f15) [F16](web-feature-spec.md#f16) [F17](web-feature-spec.md#f17) [F20](web-feature-spec.md#f20) | [T24](investment-workflow-tracker.ko.md#t24) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [00-03](#web-00-03) [00-04](#web-00-04) | 취소·만료·응답 유실 재현, 승인 전과 불확실 상태에서 완료 표시 0건 | 테스트 통과 | 웹 1 Windows API·Edge · 취소·만료·응답 유실 및 재조회 복구, 승인 결과 확인 전 완료 표시 0건 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-04-02"></a>WEB-04-02 [수동 입력과 변경 행 선택](web-implementation-plan.md#portfolio) | 화면 | [F15](web-feature-spec.md#f15) | [T24](investment-workflow-tracker.ko.md#t24) | [04-01](#web-04-01) [00-05](#web-00-05) | 두 행 중 하나만 선택, 변경 전후와 보류 행 일치 | 테스트 통과 | Windows API·Edge · 선택값 전후와 보류 행을 대조하고 보류 잔고 유지 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-04-03"></a>WEB-04-03 [승인·적용·새 세션 대조](web-implementation-plan.md#portfolio) | 공동 | [F15](web-feature-spec.md#f15) | [T23](investment-workflow-tracker.ko.md#t23) [T24](investment-workflow-tracker.ko.md#t24) | [04-02](#web-04-02) | 선택분만 1회 반영, 충돌·응답 유실 때 중복 0건, 시범 시간 기록 | 테스트 통과 | Windows API·Edge · 선택분 1회 적용, 개정 충돌·응답 유실·재로그인 후 저장판 대조. 실제 시범 시간 미측정 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-07-04"></a>WEB-07-04 [첫 시장판 가져오기](web-implementation-plan.md#first-use) | 공동 | [F01](web-feature-spec.md#f01) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) | [07-03](#web-07-03) [01-02](#web-01-02) [00-05](#web-00-05) | 파일 한 건 검토·수락·재조회, 위조·다른 범위·개정 충돌 거절 및 재입력 중복 0건 | 테스트 통과 | Windows API·Edge · Ed25519 서명 파일 검토·수락·최신판 및 원문 조회, 위조·범위·부모 개정 충돌 거절, 중복 판 0건 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-07-05"></a>WEB-07-05 [첫 수동 계좌 등록](web-implementation-plan.md#first-use) | 공동 | [F14](web-feature-spec.md#f14) [F15](web-feature-spec.md#f15) | [T24](investment-workflow-tracker.ko.md#t24) | [07-03](#web-07-03) [04-01](#web-04-01) [00-05](#web-00-05) | 권한 있는 신규 계좌의 최초 관측 승인·재조회, 취소·재시작·중복과 초기 잔고 오인 방지 | 테스트 통과 | Windows API·Edge · 빈 계좌에서 선택 관측만 등록, 취소·재시작·재시도, 미선택 행 미기록 · [웹 1 검증](#windows-web-stage-1) |
| <a id="web-07-06"></a>WEB-07-06 [모델 없이 원문과 가설 저장](web-implementation-plan.md#first-use) | 공동 | [F08](web-feature-spec.md#f08) [F11](web-feature-spec.md#f11) [F12](web-feature-spec.md#f12) [F19](web-feature-spec.md#f19) | [T25](investment-workflow-tracker.ko.md#t25) [T31](investment-workflow-tracker.ko.md#t31) | [07-03](#web-07-03) [00-05](#web-00-05) | 시세·모델 없이 원문과 가설 두 판 승인, 재시작 후 원문 좌표와 차이 복원 | 테스트 통과 | Windows API·Edge · 모델 없이 원문과 가설 두 판 승인, 서비스 재시작 뒤 같은 원문·좌표와 주장·조건 차이 복원 · [웹 1 검증](#windows-web-stage-1) |

<a id="stage-2"></a>

## 웹 2 · AI 대화

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-06-04"></a>WEB-06-04 [모델 연결 상태와 로컬 실행기](web-implementation-plan.md#model) | 공동 | [F22](web-feature-spec.md#f22) | [T30](investment-workflow-tracker.ko.md#t30) | [06-01](#web-06-01) | 구독 미연결·만료·사용 가능을 구분, 인증 정보 브라우저 전달 0건 | 계획 | 미실시 |
| <a id="web-02-01"></a>WEB-02-01 [대화 저장·최근 목록·필터](web-implementation-plan.md#chat) | 공동 | [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F07](web-feature-spec.md#f07) [F08](web-feature-spec.md#f08) [F09](web-feature-spec.md#f09) [F25](web-feature-spec.md#f25) | [T29](investment-workflow-tracker.ko.md#t29) [T30](investment-workflow-tracker.ko.md#t30) | [00-03](#web-00-03) [00-04](#web-00-04) | 새 세션에서 유형 필터와 당시 판으로 재개, 타 범위 이력 차단 | 계획 | 미실시 |
| <a id="web-02-02"></a>WEB-02-02 [응답 스트리밍·중단·사용량](web-implementation-plan.md#model) | 공동 | [F05](web-feature-spec.md#f05) [F22](web-feature-spec.md#f22) [F25](web-feature-spec.md#f25) | [T30](investment-workflow-tracker.ko.md#t30) | [02-01](#web-02-01) [06-04](#web-06-04) | 완료·중단·재연결 구별, 중복 추론과 누락 통계 오표시 0건 | 계획 | 미실시 |
| <a id="web-02-08"></a>WEB-02-08 [질문 분류와 대상·시점·기간 복원](web-implementation-plan.md#analysis-route) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F25](web-feature-spec.md#f25) | [T03](investment-workflow-tracker.ko.md#t03) [T07](investment-workflow-tracker.ko.md#t07) [T29](investment-workflow-tracker.ko.md#t29) | [02-01](#web-02-01) [01-02](#web-01-02) | 장·장세·시황 직접 인식, 원판 순번·비교 주어 유지, 모호한 대상만 재확인 | 계획 | 미실시 |
| <a id="web-02-12"></a>WEB-02-12 [분석 전후 원문·수치 감사](web-implementation-plan.md#audit) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F12](web-feature-spec.md#f12) [F25](web-feature-spec.md#f25) | [T17](investment-workflow-tracker.ko.md#t17) [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [02-08](#web-02-08) [02-02](#web-02-02) | Q15 · 정정·중복·시각·단위·범위 대조, 잘못된 값과 의존 결론의 공개·저장 0건 | 계획 | 미실시 |
| <a id="web-02-13"></a>WEB-02-13 [정보 범위와 호출 한도](web-implementation-plan.md#inputs) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F09](web-feature-spec.md#f09) [F22](web-feature-spec.md#f22) [F25](web-feature-spec.md#f25) | [T29](investment-workflow-tracker.ko.md#t29) [T30](investment-workflow-tracker.ko.md#t30) [T33](investment-workflow-tracker.ko.md#t33) | [02-12](#web-02-12) | Q14·16 · 조회 0회, 새 해석 최대 1회, 공개 요청에 의도·계좌·이전 결론 미포함, 재연결 중복 0건 | 계획 | 미실시 |
| <a id="web-02-03"></a>WEB-02-03 [공개 종목 상담과 출처](web-implementation-plan.md#chat) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F10](web-feature-spec.md#f10) | [T03](investment-workflow-tracker.ko.md#t03) [T17](investment-workflow-tracker.ko.md#t17) [T30](investment-workflow-tracker.ko.md#t30) | [02-13](#web-02-13) | 장전 2번을 다시 물어도 각 대화의 원래 후보와 당시 원문 유지 | 계획 | 미실시 |
| <a id="web-02-09"></a>WEB-02-09 [요청 시점 관측과 구간 비교](web-implementation-plan.md#analysis-data) · [홈 원자료](web-implementation-plan.md#today-inputs) | 공동 | [F02](web-feature-spec.md#f02) [F05](web-feature-spec.md#f05) [F25](web-feature-spec.md#f25) | [T03](investment-workflow-tracker.ko.md#t03) [T07](investment-workflow-tracker.ko.md#t07) | [02-08](#web-02-08) [01-03](#web-01-03) | Q39 · 공급원별 허용 용도·지연·표본, 시각 불일치와 누적액 리셋 차단, 2시점 금액과 3시점 속도 구별. Q48~49 · 집계 범위·ETF 실액과 추정 분리 | 계획 | 미실시 |
| <a id="web-02-10"></a>WEB-02-10 [장세·참여 폭·업종 변화 해석](web-implementation-plan.md#analysis-market) | 공동 | [F01](web-feature-spec.md#f01) [F02](web-feature-spec.md#f02) [F05](web-feature-spec.md#f05) [F25](web-feature-spec.md#f25) | [T06](investment-workflow-tracker.ko.md#t06) [T07](investment-workflow-tracker.ko.md#t07) [T09](investment-workflow-tracker.ko.md#t09) | [02-09](#web-02-09) [02-03](#web-02-03) | 같은 지수 상승에도 확산·제한적 상승·표본 부족 구별, 후보를 눌러 상담 | 계획 | 미실시 |
| <a id="web-02-11"></a>WEB-02-11 [종목별 기간·반례·근거 대조](web-implementation-plan.md#analysis-stock) | 공동 | [F05](web-feature-spec.md#f05) [F09](web-feature-spec.md#f09) | [T07](investment-workflow-tracker.ko.md#t07) [T17](investment-workflow-tracker.ko.md#t17) [T31](investment-workflow-tracker.ko.md#t31) | [02-09](#web-02-09) [02-03](#web-02-03) | 같은 급등의 당일·다음 실적·장기 근거와 결손 구분, 미확인 수치·인용 제외 | 계획 | 미실시 |
| <a id="web-02-16"></a>WEB-02-16 [업무별 제품 기본 분석법](web-implementation-plan.md#method-resolution) | 공동 | [F01](web-feature-spec.md#f01) [F33](web-feature-spec.md#f33) | [T17](investment-workflow-tracker.ko.md#t17) [T32](investment-workflow-tracker.ko.md#t32) | [01-06](#web-01-06) [02-10](#web-02-10) [02-11](#web-02-11) | Q31~32·39 · 시황·기업 분석과 제외 이유, 마감 확정·미제공 구분, 재조회 추론 0회·새 해석 최대 1회 | 계획 | 미실시 |
| <a id="web-02-14"></a>WEB-02-14 [답변에 사용한 지식과 대화별 제외](web-implementation-plan.md#knowledge-use) | 공동 | [F05](web-feature-spec.md#f05) [F25](web-feature-spec.md#f25) [F29](web-feature-spec.md#f29) | [T17](investment-workflow-tracker.ko.md#t17) [T30](investment-workflow-tracker.ko.md#t30) [T32](investment-workflow-tracker.ko.md#t32) | [02-13](#web-02-13) [02-11](#web-02-11) [02-10](#web-02-10) | Q21 · 전달과 인용 구분, 제외·복원에 추론 0회, 재인용·요약 우회와 타 대화 영향 0건 | 계획 | 미실시 |
| <a id="web-04-04"></a>WEB-04-04 [선택 계좌 브리핑](web-implementation-plan.md#brief) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F14](web-feature-spec.md#f14) [F25](web-feature-spec.md#f25) | [T09](investment-workflow-tracker.ko.md#t09) [T17](investment-workflow-tracker.ko.md#t17) | [02-03](#web-02-03) [04-01](#web-04-01) | 시장 순위와 계좌별 노출·개인 순위 병기, 시장만 요청하면 개인 자료 조회 0회 | 계획 | 미실시 |
| <a id="web-02-04"></a>WEB-02-04 [브리핑·상담·계좌에 판단 점검 통합](web-implementation-plan.md#brief) | 공동 | [F01](web-feature-spec.md#f01) [F03](web-feature-spec.md#f03) [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F14](web-feature-spec.md#f14) [F17](web-feature-spec.md#f17) | [T27](investment-workflow-tracker.ko.md#t27) | [04-04](#web-04-04) [01-03](#web-01-03) | 별도 진입 없이 근거 변화 표시, 단순 시세·중복 문답 0건, 오래된 신호 미확인 | 계획 | 미실시 |
| <a id="web-04-08"></a>WEB-04-08 [시장 반등과 계좌 위험 대조](web-implementation-plan.md#risk-context) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F14](web-feature-spec.md#f14) | [T09](investment-workflow-tracker.ko.md#t09) [T27](investment-workflow-tracker.ko.md#t27) | [02-04](#web-02-04) | 동일 기간 시장 비교·쏠림·기존 한도 대조, 입금과 수익 구분, 비교 불가 사례 확인 | 계획 | 미실시 |
| <a id="web-02-05"></a>WEB-02-05 [자연어 계좌 변경 제안](web-implementation-plan.md#portfolio) | 공동 | [F07](web-feature-spec.md#f07) [F15](web-feature-spec.md#f15) | [T24](investment-workflow-tracker.ko.md#t24) [T30](investment-workflow-tracker.ko.md#t30) | [02-02](#web-02-02) [04-03](#web-04-03) | 최종량·증감 모호성 해소 후 직접 입력과 동일한 카드·결과 | 계획 | 미실시 |

<a id="stage-3"></a>

## 웹 3 · 리서치

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-03-02"></a>WEB-03-02 [가설 검색·상세·판본 비교](web-implementation-plan.md#thesis) | 화면 | [F10](web-feature-spec.md#f10) [F11](web-feature-spec.md#f11) [F12](web-feature-spec.md#f12) | [T31](investment-workflow-tracker.ko.md#t31) | [03-01](#web-03-01) [00-03](#web-00-03) | 최초·정정·근거 누락 비교와 시점 고정, 다른 계좌 주석 미노출 | 계획 | 미실시 |
| <a id="web-03-03"></a>WEB-03-03 [상담에서 가설 저장](web-implementation-plan.md#thesis) | 공동 | [F05](web-feature-spec.md#f05) [F11](web-feature-spec.md#f11) | [T31](investment-workflow-tracker.ko.md#t31) | [03-02](#web-03-02) [02-03](#web-02-03) [00-05](#web-00-05) | 선택 변경만 새 판 생성, 전제·기한·무효화 기준 보존, 정정 충돌 재검토 | 계획 | 미실시 |
| <a id="web-04-05"></a>WEB-04-05 [전략 초안 저장과 재개](web-implementation-plan.md#strategy) | 공동 | [F16](web-feature-spec.md#f16) | [T26](investment-workflow-tracker.ko.md#t26) | [03-03](#web-03-03) [04-01](#web-04-01) | 새 대화에서 대상 계좌와 기준판 복원, 활성 계획 자동 변경 0건 | 계획 | 미실시 |
| <a id="web-04-06"></a>WEB-04-06 [개인 관찰 승인·복원과 PRE 연결](web-implementation-plan.md#condition) | 공동 | [F03](web-feature-spec.md#f03) [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F17](web-feature-spec.md#f17) | [T19](investment-workflow-tracker.ko.md#t19) [T27](investment-workflow-tracker.ko.md#t27) | [03-03](#web-03-03) [04-01](#web-04-01) [02-04](#web-02-04) | 같은 요청 1건, 계좌와 대기 조건 유지, 만료 시 재검토 | 계획 | 미실시 |
| <a id="web-01-04"></a>WEB-01-04 [마감 가설과 다음 날 조건](web-implementation-plan.md#condition) | 공동 | [F03](web-feature-spec.md#f03) [F04](web-feature-spec.md#f04) | [T08](investment-workflow-tracker.ko.md#t08) [T19](investment-workflow-tracker.ko.md#t19) | [04-06](#web-04-06) [01-03](#web-01-03) | 종가 확정·미확인·기록 없음 구별, 공개 가설과 개인 조건 분리 | 계획 | 미실시 |
| <a id="web-03-04"></a>WEB-03-04 [시점별 차트와 근거 대조](web-implementation-plan.md#chart) | 공동 | [F12](web-feature-spec.md#f12) | [T11](investment-workflow-tracker.ko.md#t11) [T31](investment-workflow-tracker.ko.md#t31) | [03-02](#web-03-02) | 판 기준 이후 봉 제외, 수치 공백과 출처 확인 | 계획 | 미실시 |
| <a id="web-02-06"></a>WEB-02-06 [가설 판본별 반대 근거](web-implementation-plan.md#counter) | 공동 | [F09](web-feature-spec.md#f09) [F11](web-feature-spec.md#f11) [F12](web-feature-spec.md#f12) | [T31](investment-workflow-tracker.ko.md#t31) [T33](investment-workflow-tracker.ko.md#t33) | [03-02](#web-03-02) [02-03](#web-02-03) | 선택 판본의 기존 반례·공백 조회는 추론 0회, 새 판 자동 저장 0건 | 계획 | 미실시 |
| <a id="web-03-05"></a>WEB-03-05 [선택한 전제의 독립 검증](web-implementation-plan.md#counter) | 공동 | [F05](web-feature-spec.md#f05) [F09](web-feature-spec.md#f09) [F12](web-feature-spec.md#f12) [F22](web-feature-spec.md#f22) | [T30](investment-workflow-tracker.ko.md#t30) [T31](investment-workflow-tracker.ko.md#t31) [T33](investment-workflow-tracker.ko.md#t33) | [02-06](#web-02-06) [02-13](#web-02-13) | Q14·16~18 · 별도 입력으로 최대 1회 추가, 네 판정·중단·사용량·원판 유지, 종합 호출 0회 | 계획 | 미실시 |
| <a id="web-03-08"></a>WEB-03-08 [원자료·가설·한도 변경 신호](web-implementation-plan.md#signals) | 공동 | [F01](web-feature-spec.md#f01) [F02](web-feature-spec.md#f02) [F03](web-feature-spec.md#f03) [F06](web-feature-spec.md#f06) [F11](web-feature-spec.md#f11) [F12](web-feature-spec.md#f12) [F17](web-feature-spec.md#f17) | [T19](investment-workflow-tracker.ko.md#t19) [T27](investment-workflow-tracker.ko.md#t27) [T31](investment-workflow-tracker.ko.md#t31) | [03-02](#web-03-02) [01-04](#web-01-04) [04-08](#web-04-08) | Q14·19 · 정정·희석·조건 이탈·실적·한도 표시, 기한과 계좌 격리, 중복·추가 추론 0건 | 계획 | 미실시 |
| <a id="web-03-06"></a>WEB-03-06 [조사 요청 검토·예약·상태 조회](web-implementation-plan.md#dispatch) | 서버 | [F13](web-feature-spec.md#f13) | [T10](investment-workflow-tracker.ko.md#t10) | [03-02](#web-03-02) [00-05](#web-00-05) | 승인 전 작업 0건, 재요청·만료·다른 사용자 조회 검증 | 계획 | 미실시 |
| <a id="web-03-07"></a>WEB-03-07 [조사 실행과 결과 검토](web-implementation-plan.md#dispatch) | 공동 | [F09](web-feature-spec.md#f09) [F13](web-feature-spec.md#f13) | [T10](investment-workflow-tracker.ko.md#t10) [T20](investment-workflow-tracker.ko.md#t20) | [03-06](#web-03-06) [02-06](#web-02-06) [03-03](#web-03-03) | 확인된 결과만 가설에 연결, 실패·미연결 구별, 새 실험은 별도 인계 | 계획 | 미실시 |
| <a id="web-06-05"></a>WEB-06-05 [가설 통합 검색](web-implementation-plan.md#interest) | 공동 | [F21](web-feature-spec.md#f21) | [T31](investment-workflow-tracker.ko.md#t31) | [06-03](#web-06-03) [03-02](#web-03-02) | 필터·판본을 유지해 상세 열기, 범위 밖 개인 주석 미노출 | 계획 | 미실시 |
| <a id="web-02-15"></a>WEB-02-15 [대화에서 발견한 후보와 검토 카드](web-implementation-plan.md#knowledge-candidates) | 공동 | [F05](web-feature-spec.md#f05) [F08](web-feature-spec.md#f08) [F11](web-feature-spec.md#f11) [F29](web-feature-spec.md#f29) | [T25](investment-workflow-tracker.ko.md#t25) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [02-14](#web-02-14) [03-03](#web-03-03) [00-05](#web-00-05) | Q22 · 원문·정정·재인용 구분, 미완료 후보·무승인 저장·추가 추론 0건 | 계획 | 미실시 |
| <a id="web-03-11"></a>WEB-03-11 [미해결 쟁점과 오늘 재확인](web-implementation-plan.md#open-questions) | 공동 | [F03](web-feature-spec.md#f03) [F05](web-feature-spec.md#f05) [F11](web-feature-spec.md#f11) [F12](web-feature-spec.md#f12) [F13](web-feature-spec.md#f13) [F30](web-feature-spec.md#f30) | [T08](investment-workflow-tracker.ko.md#t08) [T19](investment-workflow-tracker.ko.md#t19) [T31](investment-workflow-tracker.ko.md#t31) | [02-15](#web-02-15) [03-08](#web-03-08) [01-04](#web-01-04) | Q25 · 양쪽 전제·기한·근거 보존, 부분 확인·해결·재검토 구분, 자동 가설 변경 0건 | 계획 | 미실시 |
| <a id="web-05-06"></a>WEB-05-06 [기업·산업·테마별 누적 지식](web-implementation-plan.md#subject-knowledge) | 공동 | [F10](web-feature-spec.md#f10) [F11](web-feature-spec.md#f11) [F19](web-feature-spec.md#f19) [F21](web-feature-spec.md#f21) [F27](web-feature-spec.md#f27) [F30](web-feature-spec.md#f30) | [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [03-11](#web-03-11) [06-05](#web-06-05) | Q26 · 동일 대상의 당시 판·가설·쟁점 왕복, 원본 중복 저장과 다른 계좌 노출 0건 | 계획 | 미실시 |

<a id="stage-4"></a>

## 웹 4 · 지식

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-05-01"></a>WEB-05-01 [멘토 이력과 방송 발췌](web-implementation-plan.md#mentor) | 공동 | [F18](web-feature-spec.md#f18) | [T18](investment-workflow-tracker.ko.md#t18) [T32](investment-workflow-tracker.ko.md#t32) | [00-03](#web-00-03) [02-03](#web-02-03) | 원발언·재인용·정정 구분, 허용한 구간만 읽고 시각 유지 | 계획 | 미실시 |
| <a id="web-05-07"></a>WEB-05-07 [멘토 발언 분류와 추정 분리](web-implementation-plan.md#statement-parts) | 공동 | [F08](web-feature-spec.md#f08) [F18](web-feature-spec.md#f18) [F19](web-feature-spec.md#f19) | [T18](investment-workflow-tracker.ko.md#t18) [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [05-01](#web-05-01) [02-15](#web-02-15) | Q23·27 · 직접 조사와 혼합 사례의 귀속·중복 대조, 직접 발언 다섯 유형·AI 추정·화자 미확인 구별, 인용 좌표 복원, 추정의 직접 인용 0건 | 계획 | 미실시 |
| <a id="web-02-07"></a>WEB-02-07 [자료 붙여넣기와 등록 검토](web-implementation-plan.md#library) | 공동 | [F08](web-feature-spec.md#f08) [F19](web-feature-spec.md#f19) | [T18](investment-workflow-tracker.ko.md#t18) [T25](investment-workflow-tracker.ko.md#t25) | [02-01](#web-02-01) [00-05](#web-00-05) [02-15](#web-02-15) | 방송 미연결 상태에서 공시 입력, 원문 좌표 누락 보완, 취소 시 보관함 변경 0건 | 계획 | 미실시 |
| <a id="web-05-02"></a>WEB-05-02 [지식 저장·보관함·재조회](web-implementation-plan.md#library) | 공동 | [F08](web-feature-spec.md#f08) [F19](web-feature-spec.md#f19) | [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [02-07](#web-02-07) | 출처별 중복 확인, 저장 후 새 세션에서 같은 원문 열기 | 계획 | 미실시 |
| <a id="web-05-03"></a>WEB-05-03 [상담 인용과 가설 역참조](web-implementation-plan.md#library) | 공동 | [F05](web-feature-spec.md#f05) [F12](web-feature-spec.md#f12) [F18](web-feature-spec.md#f18) [F19](web-feature-spec.md#f19) | [T17](investment-workflow-tracker.ko.md#t17) [T18](investment-workflow-tracker.ko.md#t18) [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [05-02](#web-05-02) [03-03](#web-03-03) [03-08](#web-03-08) | 원문과 가설 왕복, 공시 정정·철회 구별, 이전 인용 보존과 위험 표시 | 계획 | 미실시 |
| <a id="web-05-08"></a>WEB-05-08 [최초 판단과 멘토별 이견 대조](web-implementation-plan.md#mentor-compare) | 공동 | [F05](web-feature-spec.md#f05) [F09](web-feature-spec.md#f09) [F12](web-feature-spec.md#f12) [F18](web-feature-spec.md#f18) [F29](web-feature-spec.md#f29) [F30](web-feature-spec.md#f30) | [T17](investment-workflow-tracker.ko.md#t17) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) [T33](investment-workflow-tracker.ko.md#t33) | [05-03](#web-05-03) [05-07](#web-05-07) [03-11](#web-03-11) | Q19·23~25·35의 발언 경로 · 변경·철회, 여섯 가지 이견 분류, 독립 근거 확인 전후와 유지·수정·보류 사유 구분 | 계획 | 미실시 |
| <a id="web-05-04"></a>WEB-05-04 [분석법 승인과 적용 기록](web-implementation-plan.md#method) | 공동 | [F20](web-feature-spec.md#f20) | [T32](investment-workflow-tracker.ko.md#t32) | [05-15](#web-05-15) [00-05](#web-00-05) | Q16·33 · 직접 조사로 승인·범위 축소, 발언과 절차 분리, 적용·제외와 이전 판 재현 | 계획 | 미실시 |
| <a id="web-06-06"></a>WEB-06-06 [자료·발언·쟁점·분석법 통합 검색](web-implementation-plan.md#interest) | 공동 | [F21](web-feature-spec.md#f21) [F27](web-feature-spec.md#f27) | [T32](investment-workflow-tracker.ko.md#t32) | [05-02](#web-05-02) [05-04](#web-05-04) [05-06](#web-05-06) | 권한·시점·구간 유지, 정정 표시, 언급과 확인된 관계 구분 | 계획 | 미실시 |
| <a id="web-05-09"></a>WEB-05-09 [반복 조사에서 분석법 초안 발견](web-implementation-plan.md#method-discovery) | 공동 | [F18](web-feature-spec.md#f18) [F20](web-feature-spec.md#f20) [F29](web-feature-spec.md#f29) | [T25](investment-workflow-tracker.ko.md#t25) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [05-04](#web-05-04) [02-15](#web-02-15) | Q27 · 직접 조사 사례 대조, 지지 두 건과 별도 반례 확인, 새 방법·보완·보류 구분, JSON 입력 0건 | 계획 | 미실시 |
| <a id="web-05-10"></a>WEB-05-10 [직접 가르친 투자 원칙](web-implementation-plan.md#principles) | 공동 | [F05](web-feature-spec.md#f05) [F06](web-feature-spec.md#f06) [F28](web-feature-spec.md#f28) [F29](web-feature-spec.md#f29) | [T26](investment-workflow-tracker.ko.md#t26) [T27](investment-workflow-tracker.ko.md#t27) | [02-14](#web-02-14) [00-05](#web-00-05) [02-04](#web-02-04) | Q29 · 승인·버전·대화별 제외와 전체 중지 구분, 외부 발언 자동 승격·공개 입력 혼입 0건 | 계획 | 미실시 |
| <a id="web-05-11"></a>WEB-05-11 [근거가 있는 기업·산업 관계 탐색](web-implementation-plan.md#knowledge-navigation) | 공동 | [F19](web-feature-spec.md#f19) [F21](web-feature-spec.md#f21) [F27](web-feature-spec.md#f27) | [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [05-06](#web-05-06) [05-03](#web-05-03) | Q26 · 양쪽 대상·관계 방향·유효 기간·출처 확인, 동시 언급과 거래 관계 구별 | 계획 | 미실시 |
| <a id="web-05-12"></a>WEB-05-12 [지식 홈과 변경 영향 확인](web-implementation-plan.md#knowledge-navigation) | 공동 | [F18](web-feature-spec.md#f18) [F19](web-feature-spec.md#f19) [F20](web-feature-spec.md#f20) [F26](web-feature-spec.md#f26) [F27](web-feature-spec.md#f27) [F30](web-feature-spec.md#f30) | [T25](investment-workflow-tracker.ko.md#t25) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [05-03](#web-05-03) [05-09](#web-05-09) [05-11](#web-05-11) | Q22·25·26 · 정정과 충돌에서 영향받은 가설·원문 열기, 중복 집계·대화 전용 후보 노출 0건 | 계획 | 미실시 |
| <a id="web-05-13"></a>WEB-05-13 [다른 종목에서 분석법 적용과 제외](web-implementation-plan.md#transfer) | 공동 | [F05](web-feature-spec.md#f05) [F20](web-feature-spec.md#f20) [F29](web-feature-spec.md#f29) | [T17](investment-workflow-tracker.ko.md#t17) [T32](investment-workflow-tracker.ko.md#t32) | [05-09](#web-05-09) [02-14](#web-02-14) | Q28 · 처음 보는 C사 적용·D사 제외·E사 자료 부족, 조건부 승인과 철회 검증, 기존 방향성 전송 0건 | 계획 | 미실시 |
| <a id="web-05-15"></a>WEB-05-15 [직접 연구·과거판 시험과 근거 유형](web-implementation-plan.md#method-trial) | 공동 | [F20](web-feature-spec.md#f20) [F33](web-feature-spec.md#f33) | [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [05-03](#web-05-03) [02-16](#web-02-16) [00-05](#web-00-05) | Q33·40 · 사례 없는 개인 저장·지정 및 재사용 심사 분리, 시점 이후 근거와 중복 사례 제외, 구형 판 보존 | 계획 | 미실시 |
| <a id="web-05-16"></a>WEB-05-16 [이번만·업무 기본값·이전 설정 복귀](web-implementation-plan.md#method-binding) | 공동 | [F20](web-feature-spec.md#f20) [F33](web-feature-spec.md#f33) | [T32](investment-workflow-tracker.ko.md#t32) | [05-04](#web-05-04) [02-14](#web-02-14) | Q34·35(자료 누락)·40~41 · 한 번에 지정·복귀, 동시 수정·철회와 새 판 승인 구별, 타 계좌와 일정 변경 0건 | 계획 | 미실시 |

<a id="stage-5"></a>

## 웹 5 · 사용 이력 기반 개선

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 웹에서 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-04-07"></a>WEB-04-07 [캡처·내역서 판독과 정정](web-implementation-plan.md#capture) | 공동 | [F07](web-feature-spec.md#f07) [F15](web-feature-spec.md#f15) | [T23](investment-workflow-tracker.ko.md#t23) [T24](investment-workflow-tracker.ko.md#t24) | [02-05](#web-02-05) | 잘린 행과 중복 보류, 수정 후 동일 카드 사용, 원본 비노출 | 계획 | 미실시 |
| <a id="web-01-05"></a>WEB-01-05 [매매내역에서 당시 판단과 확인된 결과 대조](web-implementation-plan.md#reflection) | 공동 | [F04](web-feature-spec.md#f04) [F14](web-feature-spec.md#f14) | [T21](investment-workflow-tracker.ko.md#t21) | [01-04](#web-01-04) [04-05](#web-04-05) | 계좌별 매매내역에서 이전 상담 열기, 보유 변화·모의·실제 체결 구분, 일지 입력 0건 | 계획 | 미실시 |
| <a id="web-03-10"></a>WEB-03-10 [분석·사업 전제·투자 판단 복기](web-implementation-plan.md#outcomes) | 공동 | [F04](web-feature-spec.md#f04) [F11](web-feature-spec.md#f11) [F14](web-feature-spec.md#f14) [F20](web-feature-spec.md#f20) | [T21](investment-workflow-tracker.ko.md#t21) [T31](investment-workflow-tracker.ko.md#t31) [T35](investment-workflow-tracker.ko.md#t35) | [01-05](#web-01-05) [03-03](#web-03-03) [05-04](#web-05-04) | Q20 · 기한·비교 기준 고정, 사업 충족과 상대 부진 병기, 체결 미확인과 실제 성과 구분 | 계획 | 미실시 |
| <a id="web-05-14"></a>WEB-05-14 [AI·멘토·분석법의 기여와 반복 오류](web-implementation-plan.md#learning-evidence) | 공동 | [F04](web-feature-spec.md#f04) [F18](web-feature-spec.md#f18) [F20](web-feature-spec.md#f20) [F23](web-feature-spec.md#f23) | [T21](investment-workflow-tracker.ko.md#t21) [T32](investment-workflow-tracker.ko.md#t32) [T35](investment-workflow-tracker.ko.md#t35) | [03-10](#web-03-10) [05-13](#web-05-13) | Q30 · 원자료만 쓴 사례부터 최초 판단·변경·결과 연결, 멘토 기여는 별도 대조, 중복 제거와 오탐·누락·평가 유보 구분, 인물 종합 점수 없음 | 계획 | 미실시 |
| <a id="web-06-07"></a>WEB-06-07 [실사용 비용과 오류 비교](web-implementation-plan.md#metrics) | 공동 | [F05](web-feature-spec.md#f05) [F22](web-feature-spec.md#f22) [F23](web-feature-spec.md#f23) | [T23](investment-workflow-tracker.ko.md#t23) [T30](investment-workflow-tracker.ko.md#t30) | [02-02](#web-02-02) [04-07](#web-04-07) [01-05](#web-01-05) | 동일 질문 전후 시간·오류·토큰·누락 및 변경 채택 근거 기록 | 계획 | 미실시 |
| <a id="web-06-08"></a>WEB-06-08 [같은 예산에서 독립 검증 평가](web-implementation-plan.md#comparison) | 공동 | [F04](web-feature-spec.md#f04) [F05](web-feature-spec.md#f05) [F09](web-feature-spec.md#f09) [F22](web-feature-spec.md#f22) [F23](web-feature-spec.md#f23) | [T23](investment-workflow-tracker.ko.md#t23) [T30](investment-workflow-tracker.ko.md#t30) [T33](investment-workflow-tracker.ko.md#t33) | [03-05](#web-03-05) [03-10](#web-03-10) [06-07](#web-06-07) | 단일 분석과 같은 사례·예산으로 추가 발견·오탐·누락·시간·토큰과 사후 결과 대조, 채택 판단 기록 | 계획 | 미실시 |
| <a id="web-03-09"></a>WEB-03-09 [선별한 이견의 제한 토의 실험](web-implementation-plan.md#debate) | 공동 | [F09](web-feature-spec.md#f09) [F12](web-feature-spec.md#f12) [F23](web-feature-spec.md#f23) | [T33](investment-workflow-tracker.ko.md#t33) [T34](investment-workflow-tracker.ko.md#t34) | [03-05](#web-03-05) [06-08](#web-06-08) | 같은 독립 판단에서 토의 전후 비교, 쟁점 한 건·한 차례 한정, 미해결 이견 보존, 발동 0건은 미측정 | 보류 | 미실시 · 결론을 바꿀 이견·검증 자료·예산과 별도 실험 승인 대기 |
| <a id="web-05-05"></a>WEB-05-05 [장기 학습 착수 판단](web-implementation-plan.md#metrics) | 공동 | [F04](web-feature-spec.md#f04) [F20](web-feature-spec.md#f20) | [T35](investment-workflow-tracker.ko.md#t35) | [05-04](#web-05-04) [05-14](#web-05-14) [06-07](#web-06-07) | 적용·복기 근거의 충분성과 별도 채택 또는 보류 사유 기록 | 보류 | 미실시 · 실제 적용·복기 이력 대기 |

<a id="desktop-track"></a>

## Desktop · 독립 실행과 자료 보호

[07-07](#web-07-07)은 빈 프로필이 준비되면 웹 2~4와 병행할 수 있다. 설치판은 웹 0~4 인수 기록과 [07-12](#web-07-12)의 실제 사용자 확인 이후에 진행한다. [선택 자료 이전](#web-07-10)과 웹 5의 효과 측정은 별도로 진행한다.

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-07-07"></a>WEB-07-07 [Windows 로컬 서비스 실행](web-implementation-plan.md#desktop-native) | 공동 | [F22](web-feature-spec.md#f22) | [T22](investment-workflow-tracker.ko.md#t22) [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [07-03](#web-07-03) | WSL 없는 Windows에서 로컬 시작·본인 확인·종료·충돌 복구, 타 프로세스 영향 0건 | 계획 | 미실시 |
| <a id="web-07-08"></a>WEB-07-08 [로컬 실행기와 예약 복구](web-implementation-plan.md#desktop-native) | 공동 | [F01](web-feature-spec.md#f01) [F13](web-feature-spec.md#f13) [F22](web-feature-spec.md#f22) | [T10](investment-workflow-tracker.ko.md#t10) [T30](investment-workflow-tracker.ko.md#t30) | [07-07](#web-07-07) [03-06](#web-03-06) [06-04](#web-06-04) | PC 종료 중 미실행 표시, 다음 시작에 중복 실행·자동 유료 전환 0건 | 계획 | 미실시 |
| <a id="web-07-09"></a>WEB-07-09 [PC 백업과 새 프로필 복원](web-implementation-plan.md#data-portability) | 공동 | [F31](web-feature-spec.md#f31) | [T24](investment-workflow-tracker.ko.md#t24) [T25](investment-workflow-tracker.ko.md#t25) [T28](investment-workflow-tracker.ko.md#t28) [T31](investment-workflow-tracker.ko.md#t31) | [07-04](#web-07-04) [07-05](#web-07-05) [07-06](#web-07-06) [04-03](#web-04-03) [07-07](#web-07-07) | 다른 빈 루트에서 판본·근거·계좌 대조, 손상 시 원본 유지, 옛 세션과 미결 승인 무효 | 계획 | 미실시 |
| <a id="web-07-10"></a>WEB-07-10 [선택 자료 이전 형식과 검증](web-implementation-plan.md#data-portability) | 공동 | [F11](web-feature-spec.md#f11) [F19](web-feature-spec.md#f19) [F32](web-feature-spec.md#f32) | [T25](investment-workflow-tracker.ko.md#t25) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [07-06](#web-07-06) | 합성 자료 재반입 중복 0건, 내용 충돌·사적 참조·누락·미지원 버전 거절 | 계획 | 미실시 |
| <a id="web-07-11"></a>WEB-07-11 [선택 연동과 장애 격리](web-implementation-plan.md#optional-services) | 공동 | [F18](web-feature-spec.md#f18) [F22](web-feature-spec.md#f22) [F24](web-feature-spec.md#f24) [F34](web-feature-spec.md#f34) | [T18](investment-workflow-tracker.ko.md#t18) [T22](investment-workflow-tracker.ko.md#t22) [T28](investment-workflow-tracker.ko.md#t28) | [06-02](#web-06-02) [07-07](#web-07-07) | 연결을 하나씩 끊어도 PC 기록 열람·직접 저장 유지, 거래·전원·자동 호출 0건 | 계획 | 미실시 |
| <a id="web-07-12"></a>WEB-07-12 [Desktop 단독 인수](web-implementation-plan.md#desktop-native) | 공동 | [F01](web-feature-spec.md#f01) [F11](web-feature-spec.md#f11) [F14](web-feature-spec.md#f14) [F15](web-feature-spec.md#f15) [F19](web-feature-spec.md#f19) [F22](web-feature-spec.md#f22) [F31](web-feature-spec.md#f31) | [T23](investment-workflow-tracker.ko.md#t23) [T24](investment-workflow-tracker.ko.md#t24) [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [07-08](#web-07-08) [07-09](#web-07-09) [07-11](#web-07-11) [01-03](#web-01-03) [03-03](#web-03-03) [05-02](#web-05-02) [07-20](#web-07-20) | 웹 0~4 인수 후 네트워크 차단·재시작·다음 날 비교·복원 및 재연결 확인 | 계획 | 미실시 |
| <a id="web-07-20"></a>WEB-07-20 [멘토·개인화 플러그인 없는 제품 인수](web-implementation-plan.md#core-acceptance) | 공동 | [F01](web-feature-spec.md#f01) [F33](web-feature-spec.md#f33) | [T24](investment-workflow-tracker.ko.md#t24) [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) [T32](investment-workflow-tracker.ko.md#t32) | [07-04](#web-07-04) [07-05](#web-07-05) [07-06](#web-07-06) [04-03](#web-04-03) [04-08](#web-04-08) [01-04](#web-01-04) [05-13](#web-05-13) [05-16](#web-05-16) | Q31~34·39~41 · 새 프로필에서 기본 방법·수동 계좌·직접 조사와 다음 날 복원, 선택 연동 요청 0건 | 계획 | 미실시 |
| <a id="web-07-17"></a>WEB-07-17 [Windows 설치판과 복귀](web-implementation-plan.md#desktop-native) | 공동 | [F22](web-feature-spec.md#f22) [F31](web-feature-spec.md#f31) | [T28](investment-workflow-tracker.ko.md#t28) [T29](investment-workflow-tracker.ko.md#t29) | [07-12](#web-07-12) | 핵심 인수 뒤 깨끗한 Windows에서 설치·업데이트·장애 복귀, 사용자 자료 유지 | 계획 | 미실시 |
| <a id="web-07-18"></a>WEB-07-18 [Desktop 방법 묶음 가져오기](web-implementation-plan.md#plugin-plan) | 공동 | [F20](web-feature-spec.md#f20) [F22](web-feature-spec.md#f22) [F34](web-feature-spec.md#f34) | [T28](investment-workflow-tracker.ko.md#t28) [T32](investment-workflow-tracker.ko.md#t32) | [07-20](#web-07-20) [07-07](#web-07-07) [00-05](#web-00-05) | Q36·42 · 검토 질문 단독·계산 조합, 허용 형식·중복·충돌·업데이트·취소·삭제 검증, 권한·승인 승계 0건 | 계획 | 미실시 |
| <a id="web-07-19"></a>WEB-07-19 [공식 연결](web-implementation-plan.md#plugin-plan) · [개인 잔고](web-implementation-plan.md#personal-import) · [오늘 자료 연결](web-implementation-plan.md#observation-refresh) | 공동 | [F02](web-feature-spec.md#f02) [F15](web-feature-spec.md#f15) [F19](web-feature-spec.md#f19) [F22](web-feature-spec.md#f22) [F34](web-feature-spec.md#f34) | [T07](investment-workflow-tracker.ko.md#t07) [T18](investment-workflow-tracker.ko.md#t18) [T24](investment-workflow-tracker.ko.md#t24) [T25](investment-workflow-tracker.ko.md#t25) [T32](investment-workflow-tracker.ko.md#t32) | [07-20](#web-07-20) [07-11](#web-07-11) | Q45 · 본인 키. Q46~47 · 지정 파일과 갱신 복구, 해석은 [02-09](#web-02-09)와 대조. Q50 · [05-02](#web-05-02)와 기사 보관. Q43~44 · 잔고 규격·승인. Q37~38 · 방송은 [05-07](#web-05-07) 후 시험. [각각 판정](#edition-results) | 계획 | 미실시 |

<a id="cloud-track"></a>

## Cloud · 별도 배포 선택지

[07-13](#web-07-13)은 공통 계약과 가설 직접 입력이 준비되면 별도 승인된 비공개 시험 환경에서 검증한다. 이후 사이트의 리서치 동선·복구·예약 결과를 나눠 기록한다. 미연결·미지원 시 해당 작업만 차단으로 표시한다. 사이트 생성과 예약 등록은 이 계획으로 승인되지 않는다.

| 작업 · 구현 계획 | 주관 | 명세 | 기존 근거 | 선행 | 확인할 완료 조건 | 상태 | 검증·근거 |
|---|---|---|---|---|---|---|---|
| <a id="web-07-13"></a>WEB-07-13 [Sites 합성 가설 실증](web-implementation-plan.md#cloud-runtime) | 공동 | [F11](web-feature-spec.md#f11) [F22](web-feature-spec.md#f22) | [T29](investment-workflow-tracker.ko.md#t29) [T31](investment-workflow-tracker.ko.md#t31) | [07-01](#web-07-01) [07-06](#web-07-06) | 비공개 사이트에서 동일 가설·권한·동시 승인 시험, PC와 NAS 호출 0건 | 계획 | 미실시 |
| <a id="web-07-14"></a>WEB-07-14 [Cloud 리서치 동선](web-implementation-plan.md#cloud-runtime) | 공동 | [F01](web-feature-spec.md#f01) [F05](web-feature-spec.md#f05) [F08](web-feature-spec.md#f08) [F11](web-feature-spec.md#f11) [F19](web-feature-spec.md#f19) [F22](web-feature-spec.md#f22) | [T25](investment-workflow-tracker.ko.md#t25) [T29](investment-workflow-tracker.ko.md#t29) [T30](investment-workflow-tracker.ko.md#t30) [T31](investment-workflow-tracker.ko.md#t31) | [07-13](#web-07-13) [03-03](#web-03-03) [05-02](#web-05-02) | 타 세션 재조회, 본인 외 차단, 미지원 계좌 경로와 외부 AI 권한 분리 | 계획 | 미실시 |
| <a id="web-07-15"></a>WEB-07-15 [Cloud 추가 조사와 재조회](web-implementation-plan.md#cloud-research) | 공동 | [F13](web-feature-spec.md#f13) [F22](web-feature-spec.md#f22) | [T10](investment-workflow-tracker.ko.md#t10) [T30](investment-workflow-tracker.ko.md#t30) | [07-14](#web-07-14) [03-07](#web-03-07) | PC 종료 상태에서 대기 1건 처리·재조회, 중복·실패·만료·정정 재현, 자동 채택 0건 | 계획 | 미실시 |
| <a id="web-07-16"></a>WEB-07-16 [Cloud 복원과 양쪽 이전 시험](web-implementation-plan.md#data-portability) | 공동 | [F31](web-feature-spec.md#f31) [F32](web-feature-spec.md#f32) | [T25](investment-workflow-tracker.ko.md#t25) [T28](investment-workflow-tracker.ko.md#t28) [T31](investment-workflow-tracker.ko.md#t31) | [07-10](#web-07-10) [07-14](#web-07-14) | 격리된 사이트 복원, 허용한 묶음으로 PC→사이트·사이트→새 PC 각각 재조회, 개인 정보 전송 0건 | 계획 | 미실시 |

<a id="updates"></a>

## 갱신 방법

| 상태 | 이 상태로 옮길 때 남길 근거 |
|---|---|
| 계획 | 기능·구현 절·선행 작업·완료 조건이 연결됐다. |
| 설계 완료 | 요청·응답, 예외, 검증할 사례와 소유 저장소를 검토했다. 미결정 사항이 있으면 함께 적는다. |
| 개발 중 | 담당 대화 또는 담당자, 작업 브랜치, 착수일과 다음 행동을 기록한다. |
| 구현 완료 | 변경 커밋과 대상 환경에서 재현할 경로를 남긴다. 공동 변경은 양쪽 버전을 표시한다. |
| 테스트 통과 | 해당 도메인 시험과 [환경별 검증](web-implementation-plan.md#verification) 결과를 환경·날짜와 함께 기록한다. |
| 사용자 인수 | 사용자가 실제 제품 화면에서 완료 조건을 확인한 근거를 남긴다. 단계 판정은 [인수 기록](#gates)에도 반영한다. |
| 배포 완료 | 실제 배포 대상·버전과 배포 후 재확인·복귀 근거를 기록한다. 배포하지 않는 항목은 인수 상태를 유지한다. |
| 차단 또는 보류 | 마지막 통과 지점, 사유, 해제 조건과 재개할 작업을 남긴다. 실패는 검증 칸에 명시한다. |

### 작업을 맡거나 끝낼 때

1. 작업 번호를 검색하고 연결된 명세·구현 절·선행 작업·기존 T 근거를 확인한다. 담당자와 다음 행동은 변경 기록에 남기고 작업 행에 해당 기록을 연결한다.
2. 코드·시험·인수 결과가 바뀔 때마다 아래 변경 기록에 한 행을 추가하고 원래 작업 행의 **상태**와 **검증·근거**를 갱신한다. 검증 결과는 미실시·통과·실패·차단으로 쓰고, 합성·실제와 시험 환경을 밝힌다. 회귀가 생기면 상태를 되돌리고 이전 근거를 보존한다.
3. 새 작업은 같은 소속에서 다음 빈 번호를 부여한다. 번호는 재사용하지 않는다. 명세와 구현 절 양쪽에 연결하고 선행 관계를 확인한다. 기존 기능의 판정도 바뀌었을 때만 T 추적표 갱신 절차 (이전 T 작업 기록)를 적용한다.
4. 실사용 기록에는 원문·잔고·계좌 식별자·인증 정보·개인 대화 링크를 남기지 않는다. Git에 남길 근거는 커밋, 익명 시험 요약과 재현 절차로 제한한다.

### 상태별 건수 확인

InvestKitchen 저장소 루트의 PowerShell에서 아래 명령으로 작업표의 상태 열을 집계한다. 단계별 인수 기록은 집계에 포함하지 않는다.

```powershell
Get-Content -LiteralPath docs/web-development-tracker.md -Encoding UTF8 |
  Where-Object { $_.StartsWith('| <a id="web-') } |
  ForEach-Object { $_.Split('|')[7].Trim() } |
  Group-Object | Select-Object Name, Count
```

### 변경 기록

| 날짜 | 작업 | 상태·담당 | 변경 이유 / 다음 행동 | 검증과 근거 |
|---|---|---|---|---|
| 2026-12-12 | 최초 등록 | 계획 42 · 보류 1 | 웹 0의 메뉴와 전송 계층부터 착수 | [PRD](product-plan.md#web-roadmap) · 웹 동작 미실시 |
| 2026-12-12 | WEB-02-04 · WEB-04-04 · WEB-04-06 · WEB-04-08 · WEB-01-05 | 계획 43 · 보류 1 | PRE를 일상 흐름에 통합하고 시장 대비 성과·계좌 위험 대조를 추가했다. | [F06](web-feature-spec.md#f06) · 웹 동작 미실시 |
| 2026-12-12 | WEB-02-08~11 · F05 · F25 | 계획 47 · 보류 1 | 장세에서 후보·기간별 상담으로 이어지는 경로를 정의했다. Q03 별칭과 Q13 장세 표현 재확인 문제를 WEB-02-08에 배정했다. | [합성 재생과 자연어 재확인 사례](web-analysis-responses.md#replay) · 제품 웹 미실시 |
| 2026-12-12 | WEB-02-12~13 · 03-05 · 03-08~10 · 06-08 | 계획 52 · 보류 2 | [기본 분석과 검증](product-plan.md#analysis-policy)을 분리했다. 03-05의 토의 범위는 03-09로 옮기고, 감사·위험 표시·세 가지 복기와 비교 평가를 추가했다. 첫 착수점은 00-01이다. | [Q14~20 인수 기준](web-analysis-responses.md#acceptance) · 웹 동작 미실시 |
| 2026-12-13 | F26~30 · WEB-02-14~15 · 03-11 · 05-06~14 | 계획 64 · 보류 2 | [지식 축적과 멘토 비교](product-plan.md#knowledge-policy)에 12개 작업을 추가했다. 웹 4에서 다른 기업 적용을 확인하고 웹 5에서 기여를 평가한다. 토의 실험·장기 학습 판단은 보류를 유지한다. | [Q21~30 인수 기준](web-analysis-responses.md#knowledge-tests) · 웹 동작 미실시 |
| 2026-12-13 | F31·32 · WEB-07-01~17 | 계획 81 · 보류 2 | Desktop 기준과 선택형 Cloud, PC 복원과 선택 자료 이전을 분리했다. 00-01과 07-01부터 착수한다. | [실행 환경 결정](architecture.md#edition-decision) · [운영 방식별 인수](#edition-results) 미실시 |
| 2026-12-13 | WEB-00-01~04 · 01-01~02 · 06-01 · 07-01~03 | 테스트 통과 6 · 개발 중 4 | Windows 제품 웹에서 오늘 → 저장판·후보·출처 → AI 대화 문맥 → 복귀 | [Windows 실행·시험](#windows-web-m1-m3) |
| 2026-12-14 | F33·34 · WEB-01-06 · 02-16 · 05-15~16 · 07-18~20 | 계획 7개 추가 | [업무별 분석법과 선택 연동](#personalization-track)을 분리했다. 05-03·09·12·13·14의 멘토 선행 조건을 분리하고 직접 연구부터 시험한다. | [Q31~38](web-analysis-responses.md#personalization-tests) 미실시 · 기존 통과 근거 및 운영 권한 유지 |
| 2026-12-14 | WEB-02-09·16 · 05-15·16 · 07-18~20 | 기존 계획 보완 | 공급원 조건과 개인 방법·재사용 승인, 설정 복귀, 공식 연결·개인 프로그램의 책임을 분리했다. [개인 파일 검토](web-implementation-plan.md#personal-import)는 멘토 작업을 요구하지 않는다. | [Q39~44](web-analysis-responses.md#personalization-tests) 미실시 · 기존 시험 결과와 운영 권한 유지 |
| 2026-12-14 | WEB-01-03 | 테스트 통과 · Windows 합성 | 장중 요약에서 기준 장전판, 후보 변화, 원판 출처로 연결 | [헤드리스 재현](local-web-windows.ko.md) · 시장 참여 폭·업종 변화·거래대금 비교 수치는 현 계약 미제공, 실자료·사용자 인수 미실시 |
| 2026-12-14 | WEB-01-06 | 테스트 통과 · Q31 합성 동선 통과 | 시황을 먼저 읽고 저장된 단기·중장기 확인 조건을 펼친 뒤 상담에서 같은 판으로 복귀 | `ik verify` API 5 · 웹 23 · 데스크톱 6 · Edge 9 및 양쪽 타입·빌드 · 실제 자료·사용자 인수 미실시, 별도 전망 항목·확정 마감 자료 미제공 |
| 2026-12-14 | 웹 1 전체 · WEB-00-04 · 07-03 | Windows 합성 테스트 통과 | 빈 프로필에서 서명 시장판·수동 계좌·원문과 가설을 각각 저장하고 재조회. 관심·검색 및 공통 승인 복구 | [웹 1 검증](#windows-web-stage-1) · 실제 사용자 인수 미실시 |
| 2026-12-15 | WEB-02-09 · 07-19 | 설계 보완 · 총 90개 유지 | 공용 키 없는 배포, 공식 연결의 본인 키, [시장·기사·잔고 규격](personalization.md#observation-kinds)과 선택 파일 갱신을 구분했다. | [Q45~50](web-analysis-responses.md#supply-tests) 미실시 · 실제 공급·권한·사용자 인수 미확인 |

<a id="windows-web-m1-m3"></a>

Windows Python 3.11과 네이티브 Uvicorn에서 새 프로필로 실행했다. Analyst `85c86c5` 웹 빌드를 같은 출처에서 제공하고, 격리된 SQLite의 합성 저장판으로 Edge 헤드리스 시험을 통과했다. 장전 2개 개정, 장중 최신판과 전 거래일, 미발행·DB 조회 지연·서버 단절, 401·403·다른 범위, 상담 고정판과 후보, 새로고침·뒤로 가기·탭 간 로그아웃을 확인했다. 웹·Desktop 타입·빌드, 웹 단위 3건·Desktop 공유 클라이언트 6건, Windows API와 기존 저장·T31 인증 회귀 Python 23건을 통과했다. [실행 및 인수 절차](local-web-windows.ko.md) · [헤드리스 시험](../protocol/v1/tests/local_web_headless.mjs)

기존 Linux 전용 MCP·Session Authority 전체 회귀와 실자료 시험은 Windows 이번 실행에서 미확인이다. 서명 수신·발행 기존 시험은 합성 환경에서 통과했고, 운영 환경 인수는 미실시다.

<a id="windows-web-stage-1"></a>

Windows Python 3.11 네이티브 Uvicorn에서 InvestKitchen `7ee242d`와 Analyst `c4acc1a` 정적 빌드를 같은 출처로 실행했다. 빈 합성 프로필에서 [웹 1 동선](../protocol/v1/tests/web_stage1_headless.mjs)과 [기존 시장판 회귀 9건](../protocol/v1/tests/local_web_headless.mjs)을 격리 Edge 헤드리스로 통과했다. 브라우저의 외부 요청과 모델 호출은 0건이었다.

로컬 API·저장 회귀 29건, 기존 서명 수신·계좌 갱신 회귀 13건, T31 계약·인증 회귀 13건, 웹 단위 23건, Desktop 공유 클라이언트 6건, 웹과 Desktop 타입 검사·빌드가 통과했다. 시장판 위조·개정 충돌, 계좌 승인 취소·중복 방지, 사용자 전환 시 복구 격리, 원문·가설 격리는 각 시험에 포함한다. [Windows 재현 절차](local-web-windows.ko.md)

실제 사용자 3~5일 시범은 미실시다. 관심 1~2종목을 추적하는 동안 준비부터 승인·재확인까지 걸린 시간, 재입력·승인 횟수와 중단 지점을 기존 방식과 같은 기준으로 비공개 기록한다. 합성 시험 결과는 시범 기록에 포함하지 않는다.
