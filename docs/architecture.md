# InvestKitchen architecture

이 문서는 InvestKitchen의 **제품 책임 경계와 target architecture**를 설명한다.

<a id="product-monorepo"></a>

## 제품 모노레포 전환 결정 · 2026-12-21

웹과 데스크톱에서 같은 기능을 변경할 때 화면·API·계약·회귀 시험을 같은 제품 커밋으로 검토할 수 있도록 한다. 아래는 승인된 목표 구조다. 각 단계의 실제 이전과 검증은 해당 변경에서 기록한다.

| 소유 범위 | 경계 |
|---|---|
| `protocol/v1` | Python 로컬 서비스, HTTP API, 스키마, 합성 예제와 시험을 기존 경로에서 유지한다. 권한과 승인 검사는 서버가 담당한다. |
| `apps/web`, `packages/investkitchen-client` | 공통 화면, 전송 인터페이스, 타입과 응답 검증을 함께 관리한다. 브라우저와 네이티브 실행부가 각각 전송기를 주입한다. |
| `apps/desktop` | Tauri와 Rust가 창, OS 연동과 서비스 수명 주기를 맡는다. 공통 화면은 웹과 공유한다. |
| `design/uxdd` | 합성 자료로 검토하는 설계 시안이다. 제품 빌드·설치 파일·배포 이미지에서 제외한다. |
| 문서·개발 도구·CI | 공개 가능한 기획과 추적표, 로컬 시험 도구를 제품과 함께 관리한다. NAS 배포 절차와 승인은 독립적으로 유지한다. |

개인 연구·수집·발행 도구, 사용자 파일, 운영 인프라, 트레이딩 런타임, 전사와 디자인 도구는 각각 독립적으로 관리한다. 제품은 버전이 있는 데이터 규격과 합성 사례로 호환성을 검증한다. 다른 저장소의 체크아웃, 비공개 스크립트, 로컬 절대 경로를 필수 의존성으로 추가하지 않는다.

**전환 순서**　M0 파일별 소유권과 공개 가능 범위 확인 → M1 웹과 클라이언트의 단독 빌드·첫 사용 검증 → M2 공개 문서·추적표·검증 도구·CI 통합 → M3 Windows 데스크톱 독립 기동 → M4 설계 시안 격리 → M5 외부 연구 도구와 계약 검증 → M6 동등성·복구 확인 후 정리. 각 단계에서 이전 버전으로 돌아갈 방법과 검증한 커밋을 남긴다. 제품 인수, 병합, 배포는 별도 판정한다.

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
