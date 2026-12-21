# InvestKitchen architecture

이 문서는 InvestKitchen의 제품 책임과 실행 환경을 정의한다. 새 제품에는 아래 결정을 적용한다. 2절의 Synology 구성과 기존 원격 연동은 운영 중인 경로와 확장 설계를 설명한다.

<a id="edition-decision"></a>

## 아키텍처 결정 · PC 독립 실행과 선택형 웹 배포

**2026-12-13 · 제품 방향 확정 / 기술 선택은 구현 기준 / 새 경로 시험·인수 전**

[제품 요구사항](product-plan.md#editions) · [개발 작업](web-development-tracker.md#edition-results) · [구현 순서](web-implementation-plan.md#runtime-plan)

한 사람이 같은 PC에서 다음 날에도 가설과 근거를 다시 여는 것이 첫 목표다. 기존 NAS의 가동 여부, 클라우드 계정, 조사 자동화의 성공 여부가 이 작업을 막으면 안 된다. PC용과 사이트용은 각각 자기 사용자의 자료에 대해 승인·저장·복구 책임을 진다. 하나의 배포본에서 다른 배포본으로 자동 쓰기 경로를 두지 않는다.

### 기술 선택과 책임

| 위치 | 채택할 기술 | 책임과 선택 이유 |
|---|---|---|
| 공통 화면 | Svelte 5 · TypeScript · Vite로 빌드하는 SPA | 브라우저와 Tauri가 같은 화면·상태 전환을 쓴다. 기존 Svelte 컴포넌트를 유지한다. 공통 스타일은 Tailwind CSS, 키보드·초점 관리가 필요한 대화상자와 메뉴에는 Bits UI를 사용한다. 초기 화면 검증에 디자인 개편은 필요 없다. |
| 공통 규칙 | TypeScript 순수 함수 · 버전이 있는 JSON Schema · 합성 사례 | 판본 차이, 표시 단위, 참조 식별자, 요청과 오류 계약을 공유한다. 승인 가능 여부와 저장 결과를 화면이 결정할 수 없다. Python과 TypeScript 구현은 같은 입력과 기대 결과로 대조한다. |
| Desktop Edition | Tauri 2 · Rust + Python 3.11 이상 로컬 서비스 | Rust가 OS 자격증명·파일 선택·프로세스 수명을 맡는다. Python은 기존 분석과 조회·승인·저장을 유지한다. Starlette·Uvicorn으로 로컬 API를 제공하고 Pydantic v2와 JSON Schema 검증을 재사용한다. 로컬 서비스를 최종 설치판에 동봉한다. |
| PC 저장 | SQLite + 원문 파일 + 기존 저널·체크포인트 | 연구 판본·시장판의 제약과 계좌 대사·승인 계보를 유지한다. 기존 개인 자료를 한 DB로 강제 변환하지 않는다. |
| Cloud Edition | ChatGPT Sites · Workers용 TypeScript와 Hono · D1 · R2 | 공통 화면과 같은 출처에 API를 둔다. D1에 구조화 기록, R2에 허용된 첨부를 보관한다. 서버에 필요한 규칙만 이식한다. Codex Cloud는 승인된 비동기 조사 실행 후보로 한정한다. |
| 검증 | pytest · Vitest · Playwright · cargo test | 저장·권한은 각 구현에서 시험한다. 공통 화면은 헤드리스 브라우저에서 검증하고 Windows 네이티브 동작과 실제 Sites 배포는 별도로 확인한다. |

이 표에서 새로 채택한 도구의 설치와 통합 검증은 구현 작업에 포함한다. 실제 의존성과 버전은 각 소유 저장소의 잠금 파일로 관리한다. 초기에는 Python의 기존 SQL과 D1의 매개변수 쿼리를 쓴다. Drizzle 등 공통 ORM은 보류한다. 예를 들어 [로컬 가설 저장](../protocol/v1/runtime/research_thesis_store.py)은 쓰기 잠금을 먼저 잡지만 [D1](https://developers.cloudflare.com/d1/sql-api/sql-statements/)은 직접 트랜잭션 제어문을 받지 않는다. 승인 경합·실패 시 원자성을 각각 입증해야 한다.

[공통 화면 빌드](https://v2.tauri.app/start/frontend/) · [실행 파일 동봉](https://v2.tauri.app/develop/sidecar/) · [Tailwind와 Vite](https://tailwindcss.com/docs/installation/using-vite) · [Bits UI](https://bits-ui.com/docs/introduction) · [Hono와 Workers](https://hono.dev/docs/getting-started/cloudflare-workers) · [Sites 저장과 로그인](https://learn.chatgpt.com/docs/sites/data-and-connections)

<a id="product-monorepo"></a>
<a id="repository-ownership"></a>

### 제품 모노레포와 외부 도구의 책임

2026-12-21 승인한 [C안](product-plan.md#product-repository)의 목표 구조다. 화면·API·계약이 함께 바뀌면 같은 제품 커밋에서 대조한다. [전환 순서](web-implementation-plan.md#product-monorepo)와 [실제 진행 상태](web-development-tracker.md#mono-tracker)를 구분한다.

| 주체 | 소유 범위 | 경계 |
|---|---|---|
| InvestKitchen | `protocol/v1`의 Python 서비스·HTTP API·스키마·합성 시험, `apps/web`, `packages/investkitchen-client`, `apps/desktop` | 기존 프로토콜 경로와 식별자를 유지한다. 웹과 데스크톱은 화면을 공유하고 Tauri·Rust가 OS 연동과 서비스 수명 주기를 맡는다. |
| InvestKitchen 개발 환경 | 공개 가능한 기획·추적표, 하네스, CI, 선택적 배포 도구, `design/uxdd` | UXDD는 합성 시안으로 격리한다. 제품 빌드·패키지·운영 이미지에서 제외한다. NAS 배포 절차와 승인은 따로 유지한다. |
| Invest Analyst | 개인 분석법·연구·실험, 자료 수집·발행, 개인 확장과 결과물 | 버전 있는 계약과 합성 자료로 상호 검증한다. 제품이 이 저장소나 개인 스크립트를 직접 불러오지 않는다. |
| 독립 연동 | homelab-runtime, trading-runtime, Whisper, Quilt | 운영·주문·전사·디자인 도구의 소유권을 유지한다. 필수 서브모듈이나 기본 실행 의존성으로 추가하지 않는다. |

<a id="asset-map"></a>

### 기존 구현을 어떻게 옮기는가

아래는 InvestKitchen `c2b1a8e`와 `invest-analyst` `76a0521`의 과거 코드 대조 기록이다. 실제 이전 대상과 원본 커밋은 [M0](web-implementation-plan.md#product-monorepo)에서 다시 확인한다. 기존 운영 식별자·데이터는 변경하지 않는다.

| 자산 | 처리 | 유지할 동작과 전환 기준 |
|---|---|---|
| `apps/desktop/src`의 화면, `apiClient.ts`, 타입 검사기 | 공통화 | 화면명은 Invest Kitchen으로 통일하고 패키지 식별자는 유지한다. `ApiTransport`를 주입하고 `transport.ts`의 Tauri 호출을 데스크톱에 남긴다. |
| `apps/web-preview`와 최초 설정 화면 | 참고 후 제품 경로에서 제외 | 메뉴와 이동 사례만 옮긴다. 예시 메모·가짜 승인·시안 서버는 제품 빌드에 넣지 않는다. 기존 설정·복구 도구는 호환용으로 남긴다. |
| [로컬 서비스](../protocol/v1/deployment/local_research.py), [HTTP 조립부](../protocol/v1/transport/mcp_http.py) | 분리·이식 | 세션과 권한 검사는 보존한다. 원격 MCP·JWT 의존성을 격리하고 Linux 전용 잠금·프로세스 제어는 Windows 구현으로 교체한다. |
| [시장판](../protocol/v1/runtime/market_edition_store.py), [가설](../protocol/v1/runtime/research_thesis_store.py), [지식](../protocol/v1/runtime/native_knowledge_store.py), [조사](../protocol/v1/runtime/research_dispatch.py) | PC 재사용 · Cloud 선별 이식 | 원판·정정·근거·비교·중복 방지 규칙을 합성 사례로 대조한다. 서버의 검증을 생략하는 클라이언트 전용 저장은 제외한다. |
| [수동 계좌](../protocol/v1/runtime/portfolio_update_service.py), 개인 PRE, 비공개 대화 | Desktop 유지 | 최초 계좌부터 관측과 체결을 구분한다. 개인 원장과 파생 요약은 Cloud 첫 범위 및 이전 파일에서 제외한다. |
| `apps/desktop/src-tauri/src/chatgpt`와 분석 스크립트 | 선택 실행기로 감싸기 | Windows 연결과 제한된 평가 명령을 재사용한다. 공개 시장 조사와 계좌 적용의 입력을 분리하고 사용자가 고른 공급자만 실행한다. |
| NAS 수신기·Whisper·Trading Runtime | 기존 소유 서비스 유지 | 허용된 판·발췌·확인된 이력만 각 연결부에서 검증한다. 거래 정책·주문·원장 쓰기와 서비스 기동은 제품 권한에서 제외한다. |

**변경 비용과 복구**　두 서버 구현의 차이는 계약 시험으로 관리한다. 검증에서 다른 결과가 나오면 그 기능의 Cloud 쓰기를 닫고 기존 PC 동작을 유지한다. 플랫폼을 교체할 때는 [자료 이전과 복구](web-implementation-plan.md#data-portability)를 거친다. 범용 플러그인 로더, 전체 Python 재작성, 양방향 동기화는 이번 범위에 없다. 운영 장비·토큰·주문 권한을 변경하는 결정도 포함하지 않는다.

<a id="personalization-decision"></a>

### 분석법과 플러그인의 책임 경계

**2026-12-15 · 설계안**　[제품 기본값](product-plan.md#personalization)과 [플러그인 계약](personalization.md#extensions)을 분리한다. 개인화 없이도 다섯 메뉴를 사용할 수 있어야 한다.

| 소유 위치 | 책임 | 허용하지 않는 동작 |
|---|---|---|
| InvestKitchen 코어 | 버전이 있는 기본 절차·계산, 입력 감사, 적용 범위 결정, 승인·기록·조회 | 플러그인의 원장 직접 수정, 기존 분석 소급 변경 |
| PC 사용자 프로필 | 개인 방법의 초안·검증·적용 이력, 업무별 지정값, 연결별 허용 범위 | 제품에 개인 자료 동봉, 타인·Cloud로 권한 승계 |
| 공통 화면과 클라이언트 | 현재 업무·사용한 판·제외 이유·재설정·연결 중지. 공통 전송 계층을 사용 | 화면에서 승인 판정, 비밀 보관, 외부 공급자 직접 호출 |
| 공식 확장 | 제품이 지원하는 버전의 제공자별 읽기 작업을 표준 출처 참조로 반환 | 임의 스크립트 실행, 비공개 입력 추가, 조사·발송·주문 시작 |
| 개인 확장 | 사용자가 관리하는 외부 프로그램이 [공개 규격의 자료](personalization.md#personal-extensions)를 생성 | 앱이 프로그램을 실행하거나 개인 수집기의 인증정보를 대신 보관하는 동작, 내부 저장소·세션·주문 접근 경로 제공 |

**인증과 공급**　공용 공급자 키를 설치 파일·웹 번들·예시에 포함하지 않는다. 공식 연결의 본인 키는 Desktop의 전용 등록 창에서 OS 자격증명 저장소로 전달하고 PC 서비스가 허용된 요청에만 사용한다. 설정에는 프로필에 묶인 참조만 둔다. 화면·공통 클라이언트의 조회 응답, 로그·내보내기·백업·Cloud에는 키를 전달하지 않는다. 개인 수집기의 키는 앱 밖에서 관리한다.

**신뢰 경계**　실행 코드는 제품과 함께 검토한 구현으로 한정한다. 사용자가 선택한 파일이나 [자동 갱신에 지정한 파일](web-implementation-plan.md#observation-refresh)을 Desktop이 읽고 PC 서비스가 종류·버전·출처와 사용 범위를 검사한다. 화면은 공통 클라이언트를 통해 허용된 값만 받는다. 개인 확장의 시장·기사 입력은 현재 관측으로 분리하고 서명 시장판 접수와 저장 권한을 부여하지 않는다. 분석법은 초안, 잔고는 [검토 대기](web-implementation-plan.md#personal-import)로 보낸다. 프로그램 이름·자체 검사 결과는 신뢰 근거가 아니다. 임의 코드나 파일 경로를 받는 API를 두지 않는다.

**지원 범위**　공개하는 대상은 데이터 형식·지원 버전·오류 의미·호환성 시험이다. 개인 수집기의 실행 환경과 공급원별 인증·API 변경은 개인 프로그램 쪽에서 관리한다. 앱은 데이터 유효성, 승인, 격리와 복구를 맡는다. 같은 OS 사용자로 실행한 프로그램의 접근을 통제하는 샌드박스까지 제공한다고 가정하지 않는다. 기존 NAS·Whisper·중계·거래 시스템은 자기 기능을 계속 소유한다. [제3자 코드 실행](#extension-model)과 상시 네트워크 수신은 이번 설계에 포함하지 않는다.

## 1. 가장 중요한 경계

> **ChatGPT는 이해하고, 조사하고, 추론하고, 설명한다. InvestKitchen은 기억하고, 증명하고, 계산하고, 상태를 유지하고, 권한을 통제하고, 계속 실행한다.**

이 경계 때문에 ChatGPT 대화 기억이나 한 번의 답변이 Portfolio의 권위 있는 상태가 될 수 없다. 개인 투자 상태는 Runtime의 명시적 데이터에서만 가져온다.

## 2. 전체 구조

```text
┌─────────────────────────────────────────────────────┐
│ ChatGPT                                              │
│                                                     │
│ 자연어 의도 · 공개 웹 조사 · 비교 · 추론 · 설명      │
│ PRE/POST 질문 · Strategy Board 표현 · 사용자 대화     │
└───────────────────────┬─────────────────────────────┘
                        │ MCP / Secure MCP Tunnel
                        ▼
┌─────────────────────────────────────────────────────┐
│ InvestKitchen Runtime — Synology                    │
│                                                     │
│ Gateway / Capability Registry / Context Composer    │
│       │                                             │
│       ├─ Portfolio / Policy                         │
│       ├─ Knowledge / Evidence / Claims              │
│       ├─ Market / Macro Providers                   │
│       ├─ Decision / Transaction History             │
│       ├─ Reflection                                 │
│       ├─ Approval / Authorization                    │
│       └─ Automation / Monitor / Paper   [future]    │
│                                                     │
│ Persistent personal state · secrets · backups       │
└─────────────────────────────────────────────────────┘
```

Mac은 개발·관리용일 뿐 운영 의존성이 아니다. Synology Runtime과 Tunnel이 살아 있으면 Mac이 꺼져 있어도 ChatGPT가 InvestKitchen에 접근할 수 있는 구조를 목표로 하며, 현재 Synology 단독 연결까지 운영 검증했다.

## 3. 제품을 움직이는 세 개의 Loop

### Knowledge Loop

```text
Source
  → Evidence
  → Claim Candidate
  → 검토 / provenance / freshness
  → Canonical Knowledge
```

시장 데이터, 전문가 발언, 공식 자료, 사용자 제공 자료를 단순 텍스트 더미로 취급하지 않는다. 무엇이 누구에게서 언제 나왔는지, 직접 발언인지 요약인지, 현재도 적용 가능한지를 분리한다.

`canonical`은 “절대 진실”이라는 뜻이 아니라 **InvestKitchen이 현재 사용할 수 있도록 등록된 지식 상태**를 뜻한다.

### Decision Loop

```text
User situation
  → DecisionRequest
  → DecisionContext
  → Assessment / Advice
  → 사용자 확인
  → Decision
  → Transaction
  → Outcome / Reflection
```

중요한 구분:

- Advice는 사용자의 Decision이 아니다.
- 사용자의 Decision은 실제 거래 발생과 다르다.
- 거래 발생 증거는 canonical state write 승인과 다르다.
- Strategy Board는 조건과 무효화까지 포함한 표현 계층이지 자동 주문이 아니다.

### Automation Loop

```text
Scheduler / Collector / Monitor / Paper
  → Event
  → Notification
  → User
  → fresh Decision Loop
```

Automation은 매 tick마다 LLM을 호출하지 않는다. deterministic 조건 감시는 Runtime이 계속 실행하고, 의미 있는 이벤트가 생겼을 때 사람과 ChatGPT의 판단 루프로 돌아온다.

## 4. Domain objects

주요 durable object는 다음과 같다.

```text
Portfolio
Account
Position
CashObservation
Policy / Mandate

Evidence
Claim
KnowledgeGeneration

DecisionRequest
DecisionContext
Decision
Transaction
Outcome

ReflectionSession
ReflectionRecord          [future persistence]

Monitor                   [future]
Event                     [future]
Notification              [future]
PaperIntent / PaperFill   [future]
```

객체는 가능한 한 version/supersede 방식으로 이력을 남기고, 기존 기록을 조용히 덮어쓰지 않는다.

## 5. Capability architecture

제품 내부 모듈끼리 파일 경로를 직접 공유하거나 Provider끼리 직접 호출하는 대신, normalized Capability contract로 연결한다.

### Data capabilities

- `portfolio.state`
- `knowledge.current`
- `knowledge.search`
- `market.quote`
- `market.ohlcv`
- 향후 macro / external evidence provider

### Intelligence / interaction capabilities

- `decision.context`
- 향후 perspective coordination / technical / thesis / portfolio advice
- `reflection.session`

### Durable history / control

- `decision.history`
- `transaction.history`
- trusted approval
- authorization / audit

### Automation

- `monitor.create` 이후 확장
- notification
- collector
- paper
- scheduler / worker runtime

`Context Composer`는 여러 capability 결과를 묶을 뿐 투자 판단을 대신하지 않는다. required capability가 unavailable/stale/blocked/error이면 `decision_ready=false`가 될 수 있어야 한다.

## 6. Client integration

Domain Protocol은 transport-neutral하게 유지한다. 현재 client integration은:

```text
Protocol: TradeMind/InvestKitchen v1 compatibility contracts
ChatGPT Pro: OpenAI Secure MCP Tunnel → MCP stdio (read surface)
Codex: SSH → MCP stdio (read + bounded advisory write)
Runtime transport: stdio
Production host: Synology NAS
```

두 client는 같은 Portfolio/Knowledge/native state를 사용하지만 별도 Principal/Grant를
가진다. ChatGPT Pro의 현재 custom MCP 제한 때문에 direct mutation은 노출하지 않는다.
Codex는 Knowledge commit과 Portfolio observation update에만 `operation.approve`를 포함한
별도 grant를 사용한다.

`TradeMind`라는 문자열은 현재 코드와 schema의 **compatibility namespace**에 남아 있다. 제품 identity는 InvestKitchen이며, 운영 안정성을 해치지 않는 시점에 namespace migration을 별도로 한다.

Frontend/ChatGPT는 다음을 알아서는 안 된다.

- 로컬 파일 경로
- DB schema
- broker credential
- raw audit journal
- 내부 provider implementation 이름

## 7. Personal data boundary

제품 코드와 개인 데이터는 물리적으로 분리한다.

```text
Git repository
  InvestKitchen product code / contracts / docs

Runtime personal storage
  personal-data/
    portfolios/
    knowledge/
  state/
    native-write/
    approvals/
  backups/
  secrets/
```

현재 Synology는 기존 운영 호환 경로를 사용한다.

```text
/volume1/docker/trademind/
  runtime-repo/
  runtime-data/
    personal/
    state/
    backups/
  runtime-images/
  secrets/
```

이 경로명은 제품명이 아니라 **현재 deployment compatibility identifier**다.

## 8. Write / approval boundary

1.0의 write reference는 Decision과 Transaction만 다룬다.

```text
WriteRequest
  → side-effect-free MutationPreview
  → Trusted ApprovalReceipt
  → server-side verification
  → append-only commit
  → history projection
```

서버는 다음을 exact binding으로 확인해야 한다.

- payload digest
- preview / target / base version
- user / client / credential binding
- permission
- portfolio scope
- expiry

caller가 `user_confirmed=true` 같은 boolean을 보낸다고 권한이 생기지 않는다.

현재 write path는 Knowledge/Portfolio advisory flow까지 구현되어 있다. ChatGPT Pro에는
mutation tool을 노출하지 않는다. write-capable MCP client는 server-owned Principal/Grant로
bounded preview/apply actions를 받으며, 운영 설정상 mutating apply tool은 client의 approval
UI를 통과하도록 둔다. 이 UI gate는 client-side 실행 통제이며 서버가 human click 자체를
cryptographically attest하는 것은 아니다. 서버는 별도로 exact prior preview, confirmation,
scope, freshness, expiry, replay를 검증한다.

## 9. Extension model

장기적으로 InvestKitchen은 외부 Provider / Analysis / Reflection / Automation을 Extension으로 붙일 수 있어야 한다.

원칙:

- deny by default
- object/data × operation 단위 permission
- `read_all` / `write_all` 금지
- network/background는 기본 deny
- Extension별 private storage 분리
- ordinary Extension은 canonical storage 직접 수정 금지
- secret은 scope별 사용만 허용하고 export 금지
- permission 확대 upgrade는 재승인
- Runtime이 permission을 enforce할 수 없으면 fail closed
- Web GPT 자체도 superuser가 아니다

예약 권한의 예:

- permission grant
- extension install
- secret export
- portfolio identity modify
- transaction confirm authority
- live order
- kernel policy modify

### 현재 보안 한계

현재 Secure MCP Tunnel과 Python MCP child는 stdio 때문에 같은 컨테이너 안에 있다. API key 값은 MCP command/env에 넘기지 않지만, 동일 container filesystem이라는 점에서 OS-level secret isolation은 아니다.

**third-party Extension을 실제 허용하기 전에는 Tunnel과 MCP/Extension worker의 OS 경계를 분리해야 한다.**

## 10. Deployment architecture

Synology production은 NAS에서 source build를 하지 않는다.

```text
Trusted builder
  → linux/amd64 image build
  → OpenAI runtime release SHA-256 verify
  → source commit label verify
  → archive 자체 재-load 검증
  → SHA-256 sidecar

Synology
  → exact archive transfer
  → docker load
  → platform / revision / runtime version verify
  → native personal-data MCP preflight
  → cutover
  → health=healthy
```

같은 Tunnel ID를 Mac과 NAS에서 동시에 실행하지 않는다.

## 11. 의도적으로 아직 결정하지 않은 것

다음은 필요가 생길 때까지 특정 기술로 고정하지 않는다.

- 장기 DB engine
- HTTP MCP / Unix socket 중 다음 transport
- Extension sandbox 기술
- public Plugin distribution hosting
- 모바일 전용 frontend 필요 여부
- live broker order integration

아키텍처 계약을 먼저 안정시키고 구현 기술을 그 뒤에 선택한다.
